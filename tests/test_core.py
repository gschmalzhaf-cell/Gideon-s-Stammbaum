"""Tests für Datenmodell, Layout, PDF-Export, GEDCOM, Krypto und Statistik."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stammbaum.crypto import decrypt_bytes, encrypt_bytes
from stammbaum.gedcom import export_gedcom, from_gedcom_date, import_gedcom, to_gedcom_date
from stammbaum.layout import BOX_W, layout_ancestors, layout_descendants
from stammbaum.model import FamilyTree, Person, date_sort_key
from stammbaum.pdfexport import export_view
from stammbaum.stats import compute_statistics, timeline
from stammbaum.themes import THEMES


def build_sample_tree() -> FamilyTree:
    tree = FamilyTree()
    gideon = tree.add_person(Person(given_names="Gideon", surname="Mustermann", gender="m",
                                    birth_date="01.01.1950", birth_place="Berlin",
                                    title="Dr.", nickname="Gidi"))
    anna = tree.add_person(Person(given_names="Anna", birth_name="Beispiel", surname="Mustermann",
                                  gender="f", birth_date="1952", birth_place="Hamburg"))
    fam = tree.add_family()
    fam.partner_ids = [gideon.id, anna.id]
    fam.marriage_date = "12.06.1974"
    fam.marriage_place = "Berlin"
    kind1 = tree.add_person(Person(given_names="Clara", surname="Mustermann", gender="f",
                                   birth_date="1975"))
    kind2 = tree.add_person(Person(given_names="Ben", surname="Mustermann", gender="m",
                                   birth_date="1978", death_date="2010"))
    fam.child_ids = [kind1.id, kind2.id]
    tree.add_parent(gideon.id, Person(given_names="Otto", surname="Mustermann", gender="m",
                                      birth_date="1920", death_date="1990"))
    gideon.documents.append("/Dokumente/geburtsurkunde.pdf")
    tree.root_ids = [gideon.id]
    return tree


class TestModel(unittest.TestCase):
    def test_relationships(self):
        tree = build_sample_tree()
        g = tree.root_ids[0]
        self.assertEqual(len(tree.children(g)), 2)
        self.assertEqual(len(tree.spouses(g)), 1)
        self.assertEqual(len(tree.parents(g)), 1)

    def test_multiple_partners(self):
        tree = build_sample_tree()
        g = tree.root_ids[0]
        p2, _ = tree.add_partner(g)
        p3, _ = tree.add_partner(g)
        self.assertEqual(len(tree.spouses(g)), 3)
        self.assertEqual(len(tree.families_with_children(g)) + len([p2, p3]), 3)

    def test_subtrees(self):
        tree = build_sample_tree()
        g = tree.root_ids[0]
        self.assertEqual(len(tree.descendants(g)), 3)
        self.assertEqual(len(tree.ancestors(g)), 2)

    def test_save_load_roundtrip(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "familie.stammbaum.json"
            tree.save(path)
            loaded = FamilyTree.load(path)
            g = loaded.root_ids[0]
            p = loaded.get_person(g)
            self.assertEqual(p.title, "Dr.")
            self.assertEqual(p.nickname, "Gidi")
            self.assertEqual(p.documents, ["/Dokumente/geburtsurkunde.pdf"])
            self.assertIn("Gidi", p.full_name())

    def test_date_sort_key(self):
        self.assertEqual(date_sort_key("12.03.1950"), "1950-03-12")
        self.assertEqual(date_sort_key("1950"), "1950")
        self.assertEqual(date_sort_key("März 1950"), "")


class TestLayout(unittest.TestCase):
    def test_descendants_no_overlap(self):
        tree = build_sample_tree()
        layout = layout_descendants(tree, tree.root_ids)
        self.assertGreaterEqual(len(layout.nodes), 3)
        xs = [n.x for n in layout.nodes]
        self.assertGreater(layout.width, BOX_W)
        self.assertEqual(len(xs), len(set(xs)))

    def test_ancestors(self):
        tree = build_sample_tree()
        layout = layout_ancestors(tree, tree.root_ids[0])
        self.assertEqual(len(layout.nodes), 2)


class TestPdfExport(unittest.TestCase):
    def test_export_all_and_subtree(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            out1 = Path(tmp) / "poster.pdf"
            export_view(tree, out1, view="all", page_label="Poster A2 (420×594 mm)",
                        mode="fit", theme_name="Klassisch")
            self.assertTrue(out1.read_bytes().startswith(b"%PDF-1.4"))
            out2 = Path(tmp) / "teil.pdf"
            export_view(tree, out2, view="descendants", focus_id=tree.root_ids[0],
                        page_label="Buch A4 (210×297 mm)", mode="tile", theme_name="Modern")
            self.assertTrue(out2.read_bytes().startswith(b"%PDF-1.4"))

    def test_all_themes_render(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            for theme in THEMES:
                out = Path(tmp) / f"{theme}.pdf"
                export_view(tree, out, view="all", page_label="Buch A5 (148×210 mm)",
                            mode="fit", theme_name=theme)
                self.assertTrue(out.exists())


class TestGedcom(unittest.TestCase):
    def test_date_conversion(self):
        self.assertEqual(to_gedcom_date("12.06.1974"), "12 JUN 1974")
        self.assertEqual(from_gedcom_date("12 JUN 1974"), "12.06.1974")
        self.assertEqual(to_gedcom_date("1974"), "1974")

    def test_roundtrip(self):
        tree = build_sample_tree()
        ged = export_gedcom(tree)
        self.assertIn("0 HEAD", ged)
        self.assertIn("INDI", ged)
        self.assertIn("FAM", ged)
        loaded = import_gedcom(ged)
        self.assertEqual(len(loaded.persons), len(tree.persons))
        self.assertEqual(len(loaded.families), len(tree.families))
        names = sorted(p.full_name() for p in loaded.persons.values())
        self.assertTrue(any("Gideon" in n for n in names))
        g = next(p for p in loaded.persons.values() if "Gideon" in p.given_names)
        self.assertEqual(g.surname, "Mustermann")
        self.assertEqual(g.birth_date, "01.01.1950")
        self.assertEqual(g.nickname, "Gidi")
        self.assertEqual(g.title, "Dr.")
        self.assertEqual(len(loaded.children(g.id)), 2)


class TestCrypto(unittest.TestCase):
    def test_roundtrip(self):
        data = json.dumps({"hallo": "welt", "n": 42}).encode("utf-8")
        blob = encrypt_bytes(data, "geheim123")
        self.assertTrue(blob.startswith(b"GEDOMENC1"))
        self.assertEqual(decrypt_bytes(blob, "geheim123"), data)

    def test_wrong_password(self):
        blob = encrypt_bytes(b"daten", "richtig")
        with self.assertRaises(ValueError):
            decrypt_bytes(blob, "falsch")

    def test_tamper_detected(self):
        blob = bytearray(encrypt_bytes(b"daten", "pw"))
        blob[-1] ^= 0xFF
        with self.assertRaises(ValueError):
            decrypt_bytes(bytes(blob), "pw")


class TestStats(unittest.TestCase):
    def test_statistics(self):
        tree = build_sample_tree()
        s = compute_statistics(tree, reference_year=2025)
        self.assertEqual(s["persons_total"], 5)
        self.assertEqual(s["deceased"], 2)
        self.assertEqual(s["living"], 3)
        self.assertEqual(s["oldest_birth_year"], 1920)
        self.assertEqual(s["youngest_birth_year"], 1978)
        self.assertTrue(any(n == "Gideon" for n, _ in s["top_given_names"]))

    def test_timeline_sorted(self):
        tree = build_sample_tree()
        entries = timeline(tree)
        self.assertGreaterEqual(len(entries), 4)
        keys = [k for k, _, _ in entries]
        self.assertEqual(keys, sorted(keys))


if __name__ == "__main__":
    unittest.main()
