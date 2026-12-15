"""Unit-Tests für technische Updates (v1.7.0): Ressourcen-Auflösung, Datums-Parsing,
atomares Speichern, Bundle-Event-Bilder, Subtree-Trauvers, GEDCOM & Statistiken.
"""

from __future__ import annotations

import base64
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import stammbaum
from stammbaum import asset_path, list_assets, resource_path
from stammbaum.bundle import (
    MAX_BUNDLE_MEMBERS,
    MAX_BUNDLE_UNCOMPRESSED_BYTES,
    export_bundle,
    import_bundle,
)
from stammbaum.gedcom import export_gedcom, from_gedcom_date, import_gedcom
from stammbaum.layout import split_tree_by_generations, split_tree_into_branches
from stammbaum.model import Event, Family, FamilyTree, Person, date_sort_key
from stammbaum.stats import compute_statistics, timeline

_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class TestResourceHelpers(unittest.TestCase):
    def test_dev_mode_finds_all_assets(self):
        assets = list_assets()
        names = {p.name for p in assets}
        self.assertIn("icon.ico", names)
        self.assertIn("icon.png", names)
        self.assertIsNotNone(asset_path("icon.ico"))
        self.assertIsNotNone(asset_path("icon.png"))
        self.assertIsNone(asset_path("does_not_exist_12345.png"))
        self.assertIsNone(asset_path(""))

    def test_meipass_resolution_takes_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            meipass = Path(tmp)
            (meipass / "assets").mkdir()
            fake_crest = meipass / "assets" / "crest.png"
            fake_crest.write_bytes(_TINY_PNG)
            with mock.patch.object(sys, "_MEIPASS", str(meipass), create=True):
                resolved = resource_path("assets/crest.png")
                self.assertEqual(resolved, fake_crest)
                self.assertEqual(asset_path("crest.png"), fake_crest)


class TestDateSortKeyAndModel(unittest.TestCase):
    def test_date_sort_key_valid_qualifiers_and_bounds(self):
        self.assertEqual(date_sort_key("1950/03/12"), "1950-03-12")
        self.assertEqual(date_sort_key("ca. 1950"), "1950")
        self.assertEqual(date_sort_key("um 1920"), "1920")
        self.assertEqual(date_sort_key("vor 12.03.1950"), "1950-03-12")
        self.assertEqual(date_sort_key("nach März 1945"), "1945-03")
        self.assertEqual(date_sort_key("~1890"), "1890")
        self.assertEqual(date_sort_key("abt. 1900"), "1900")
        # Ungültige Monate / Tage werden abgewiesen
        self.assertEqual(date_sort_key("1950-99-99"), "")
        self.assertEqual(date_sort_key("32.13.1950"), "")
        self.assertEqual(date_sort_key("00.00.1950"), "")
        self.assertEqual(date_sort_key(""), "")
        self.assertGreater(date_sort_key.cache_info().currsize, 0)

    def test_atomic_save_and_subtree_preserves_marriage_verse(self):
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Anna", surname="Muster", birth_date="1950"))
        p2, fam = tree.add_partner(p1.id, Person(given_names="Max", surname="Muster", birth_date="1948"))
        fam.marriage_date = "12.06.1974"
        fam.marriage_verse = "Liebe trägt alles."
        c1, _ = tree.add_child(p1.id, Person(given_names="Lisa", surname="Muster", birth_date="1976"), fam_id=fam.id)

        # Subtree & Seiten-Splitter bewahren marriage_verse
        sub = tree.subtree(p1.id, "descendants")
        sub_fam = next(iter(sub.families.values()))
        self.assertEqual(sub_fam.marriage_verse, "Liebe trägt alles.")

        branch_pages = split_tree_into_branches(tree, max_persons_per_page=4)
        self.assertTrue(
            any(
                f.marriage_verse == "Liebe trägt alles."
                for page in branch_pages
                for f in page["tree"].families.values()
            )
        )
        gen_pages = split_tree_by_generations(tree, gens_per_page=2)
        self.assertTrue(
            any(
                f.marriage_verse == "Liebe trägt alles."
                for page in gen_pages
                for f in page["tree"].families.values()
            )
        )

        # Atomares Speichern legt Zielordner an und hinterlässt keine .tmp-Dateien
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "nested" / "family.stammbaum.json"
            tree.save(out)
            self.assertTrue(out.is_file())
            self.assertEqual(list(out.parent.glob("*.tmp")), [])
            loaded = FamilyTree.load(out)
            self.assertEqual(loaded.families[fam.id].marriage_verse, "Liebe trägt alles.")


class TestBundleEventImagesAndLimits(unittest.TestCase):
    def test_bundle_roundtrip_resolves_person_and_family_event_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img1 = root / "taufe.png"
            img2 = root / "hochzeit.png"
            img1.write_bytes(_TINY_PNG)
            img2.write_bytes(_TINY_PNG)

            tree = FamilyTree()
            p1 = tree.add_person(Person(given_names="Clara", surname="Berg"))
            p1.events.append(Event(kind="Taufe", date="1980", images=[str(img1)]))
            _, fam = tree.add_partner(p1.id, Person(given_names="Leo", surname="Berg"))
            fam.events.append(Event(kind="Umzug", date="2005", images=[str(img2)]))

            bundle_path = root / "family.stammbaum.zip"
            export_bundle(tree, bundle_path)
            self.assertEqual(list(root.glob("*.tmp")), [])

            extract_dir = root / "extracted"
            loaded, _ = import_bundle(bundle_path, extract_dir)
            loaded_p = next(p for p in loaded.persons.values() if p.given_names == "Clara")
            loaded_f = next(iter(loaded.families.values()))

            resolved_p_img = Path(loaded_p.events[0].images[0])
            resolved_f_img = Path(loaded_f.events[0].images[0])
            self.assertTrue(resolved_p_img.is_absolute())
            self.assertTrue(resolved_p_img.is_file())
            self.assertTrue(resolved_f_img.is_absolute())
            self.assertTrue(resolved_f_img.is_file())

    def test_bundle_rejects_excessive_uncompressed_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zp = root / "tiny.stammbaum.zip"
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("tree.json", "{}")
            with mock.patch("stammbaum.bundle.MAX_BUNDLE_UNCOMPRESSED_BYTES", 1):
                with self.assertRaises(ValueError):
                    import_bundle(zp, root / "out")
            with mock.patch("stammbaum.bundle.MAX_BUNDLE_MEMBERS", 0):
                with self.assertRaises(ValueError):
                    import_bundle(zp, root / "out2")


class TestGedcomAndStatsUpdates(unittest.TestCase):
    def test_gedcom_month_year_verses_and_multiline_family_note(self):
        self.assertEqual(from_gedcom_date("MAR 1950"), "März 1950")
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Eva", surname="Linde"))
        p1.events.append(Event(kind="Taufe", date="10.05.1982", verse="Der Herr ist mein Hirte."))
        _, fam = tree.add_partner(p1.id, Person(given_names="Paul", surname="Linde"))
        fam.marriage_date = "01.07.2008"
        fam.marriage_verse = "Glaube, Hoffnung, Liebe."
        fam.note = "Erste Zeile\nZweite Zeile"

        ged = export_gedcom(tree)
        loaded = import_gedcom(ged)
        lp = next(p for p in loaded.persons.values() if p.given_names == "Eva")
        lf = next(iter(loaded.families.values()))
        self.assertEqual(lp.events[0].verse, "Der Herr ist mein Hirte.")
        self.assertEqual(lf.marriage_verse, "Glaube, Hoffnung, Liebe.")
        self.assertEqual(lf.note, "Erste Zeile\nZweite Zeile")

    def test_stats_and_timeline_include_family_events(self):
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Mia", surname="Hof", birth_date="1970"))
        _, fam = tree.add_partner(p1.id, Person(given_names="Tom", surname="Hof", birth_date="1968"))
        fam.events.append(Event(kind="Umzug", date="01.08.2000", place="München"))

        stats = compute_statistics(tree, reference_year=2025)
        self.assertIn(("Umzug", 1), stats["events_by_kind"])
        tl = timeline(tree)
        self.assertTrue(any("Umzug:" in desc and "München" in desc for _, _, desc in tl))


if __name__ == "__main__":
    unittest.main()
