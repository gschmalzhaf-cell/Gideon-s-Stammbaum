"""Tests für Datenmodell, Layout, PDF/SVG-Export, GEDCOM, Krypto und Statistik."""

import base64
import io
import json
import os
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
import zlib
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stammbaum.ai_assistant import (
    AIConfig,
    PROVIDERS,
    call_llm,
    generate_chronicle_html,
    load_ai_config,
    merge_extracted_into_tree,
    parse_design_proposal_text,
    save_ai_config,
    suggest_ai_design,
)
from stammbaum.analysis import (
    ANNIVERSARY_NAMES,
    GERMAN_MONTHS,
    check_plausibility,
    export_birthday_calendar_html,
    export_birthdays_ics,
    find_relationship,
    monthly_birthday_list,
    upcoming_calendar,
)
from stammbaum.bundle import export_bundle, import_bundle
from stammbaum.crypto import decrypt_bytes, encrypt_bytes
from stammbaum.gedcom import export_gedcom, from_gedcom_date, import_gedcom, to_gedcom_date
from stammbaum.i18n import STRINGS
from stammbaum.layout import (
    BOX_H,
    BOX_W,
    layout_ancestors,
    layout_descendants,
    layout_for_view,
    layout_horizontal,
    layout_hourglass,
    layout_radial,
    layout_tree_up,
    recommend_orientation,
    split_tree_by_generations,
    split_tree_into_branches,
)
from stammbaum.model import (
    CHILD_RELATION_TYPES,
    Event,
    Family,
    FamilyTree,
    Person,
    RELATION_TYPES,
    date_sort_key,
)
from stammbaum.pdfexport import PDF, export_svg, export_view
from stammbaum.stats import compute_statistics, timeline
from stammbaum.themes import (
    ARTWORK_STYLES,
    DEFAULT_THEME,
    LAYOUT_STYLES,
    LAYOUT_STYLES_EN,
    MM_TO_PT,
    RELATION_VISUALS,
    THEMES,
    get_theme,
    register_custom_theme,
)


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
    otto, _ = tree.add_parent(gideon.id, Person(given_names="Otto", surname="Mustermann", gender="m",
                                                birth_date="1920", death_date="1990"))
    tree.add_parent(gideon.id, Person(given_names="Frieda", birth_name="Schulz", surname="Mustermann",
                                      gender="f", birth_date="1924", death_date="2001"))
    tree.add_parent(otto.id, Person(given_names="Wilhelm", surname="Mustermann", gender="m",
                                    birth_date="1895", death_date="1965"))
    tree.add_parent(otto.id, Person(given_names="Erna", surname="Mustermann", gender="f",
                                    birth_date="1898", death_date="1972"))
    gideon.documents.append("/Dokumente/geburtsurkunde.pdf")
    tree.root_ids = [gideon.id]
    return tree


def _boxes_overlap(nodes) -> bool:
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            if abs(nodes[i].x - nodes[j].x) < BOX_W - 1 and abs(nodes[i].y - nodes[j].y) < BOX_H - 1:
                return True
    return False


class TestModel(unittest.TestCase):
    def test_relationships(self):
        tree = build_sample_tree()
        g = tree.root_ids[0]
        self.assertEqual(len(tree.children(g)), 2)
        self.assertEqual(len(tree.spouses(g)), 1)
        self.assertEqual(len(tree.parents(g)), 2)

    def test_multiple_partners(self):
        tree = build_sample_tree()
        g = tree.root_ids[0]
        tree.add_partner(g)
        tree.add_partner(g)
        self.assertEqual(len(tree.spouses(g)), 3)

    def test_subtrees(self):
        tree = build_sample_tree()
        g = tree.root_ids[0]
        self.assertEqual(len(tree.descendants(g)), 3)
        self.assertEqual(len(tree.ancestors(g)), 5)
        sub_desc = tree.subtree(g, "descendants")
        # Gideon + Anna (Partnerin) + Clara + Ben = 4
        self.assertEqual(len(sub_desc.persons), 4)

    def test_top_roots_finds_ancestors(self):
        tree = build_sample_tree()
        roots = tree.top_roots()
        names = [tree.persons[r].given_names for r in roots]
        self.assertIn("Wilhelm", names)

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
        self.assertEqual(date_sort_key("März 1950"), "1950-03")
        self.assertEqual(date_sort_key("12. Juni 1974"), "1974-06-12")
        self.assertEqual(date_sort_key("unbekannt"), "")


class TestLayout(unittest.TestCase):
    def test_descendants_no_overlap_and_all_persons_visible(self):
        tree = build_sample_tree()
        layout = layout_descendants(tree, tree.top_roots())
        self.assertEqual(len(layout.nodes), len(tree.persons))
        self.assertGreater(layout.width, BOX_W)
        self.assertFalse(_boxes_overlap(layout.nodes))

    def test_partner_without_children_is_placed(self):
        tree = FamilyTree()
        a = tree.add_person(Person(given_names="Alice", gender="f"))
        b, _ = tree.add_partner(a.id, Person(given_names="Bob", gender="m"))
        layout = layout_descendants(tree, [a.id])
        placed_ids = {n.person_id for n in layout.nodes}
        self.assertEqual(placed_ids, {a.id, b.id})
        self.assertFalse(_boxes_overlap(layout.nodes))

    def test_ancestors_three_generations_no_overlap(self):
        tree = build_sample_tree()
        layout = layout_ancestors(tree, tree.root_ids[0])
        self.assertEqual(len(layout.nodes), 5)
        self.assertFalse(_boxes_overlap(layout.nodes))
        self.assertTrue(all(n.x > 0 and n.y > 0 for n in layout.nodes))


class TestPdfAndSvgExport(unittest.TestCase):
    def test_export_all_and_subtree(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            out1 = Path(tmp) / "poster.pdf"
            pages1 = export_view(tree, out1, view="all", page_label="Poster A2 (420×594 mm)",
                                 mode="fit", theme_name="Klassisch", landscape=True)
            self.assertEqual(pages1, 1)
            raw = out1.read_bytes()
            self.assertTrue(raw.startswith(b"%PDF-1.4"))
            self.assertIn(b"/WinAnsiEncoding", raw)

            out2 = Path(tmp) / "teil.pdf"
            pages2 = export_view(tree, out2, view="descendants", focus_id=tree.root_ids[0],
                                 page_label="Buch A4 (210×297 mm)", mode="tile", theme_name="Modern")
            self.assertGreaterEqual(pages2, 1)
            self.assertTrue(out2.read_bytes().startswith(b"%PDF-1.4"))

            out3 = Path(tmp) / "custom.pdf"
            pages3 = export_view(tree, out3, view="ancestors", focus_id=tree.root_ids[0],
                                 custom_size=(300 * MM_TO_PT, 200 * MM_TO_PT), mode="fit",
                                 theme_name="Pergament", bg_color="#f5ecd7")
            self.assertEqual(pages3, 1)
            self.assertTrue(out3.read_bytes().startswith(b"%PDF-1.4"))

    def test_all_themes_render(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            for theme in THEMES:
                out = Path(tmp) / f"{theme}.pdf"
                export_view(tree, out, view="all", page_label="Buch A5 (148×210 mm)",
                            mode="fit", theme_name=theme)
                self.assertTrue(out.exists())

    def test_svg_export(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "baum.svg"
            export_svg(tree, out, view="all", theme_name="Ozean")
            content = out.read_text(encoding="utf-8")
            self.assertIn("<svg", content)
            self.assertIn("Gideon", content)
            self.assertIn("geb. Beispiel", content)


class TestGedcom(unittest.TestCase):
    def test_date_conversion(self):
        self.assertEqual(to_gedcom_date("12.06.1974"), "12 JUN 1974")
        self.assertEqual(from_gedcom_date("12 JUN 1974"), "12.06.1974")
        self.assertEqual(to_gedcom_date("1974"), "1974")

    def test_roundtrip_preserves_birth_name(self):
        tree = build_sample_tree()
        ged = export_gedcom(tree)
        self.assertIn("0 HEAD", ged)
        self.assertIn("INDI", ged)
        self.assertIn("FAM", ged)
        loaded = import_gedcom(ged)
        self.assertEqual(len(loaded.persons), len(tree.persons))
        self.assertEqual(len(loaded.families), len(tree.families))
        g = next(p for p in loaded.persons.values() if "Gideon" in p.given_names)
        self.assertEqual(g.surname, "Mustermann")
        self.assertEqual(g.birth_date, "01.01.1950")
        self.assertEqual(g.nickname, "Gidi")
        self.assertEqual(g.title, "Dr.")
        self.assertEqual(len(loaded.children(g.id)), 2)
        anna = next(p for p in loaded.persons.values() if "Anna" in p.given_names)
        self.assertEqual(anna.birth_name, "Beispiel")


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
        self.assertEqual(s["persons_total"], 8)
        self.assertEqual(s["deceased"], 5)
        self.assertEqual(s["living"], 3)
        self.assertEqual(s["oldest_birth_year"], 1895)
        self.assertEqual(s["youngest_birth_year"], 1978)
        self.assertTrue(any(n == "Gideon" for n, _ in s["top_given_names"]))

    def test_timeline_sorted(self):
        tree = build_sample_tree()
        entries = timeline(tree)
        self.assertGreaterEqual(len(entries), 6)
        keys = [k for k, _, _ in entries]
        self.assertEqual(keys, sorted(keys))


# Minimales gültiges 1x1-PNG (67 Bytes) für Foto-/Medien-Tests ohne Pillow-Abhängigkeit
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _decompress_pdf_streams(pdf_bytes: bytes) -> str:
    """Entpackt alle FlateDecode-Streams eines erzeugten PDFs für Inhaltsprüfungen."""
    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, flags=re.DOTALL):
        raw = match.group(1)
        try:
            chunks.append(zlib.decompress(raw).decode("latin-1", errors="replace"))
        except zlib.error:
            pass
    return "\n".join(chunks)


class TestFlexibleRelationships(unittest.TestCase):
    def test_set_parents_unmarried_single_and_child_relations(self):
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Lukas", surname="Weber", gender="m", birth_date="1980"))
        p2 = tree.add_person(Person(given_names="Mia", surname="Klein", gender="f", birth_date="1982"))
        c_bio = tree.add_person(Person(given_names="Leo", surname="Weber", gender="m", birth_date="2010"))
        c_adopt = tree.add_person(Person(given_names="Lina", surname="Weber", gender="f", birth_date="2012"))
        c_foster = tree.add_person(Person(given_names="Paul", surname="Berg", gender="m", birth_date="2014"))
        c_step = tree.add_person(Person(given_names="Emma", surname="Klein", gender="f", birth_date="2008"))
        c_single = tree.add_person(Person(given_names="Noah", surname="Klein", gender="m", birth_date="2016"))

        fam_unmarried = tree.set_parents_for_child(
            c_bio.id, p1.id, p2.id, relation_type="unmarried", child_relation="biological"
        )
        self.assertIsNotNone(fam_unmarried)
        self.assertEqual(fam_unmarried.relation_type, "unmarried")
        self.assertEqual(fam_unmarried.child_relation(c_bio.id), "biological")
        self.assertEqual({p.id for p in tree.parents(c_bio.id)}, {p1.id, p2.id})

        # Weiteres Kind derselben unverheirateten Eltern als adoptiert, Pflege- und Stiefkind
        fam_same = tree.set_parents_for_child(
            c_adopt.id, p1.id, p2.id, relation_type="unmarried", child_relation="adopted"
        )
        self.assertEqual(fam_same.id, fam_unmarried.id)
        self.assertEqual(fam_same.child_relation(c_adopt.id), "adopted")

        tree.set_parents_for_child(c_foster.id, p1.id, p2.id, relation_type="unmarried", child_relation="foster")
        tree.set_parents_for_child(c_step.id, p1.id, p2.id, relation_type="unmarried", child_relation="step")
        self.assertEqual(fam_unmarried.child_relation(c_foster.id), "foster")
        self.assertEqual(fam_unmarried.child_relation(c_step.id), "step")

        # Alleinerziehend (nur 1 Elternteil)
        fam_single = tree.set_parents_for_child(
            c_single.id, p2.id, None, relation_type="unmarried", child_relation="biological"
        )
        self.assertIsNotNone(fam_single)
        self.assertEqual(fam_single.partner_ids, [p2.id])
        self.assertEqual(fam_single.child_ids, [c_single.id])
        self.assertEqual([p.id for p in tree.parents(c_single.id)], [p2.id])

        # Eltern komplett entfernen
        cleared = tree.set_parents_for_child(c_single.id, None, None)
        self.assertIsNone(cleared)
        self.assertEqual(tree.parents(c_single.id), [])

    def test_link_partners_link_unlink_child_and_set_family_relation(self):
        tree = FamilyTree()
        a = tree.add_person(Person(given_names="Alex", surname="Hofmann", gender="m"))
        b = tree.add_person(Person(given_names="Sam", surname="Hofmann", gender="d"))
        c = tree.add_person(Person(given_names="Kim", surname="Hofmann", gender="f"))

        with self.assertRaises(ValueError):
            tree.link_partners(a.id, a.id)

        fam = tree.link_partners(a.id, b.id, relation_type="partnership")
        self.assertEqual(fam.relation_type, "partnership")
        self.assertEqual(set(fam.partner_ids), {a.id, b.id})

        # Erneutes Verknüpfen aktualisiert bestehende Familie statt Duplikat anzulegen
        fam2 = tree.link_partners(b.id, a.id, relation_type="married")
        self.assertEqual(fam2.id, fam.id)
        self.assertEqual(fam.relation_type, "married")

        tree.set_family_relation(fam.id, "separated")
        self.assertEqual(fam.relation_type, "separated")

        tree.link_existing_child(fam.id, c.id, child_relation="adopted")
        self.assertIn(c.id, fam.child_ids)
        self.assertEqual(fam.child_relation(c.id), "adopted")

        tree.unlink_child(fam.id, c.id)
        self.assertNotIn(c.id, fam.child_ids)
        self.assertNotIn(c.id, fam.child_relations)

    def test_json_roundtrip_and_backward_compatible_loading(self):
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Jan", surname="Bauer", gender="m"))
        p2 = tree.add_person(Person(given_names="Eva", surname="Bauer", gender="f"))
        c1 = tree.add_person(Person(given_names="Tim", surname="Bauer", gender="m"))
        fam = tree.set_parents_for_child(
            c1.id, p1.id, p2.id, relation_type="unmarried", child_relation="foster"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rel.stammbaum.json"
            tree.save(path)
            loaded = FamilyTree.load(path)
            lfam = loaded.families[fam.id]
            self.assertEqual(lfam.relation_type, "unmarried")
            self.assertEqual(lfam.child_relation(c1.id), "foster")

            # Abwärtskompatibilität: alte JSON-Datei ohne relation_type und child_relations
            legacy_data = {
                "persons": [p1.to_dict(), p2.to_dict(), c1.to_dict()],
                "families": [
                    {
                        "id": "f_married",
                        "partner_ids": [p1.id, p2.id],
                        "child_ids": [c1.id],
                        "marriage_date": "1990",
                    },
                    {
                        "id": "f_divorced",
                        "partner_ids": [p1.id, p2.id],
                        "child_ids": [],
                        "marriage_date": "1990",
                        "divorce_date": "2000",
                    },
                ],
                "root_ids": [p1.id],
            }
            legacy_path = Path(tmp) / "legacy.stammbaum.json"
            legacy_path.write_text(json.dumps(legacy_data), encoding="utf-8")
            legacy_tree = FamilyTree.load(legacy_path)
            self.assertEqual(legacy_tree.families["f_married"].relation_type, "married")
            self.assertEqual(legacy_tree.families["f_married"].child_relation(c1.id), "biological")
            self.assertEqual(legacy_tree.families["f_divorced"].relation_type, "divorced")

    def test_gedcom_roundtrip_reltype_and_pedi(self):
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Hans", surname="Meier", gender="m", birth_date="1970"))
        p2 = tree.add_person(Person(given_names="Ute", surname="Meier", gender="f", birth_date="1972"))
        c_adopt = tree.add_person(Person(given_names="Maja", surname="Meier", gender="f", birth_date="2001"))
        c_foster = tree.add_person(Person(given_names="Nils", surname="Meier", gender="m", birth_date="2003"))
        c_step = tree.add_person(Person(given_names="Jule", surname="Meier", gender="f", birth_date="1999"))
        fam = tree.link_partners(p1.id, p2.id, relation_type="unmarried")
        tree.link_existing_child(fam.id, c_adopt.id, child_relation="adopted")
        tree.link_existing_child(fam.id, c_foster.id, child_relation="foster")
        tree.link_existing_child(fam.id, c_step.id, child_relation="step")

        ged = export_gedcom(tree)
        self.assertIn("1 _RELTYPE unmarried", ged)
        self.assertIn("2 PEDI adopted", ged)
        self.assertIn("2 PEDI foster", ged)
        self.assertIn("2 PEDI step", ged)

        reloaded = import_gedcom(ged)
        self.assertEqual(len(reloaded.families), 1)
        rfam = next(iter(reloaded.families.values()))
        self.assertEqual(rfam.relation_type, "unmarried")
        by_name = {p.given_names: p.id for p in reloaded.persons.values()}
        self.assertEqual(rfam.child_relation(by_name["Maja"]), "adopted")
        self.assertEqual(rfam.child_relation(by_name["Nils"]), "foster")
        self.assertEqual(rfam.child_relation(by_name["Jule"]), "step")


class TestBundle(unittest.TestCase):
    def test_export_and_import_bundle_roundtrip(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            photo_src = tmp_path / "gideon_portrait.png"
            photo_src.write_bytes(_TINY_PNG)
            bg_src = tmp_path / "hintergrund.png"
            bg_src.write_bytes(_TINY_PNG + b"BG")
            doc_src = tmp_path / "urkunde.txt"
            doc_src.write_text("Geburtsurkunde Gideon", encoding="utf-8")

            gideon = tree.get_person(tree.root_ids[0])
            gideon.photo = str(photo_src)
            gideon.documents = [str(doc_src)]

            bundle_zip = tmp_path / "familie.stammbaum.zip"
            export_bundle(
                tree,
                bundle_zip,
                bg_image=str(bg_src),
                metadata={"theme": "Königlich", "view": "hourglass"},
            )
            self.assertTrue(bundle_zip.is_file())

            # Prüfen, dass im ZIP relative media/-Pfade liegen
            with zipfile.ZipFile(bundle_zip, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("tree.json", names)
                self.assertIn("meta.json", names)
                media_entries = [n for n in names if n.startswith("media/")]
                self.assertEqual(len(media_entries), 3)
                raw_tree = json.loads(zf.read("tree.json").decode("utf-8"))
                g_dict = next(p for p in raw_tree["persons"] if p["id"] == gideon.id)
                self.assertTrue(g_dict["photo"].startswith("media/"))
                self.assertTrue(g_dict["documents"][0].startswith("media/"))
                raw_meta = json.loads(zf.read("meta.json").decode("utf-8"))
                self.assertTrue(raw_meta["bg_image"].startswith("media/"))

            # Import in separates Zielverzeichnis -> aufgelöste absolute Pfade
            extract_dir = tmp_path / "imported"
            loaded_tree, loaded_meta = import_bundle(bundle_zip, extract_dir)
            lg = loaded_tree.get_person(gideon.id)
            self.assertIsNotNone(lg)
            self.assertTrue(Path(lg.photo).is_absolute())
            self.assertTrue(Path(lg.photo).is_file())
            self.assertEqual(Path(lg.photo).read_bytes(), _TINY_PNG)
            self.assertTrue(Path(lg.documents[0]).is_file())
            self.assertEqual(Path(lg.documents[0]).read_text(encoding="utf-8"), "Geburtsurkunde Gideon")
            self.assertEqual(loaded_meta["theme"], "Königlich")
            self.assertTrue(Path(loaded_meta["bg_image"]).is_absolute())
            self.assertTrue(Path(loaded_meta["bg_image"]).is_file())
            self.assertEqual(Path(loaded_meta["bg_image"]).read_bytes(), _TINY_PNG + b"BG")

    def test_import_bundle_blocks_zip_slip(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_zip = Path(tmp) / "evil.stammbaum.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escape.txt", "boom")
            with self.assertRaises(ValueError):
                import_bundle(bad_zip, Path(tmp) / "out")


class TestAnalysis(unittest.TestCase):
    def test_find_relationship_all_cases(self):
        tree = FamilyTree()
        opa = tree.add_person(Person(given_names="Karl", surname="Schmidt", gender="m", birth_date="1940"))
        oma = tree.add_person(Person(given_names="Helga", surname="Schmidt", gender="f", birth_date="1942"))
        f_grand = tree.link_partners(opa.id, oma.id, relation_type="married")

        vater = tree.add_person(Person(given_names="Thomas", surname="Schmidt", gender="m", birth_date="1965"))
        onkel = tree.add_person(Person(given_names="Stefan", surname="Schmidt", gender="m", birth_date="1968"))
        tree.link_existing_child(f_grand.id, vater.id)
        tree.link_existing_child(f_grand.id, onkel.id)

        mutter = tree.add_person(Person(given_names="Petra", surname="Schmidt", gender="f", birth_date="1967"))
        ex_frau = tree.add_person(Person(given_names="Sabine", surname="Alt", gender="f", birth_date="1966"))
        f_parents = tree.link_partners(vater.id, mutter.id, relation_type="married")
        f_ex = tree.link_partners(vater.id, ex_frau.id, relation_type="divorced")
        f_ex.divorce_date = "1992"

        kind1 = tree.add_person(Person(given_names="Max", surname="Schmidt", gender="m", birth_date="1995"))
        kind2 = tree.add_person(Person(given_names="Lisa", surname="Schmidt", gender="f", birth_date="1998"))
        adopt = tree.add_person(Person(given_names="Jonas", surname="Schmidt", gender="m", birth_date="2000"))
        halb = tree.add_person(Person(given_names="Timo", surname="Alt", gender="m", birth_date="1990"))
        tree.link_existing_child(f_parents.id, kind1.id)
        tree.link_existing_child(f_parents.id, kind2.id)
        tree.link_existing_child(f_parents.id, adopt.id, child_relation="adopted")
        tree.link_existing_child(f_ex.id, halb.id)

        tante = tree.add_person(Person(given_names="Katrin", surname="Schmidt", gender="f", birth_date="1970"))
        f_onkel = tree.link_partners(onkel.id, tante.id, relation_type="married")
        cousin = tree.add_person(Person(given_names="Felix", surname="Schmidt", gender="m", birth_date="1996"))
        tree.link_existing_child(f_onkel.id, cousin.id)

        fremd = tree.add_person(Person(given_names="Fremder", surname="Gast", gender="m"))

        # Eltern / Kind
        r_parent = find_relationship(tree, kind1.id, vater.id)
        self.assertEqual(r_parent["label"], "Vater")
        self.assertEqual(r_parent["steps"], 1)
        r_child = find_relationship(tree, vater.id, kind2.id)
        self.assertEqual(r_child["label"], "Tochter")

        # Geschwister & Halbgeschwister
        r_sib = find_relationship(tree, kind1.id, kind2.id)
        self.assertEqual(r_sib["label"], "Schwester")
        r_half = find_relationship(tree, kind1.id, halb.id)
        self.assertEqual(r_half["label"], "Halbbruder")

        # Cousin
        r_cousin = find_relationship(tree, kind1.id, cousin.id)
        self.assertIn("Cousin 1. Grades", r_cousin["label"])

        # Ehepartner & Ex-Partner
        r_spouse = find_relationship(tree, vater.id, mutter.id)
        self.assertEqual(r_spouse["label"], "Ehefrau")
        r_ex = find_relationship(tree, vater.id, ex_frau.id)
        self.assertEqual(r_ex["label"], "Ex-Partnerin")
        self.assertIn("geschieden", r_ex["detail"])

        # Adoptiert
        r_adopt_parent = find_relationship(tree, adopt.id, vater.id)
        self.assertEqual(r_adopt_parent["label"], "Adoptivvater")
        r_adopt_child = find_relationship(tree, vater.id, adopt.id)
        self.assertEqual(r_adopt_child["label"], "Adoptivsohn")

        # Nicht verbunden
        r_disc = find_relationship(tree, kind1.id, fremd.id)
        self.assertEqual(r_disc["label"], "Nicht direkt verwandt")
        self.assertIsNone(r_disc["steps"])
        self.assertEqual(r_disc["path"], [])

    def test_check_plausibility(self):
        tree = FamilyTree()
        # Tod vor Geburt
        p_dead_early = tree.add_person(
            Person(given_names="Werner", surname="Test", gender="m", birth_date="1950", death_date="1940")
        )
        # Kind vor Elternteil geboren
        p_parent = tree.add_person(
            Person(given_names="Eltern", surname="Jung", gender="f", birth_date="1990")
        )
        p_child = tree.add_person(
            Person(given_names="Kind", surname="Alt", gender="m", birth_date="1980")
        )
        tree.set_parents_for_child(p_child.id, p_parent.id, None)
        # Duplikat
        dup1 = tree.add_person(
            Person(given_names="Maria", surname="Müller", gender="f", birth_date="05.05.1975")
        )
        dup2 = tree.add_person(
            Person(given_names="Maria", surname="Müller", gender="f", birth_date="1975")
        )
        # Isolierte Person
        iso = tree.add_person(Person(given_names="Einsam", surname="Allein", gender="m", birth_date="1985"))

        issues = check_plausibility(tree, reference_year=2025)
        msgs = [i["message"] for i in issues]
        self.assertTrue(
            any(i["severity"] == "error" and p_dead_early.id in i["person_ids"] and "Sterbedatum" in i["message"] for i in issues),
            f"Death<birth missing in {msgs}",
        )
        self.assertTrue(
            any(i["severity"] == "error" and p_child.id in i["person_ids"] and "vor Elternteil" in i["message"] for i in issues),
            f"Child<parent missing in {msgs}",
        )
        self.assertTrue(
            any(i["severity"] == "warning" and dup1.id in i["person_ids"] and dup2.id in i["person_ids"] and "Duplikat" in i["message"] for i in issues),
            f"Duplicate missing in {msgs}",
        )
        self.assertTrue(
            any(i["severity"] == "info" and iso.id in i["person_ids"] and "keine familiären Verbindungen" in i["message"] for i in issues),
            f"Isolated missing in {msgs}",
        )

    def test_upcoming_calendar_birthdays_and_anniversaries(self):
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Anna", surname="Gold", gender="f", birth_date="15.05.1950"))
        p2 = tree.add_person(Person(given_names="Bernd", surname="Gold", gender="m", birth_date="20.06.1948"))
        f_gold = tree.link_partners(p1.id, p2.id, relation_type="married")
        f_gold.marriage_date = "25.05.1975"  # 50 Jahre am 25.05.2025 -> Goldene Hochzeit

        p3 = tree.add_person(Person(given_names="Clara", surname="Silber", gender="f", birth_date="10.05.1975"))
        p4 = tree.add_person(Person(given_names="David", surname="Silber", gender="m", birth_date="01.07.1974"))
        f_silber = tree.link_partners(p3.id, p4.id, relation_type="married")
        f_silber.marriage_date = "18.05.2000"  # 25 Jahre am 18.05.2025 -> Silberhochzeit

        # Verstorbene Person darf nicht erscheinen
        tree.add_person(Person(given_names="Opa", surname="Alt", gender="m", birth_date="12.05.1920", death_date="2005"))

        entries = upcoming_calendar(tree, today=date(2025, 5, 1), limit=20)
        days = [e["days_until"] for e in entries]
        self.assertEqual(days, sorted(days))
        self.assertFalse(any("Opa" in e["title"] for e in entries))

        silber = next((e for e in entries if e["kind"] == "anniversary" and e["years"] == 25), None)
        gold = next((e for e in entries if e["kind"] == "anniversary" and e["years"] == 50), None)
        self.assertIsNotNone(silber)
        self.assertIn("Silberhochzeit", silber["subtitle"])
        self.assertIsNotNone(gold)
        self.assertIn("Goldene Hochzeit", gold["subtitle"])
        self.assertEqual(ANNIVERSARY_NAMES[25], "Silberhochzeit")
        self.assertEqual(ANNIVERSARY_NAMES[50], "Goldene Hochzeit")


class TestVisualEngine(unittest.TestCase):
    def test_twelve_themes_and_relation_visuals(self):
        self.assertGreaterEqual(len(THEMES), 14)
        self.assertIn("Lebensbaum", THEMES)
        self.assertIn("Familienfest", THEMES)
        required_theme_keys = {
            "bg",
            "box_fill",
            "box_outline",
            "text",
            "line",
            "accent",
            "card_style",
            "couple_married",
            "couple_unmarried",
            "couple_divorced",
            "header_bg",
            "artwork",
            "connector_style",
            "card_radius",
            "ornament_color",
        }
        for name, theme in THEMES.items():
            self.assertTrue(required_theme_keys.issubset(theme.keys()), f"Missing keys in theme {name}")
            self.assertIn(theme["card_style"], {"classic", "modern", "double_border", "banner", "ornate"})
            self.assertIn(theme["artwork"], ARTWORK_STYLES, f"Invalid artwork in theme {name}")
            self.assertIn(theme["connector_style"], {"curved", "orthogonal"}, f"Invalid connector_style in {name}")
            self.assertIsInstance(theme["card_radius"], (int, float), f"Invalid card_radius in {name}")
            self.assertRegex(theme["ornament_color"], r"^#[0-9a-fA-F]{6}$", f"Invalid ornament_color in {name}")
            self.assertEqual(get_theme(name), theme)

        self.assertEqual(set(RELATION_VISUALS.keys()), set(RELATION_TYPES))
        for rel, spec in RELATION_VISUALS.items():
            for key in ("label_de", "label_en", "symbol", "pdf_symbol", "dashed"):
                self.assertIn(key, spec, f"Missing {key} in RELATION_VISUALS[{rel}]")

    def test_layout_hourglass_structure_and_no_overlap(self):
        tree = build_sample_tree()
        focus_id = tree.root_ids[0]  # Gideon: hat Eltern+Großeltern oben, Frau + 2 Kinder unten
        layout = layout_hourglass(tree, focus_id)
        nmap = layout.node_map()
        self.assertIn(focus_id, nmap)
        self.assertFalse(_boxes_overlap(layout.nodes))

        focus_y = nmap[focus_id].y
        # Vorfahren (Otto, Frieda, Wilhelm, Erna) liegen strikt oberhalb (kleineres y)
        for anc_id in tree.ancestors(focus_id):
            if anc_id != focus_id:
                self.assertIn(anc_id, nmap)
                self.assertLess(nmap[anc_id].y, focus_y)
        # Nachfahren (Clara, Ben) liegen strikt unterhalb (größeres y)
        for desc_id in tree.descendants(focus_id):
            if desc_id != focus_id:
                self.assertIn(desc_id, nmap)
                self.assertGreater(nmap[desc_id].y, focus_y)

        # layout_for_view unterstützt view="hourglass"
        via_dispatch = layout_for_view(tree, tree.root_ids, view="hourglass", focus_id=focus_id)
        self.assertEqual(len(via_dispatch.nodes), len(layout.nodes))

    def test_dashed_dotted_double_edges_in_pdf_and_svg_and_hourglass_export(self):
        tree = build_sample_tree()
        g = tree.root_ids[0]
        p_unm = tree.add_person(Person(given_names="Laura", surname="Frei", gender="f", birth_date="1955"))
        f_unm = tree.link_partners(g, p_unm.id, relation_type="unmarried")
        c_adopt = tree.add_person(Person(given_names="Finn", surname="Frei", gender="m", birth_date="1985"))
        tree.link_existing_child(f_unm.id, c_adopt.id, child_relation="adopted")

        p_div = tree.add_person(Person(given_names="Sven", surname="Alt", gender="m", birth_date="1974"))
        clara = next(p for p in tree.persons.values() if p.given_names == "Clara")
        f_div = tree.link_partners(clara.id, p_div.id, relation_type="divorced")
        f_div.divorce_date = "2005"

        p_part = tree.add_person(Person(given_names="Mona", surname="Neu", gender="f", birth_date="1976"))
        tree.link_partners(clara.id, p_part.id, relation_type="partnership")

        with tempfile.TemporaryDirectory() as tmp:
            # 1) PDF mit allen Kantentypen
            pdf_out = Path(tmp) / "edges.pdf"
            pages = export_view(tree, pdf_out, view="all", theme_name="Königlich", mode="fit")
            self.assertEqual(pages, 1)
            raw_pdf = pdf_out.read_bytes()
            self.assertTrue(raw_pdf.startswith(b"%PDF-1.4"))
            decompressed = _decompress_pdf_streams(raw_pdf)
            self.assertIn("[4 3] 0 d", decompressed)     # dashed (unmarried / adopted)
            self.assertIn("[1.5 2] 0 d", decompressed)   # dotted (divorced)

            # Direkter PDF.line-Test für double
            pdf_direct = PDF()
            pdf_direct.add_page(200, 200)
            pdf_direct.line(10, 50, 100, 50, color="#123456", lw=2.0, style="double")
            self.assertEqual(len(pdf_direct.pages[0]["stream"]), 2)

            # 2) SVG mit allen Kantentypen
            svg_out = Path(tmp) / "edges.svg"
            export_svg(tree, svg_out, view="all", theme_name="Nachthimmel")
            svg_text = svg_out.read_text(encoding="utf-8")
            self.assertIn('stroke-dasharray="6,4"', svg_text)  # dashed
            self.assertIn('stroke-dasharray="2,3"', svg_text)  # dotted
            self.assertIn("adopt.", svg_text)

            # 3) Hourglass PDF & SVG Export
            hg_pdf = Path(tmp) / "hourglass.pdf"
            hg_pages = export_view(tree, hg_pdf, view="hourglass", focus_id=g, theme_name="Antik-Urkunde", mode="fit")
            self.assertEqual(hg_pages, 1)
            self.assertTrue(hg_pdf.read_bytes().startswith(b"%PDF-1.4"))

            hg_svg = Path(tmp) / "hourglass.svg"
            export_svg(tree, hg_svg, view="hourglass", focus_id=g, theme_name="Kirschblüte")
            hg_svg_text = hg_svg.read_text(encoding="utf-8")
            self.assertIn("<svg", hg_svg_text)
            self.assertIn("Gideon", hg_svg_text)
            self.assertIn("Wilhelm", hg_svg_text)
            self.assertIn("Clara", hg_svg_text)


class TestAIAssistant(unittest.TestCase):
    def test_ai_config_save_load_and_env_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "XDG_CONFIG_HOME": tmp,
                "APPDATA": tmp,
                "MISTRAL_API_KEY": "env-mistral-secret",
                "GEMINI_API_KEY": "env-gemini-secret",
                "ANTIGRAVITY_API_KEY": "env-anti-secret",
            }
            with mock.patch.dict(os.environ, env, clear=False):
                cfg = AIConfig(provider="gemini", api_key="direct-key", model="gemini-2.5-pro")
                saved_path = save_ai_config(cfg)
                self.assertTrue(saved_path.is_file())
                loaded = load_ai_config()
                self.assertEqual(loaded.provider, "gemini")
                self.assertEqual(loaded.api_key, "direct-key")
                self.assertEqual(loaded.effective_api_key(), "direct-key")
                self.assertEqual(loaded.effective_model(), "gemini-2.5-pro")

                # Env-Fallback für alle 3 Provider, wenn api_key leer ist
                self.assertEqual(AIConfig(provider="mistral", api_key="").effective_api_key(), "env-mistral-secret")
                self.assertEqual(AIConfig(provider="gemini", api_key="").effective_api_key(), "env-gemini-secret")
                self.assertEqual(AIConfig(provider="antigravity", api_key="").effective_api_key(), "env-anti-secret")
                self.assertTrue(AIConfig(provider="mistral", api_key="").has_api_key())

    def test_merge_extracted_into_tree_adds_and_dedupes(self):
        tree = FamilyTree()
        existing = tree.add_person(
            Person(given_names="Gideon", surname="Mustermann", gender="m", birth_date="1950")
        )
        extracted = {
            "persons": [
                {
                    "given_names": "Dr. Gideon",
                    "surname": "Mustermann",
                    "birth_place": "Berlin",
                    "notes": "Ingenieur",
                },
                {
                    "given_names": "Anna",
                    "surname": "Mustermann",
                    "gender": "f",
                    "birth_date": "1952",
                },
                {
                    "given_names": "Lukas",
                    "surname": "Frei",
                    "gender": "m",
                    "birth_date": "1976",
                },
                {
                    "given_names": "Nina",
                    "surname": "Frei",
                    "gender": "f",
                    "birth_date": "1978",
                },
                {
                    "given_names": "Emil",
                    "surname": "Frei",
                    "gender": "m",
                    "birth_date": "2005",
                },
            ],
            "families": [
                {
                    "partner_names": ["Gideon Mustermann", "Anna Mustermann"],
                    "child_names": ["Lukas Frei"],
                    "relation_type": "married",
                    "marriage_date": "1974",
                },
                {
                    "partner_names": ["Lukas Frei", "Nina Frei"],
                    "child_names": ["Emil Frei"],
                    "relation_type": "unmarried",
                },
            ],
        }
        p_added, f_added = merge_extracted_into_tree(tree, extracted)
        self.assertEqual(p_added, 4)  # Gideon wurde dedupliziert
        self.assertEqual(f_added, 2)
        self.assertEqual(len(tree.persons), 5)
        self.assertEqual(existing.birth_place, "Berlin")
        self.assertIn("Ingenieur", existing.notes)

        rel_types = {f.relation_type for f in tree.families.values()}
        self.assertEqual(rel_types, {"married", "unmarried"})

        # Zweites Merge mit denselben Daten legt keine Duplikate an
        p_added2, f_added2 = merge_extracted_into_tree(tree, extracted)
        self.assertEqual(p_added2, 0)
        self.assertEqual(f_added2, 0)

    def test_generate_chronicle_html_offline_with_embedded_photo(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "gideon.png"
            photo.write_bytes(_TINY_PNG)
            gideon = tree.get_person(tree.root_ids[0])
            gideon.photo = str(photo)

            out_html = Path(tmp) / "chronik.html"
            result_path = generate_chronicle_html(
                tree,
                out_html,
                focus_id=gideon.id,
                view="all",
                theme_name="Pergament",
                use_ai=False,
            )
            self.assertEqual(result_path, out_html)
            content = out_html.read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE html>", content)
            self.assertIn("</html>", content)
            self.assertIn("Gideon", content)
            self.assertIn("data:image/png;base64,", content)
            expected_b64 = base64.b64encode(_TINY_PNG).decode("ascii")
            self.assertIn(expected_b64, content)

    def test_call_llm_mocked_providers(self):
        captured: list[tuple[str, dict, dict]] = []

        def make_urlopen(response_dict: dict):
            def _fake_urlopen(req, timeout=45):
                body = json.loads(req.data.decode("utf-8"))
                headers = {k.lower(): v for k, v in req.header_items()}
                captured.append((req.full_url, headers, body))
                raw = json.dumps(response_dict).encode("utf-8")
                cm = mock.MagicMock()
                cm.__enter__.return_value = io.BytesIO(raw)
                cm.__exit__.return_value = False
                return cm
            return _fake_urlopen

        # 1) Mistral
        captured.clear()
        mistral_cfg = AIConfig(provider="mistral", api_key="m-key-123")
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=make_urlopen({"choices": [{"message": {"content": '{"ok": true}'}}]}),
        ):
            reply = call_llm(mistral_cfg, "System", "User", json_mode=True)
        self.assertEqual(reply, '{"ok": true}')
        url, headers, body = captured[0]
        self.assertEqual(url, PROVIDERS["mistral"]["base_url"])
        self.assertEqual(headers["authorization"], "Bearer m-key-123")
        self.assertEqual(body["model"], PROVIDERS["mistral"]["model"])
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertEqual(len(body["messages"]), 2)

        # 2) Gemini
        captured.clear()
        gemini_cfg = AIConfig(provider="gemini", api_key="g-key-456")
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=make_urlopen(
                {"candidates": [{"content": {"parts": [{"text": "Hallo von Gemini"}]}}]}
            ),
        ):
            reply = call_llm(gemini_cfg, "SysPrompt", "UserPrompt", json_mode=True)
        self.assertEqual(reply, "Hallo von Gemini")
        url, headers, body = captured[0]
        self.assertIn(":generateContent?key=g-key-456", url)
        self.assertEqual(body["systemInstruction"]["parts"][0]["text"], "SysPrompt")
        self.assertEqual(body["contents"][0]["parts"][0]["text"], "UserPrompt")
        self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")

        # 3) Antigravity / OpenAI-kompatibel
        captured.clear()
        anti_cfg = AIConfig(
            provider="antigravity",
            api_key="a-key-789",
            base_url="http://localhost:9000/v1",
            model="custom-model",
        )
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=make_urlopen({"choices": [{"message": {"content": "Antwort Antigravity"}}]}),
        ):
            reply = call_llm(anti_cfg, "Sys", "Hallo", json_mode=False)
        self.assertEqual(reply, "Antwort Antigravity")
        url, headers, body = captured[0]
        self.assertEqual(url, "http://localhost:9000/v1/chat/completions")
        self.assertEqual(headers["authorization"], "Bearer a-key-789")
        self.assertEqual(body["model"], "custom-model")
        self.assertNotIn("response_format", body)


class TestExtendedNames(unittest.TestCase):
    def test_extended_name_helpers_and_effective_surname(self):
        # Geburtsname als Standard-Nachname, wenn surname leer ist
        p_birth_only = Person(
            given_names="Clara",
            middle_names="Maria Elisabeth",
            birth_name="Weber",
            surname="",
            gender="f",
        )
        self.assertEqual(p_birth_only.effective_surname(), "Weber")
        self.assertFalse(p_birth_only.has_changed_surname())
        self.assertFalse(p_birth_only.has_changed_given_name())
        self.assertEqual(p_birth_only.display_name_changes(), "")
        self.assertEqual(p_birth_only.all_given_names(), "Clara Maria Elisabeth")
        self.assertEqual(p_birth_only.full_name(), "Clara Maria Elisabeth Weber")

        # Geänderter Nachname + geänderter Vorname + Titel + Spitzname
        p_changed = Person(
            title="Dr.",
            given_names="Alex",
            middle_names="J.",
            birth_given_names="Alexander",
            birth_name="Schneider",
            surname="Bauer",
            nickname="Al",
            gender="d",
        )
        self.assertEqual(p_changed.effective_surname(), "Bauer")
        self.assertTrue(p_changed.has_changed_surname())
        self.assertTrue(p_changed.has_changed_given_name())
        self.assertEqual(p_changed.display_birth_name(), "geb. Schneider")
        self.assertEqual(p_changed.display_name_changes(), "geb. Schneider · ehem. Alexander")
        self.assertEqual(p_changed.full_name(), 'Dr. Alex J. Bauer „Al"')

        # Nur geänderter Vorname (gleicher Nachname)
        p_given_only = Person(
            given_names="Mina",
            birth_given_names="Wilhelmina",
            birth_name="Koch",
            surname="Koch",
            gender="f",
        )
        self.assertFalse(p_given_only.has_changed_surname())
        self.assertTrue(p_given_only.has_changed_given_name())
        self.assertEqual(p_given_only.display_name_changes(), "ehem. Wilhelmina")

    def test_json_and_gedcom_roundtrip_extended_names_and_twins(self):
        tree = FamilyTree()
        p1 = tree.add_person(
            Person(
                given_names="Gideon",
                middle_names="Heinrich Karl",
                birth_given_names="Gedeon",
                birth_name="Altmann",
                surname="Mustermann",
                gender="m",
                birth_date="10.03.1950",
            )
        )
        p2 = tree.add_person(
            Person(
                given_names="Anna",
                middle_names="Luise",
                birth_name="Beispiel",
                surname="Mustermann",
                gender="f",
                birth_date="1952",
            )
        )
        fam = tree.link_partners(p1.id, p2.id, relation_type="married")
        c1, _ = tree.add_child(
            p1.id,
            Person(
                given_names="Lukas",
                middle_names="Paul",
                birth_name="Mustermann",
                gender="m",
                birth_date="04.07.1980",
                birth_place="Berlin",
            ),
            fam_id=fam.id,
        )
        c2, _ = tree.add_twin(c1.id, Person(given_names="Lena", middle_names="Sophie", gender="f"))
        tree.root_ids = [p1.id]

        # 1) JSON-Roundtrip
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "v12.stammbaum.json"
            tree.save(path)
            loaded_json = FamilyTree.load(path)
            lg = loaded_json.get_person(p1.id)
            self.assertEqual(lg.middle_names, "Heinrich Karl")
            self.assertEqual(lg.birth_given_names, "Gedeon")
            self.assertEqual(lg.birth_name, "Altmann")
            self.assertEqual(lg.surname, "Mustermann")
            lfam = loaded_json.families[fam.id]
            self.assertEqual(lfam.twin_groups, [[c1.id, c2.id]])

        # 2) GEDCOM-Roundtrip
        ged = export_gedcom(tree)
        self.assertIn("2 _MIDN Heinrich Karl", ged)
        self.assertIn("2 _BIRTHGIVN Gedeon", ged)
        self.assertIn("1 _TWIN ", ged)

        loaded_ged = import_gedcom(ged)
        gg = next(p for p in loaded_ged.persons.values() if p.given_names == "Gideon")
        self.assertEqual(gg.middle_names, "Heinrich Karl")
        self.assertEqual(gg.birth_given_names, "Gedeon")
        self.assertEqual(gg.birth_name, "Altmann")
        self.assertEqual(gg.surname, "Mustermann")

        glukas = next(p for p in loaded_ged.persons.values() if p.given_names == "Lukas")
        glena = next(p for p in loaded_ged.persons.values() if p.given_names == "Lena")
        self.assertEqual(glukas.middle_names, "Paul")
        self.assertEqual(glena.middle_names, "Sophie")
        twins_of_lukas = loaded_ged.twins_of(glukas.id)
        self.assertEqual([t.id for t in twins_of_lukas], [glena.id])


class TestTwinsAndMultiples(unittest.TestCase):
    def test_add_twin_triplets_set_remove_and_cleanup(self):
        tree = FamilyTree()
        vater = tree.add_person(Person(given_names="Thomas", surname="Berg", gender="m", birth_date="1970"))
        mutter = tree.add_person(Person(given_names="Eva", surname="Berg", gender="f", birth_date="1972"))
        fam = tree.link_partners(vater.id, mutter.id, relation_type="married")

        t1, _ = tree.add_child(
            vater.id,
            Person(given_names="Max", surname="Berg", gender="m", birth_date="15.04.2000", birth_place="München"),
            fam_id=fam.id,
        )
        # Zwilling erbt Geburtsdatum, Geburtsort und Nachnamen
        t2, fam_t2 = tree.add_twin(t1.id, Person(given_names="Mia", gender="f"))
        self.assertEqual(fam_t2.id, fam.id)
        self.assertEqual(t2.birth_date, "15.04.2000")
        self.assertEqual(t2.birth_place, "München")
        self.assertEqual(t2.effective_surname(), "Berg")
        self.assertEqual(fam.twin_groups, [[t1.id, t2.id]])
        self.assertEqual([p.id for p in tree.twins_of(t1.id)], [t2.id])
        self.assertEqual([p.id for p in tree.twins_of(t2.id)], [t1.id])

        # 3. Zwilling -> Drillingsgruppe
        t3, _ = tree.add_twin(t1.id, Person(given_names="Moritz", gender="m"))
        self.assertEqual(fam.twin_groups, [[t1.id, t2.id, t3.id]])
        self.assertEqual({p.id for p in tree.twins_of(t1.id)}, {t2.id, t3.id})

        # remove_from_twins: 1 entfernen lässt 2er-Gruppe bestehen; noch 1 entfernen löst Gruppe auf
        tree.remove_from_twins(t3.id)
        self.assertEqual(fam.twin_groups, [[t1.id, t2.id]])
        self.assertEqual(tree.twins_of(t3.id), [])

        tree.remove_from_twins(t2.id)
        self.assertEqual(fam.twin_groups, [])
        self.assertEqual(tree.twins_of(t1.id), [])

        # set_twin_group setzt neue Gruppe
        tree.set_twin_group(fam.id, [t1.id, t2.id, t3.id])
        self.assertEqual(fam.twin_groups, [[t1.id, t2.id, t3.id]])

        # Cleanup bei unlink_child
        tree.unlink_child(fam.id, t3.id)
        self.assertEqual(fam.twin_groups, [[t1.id, t2.id]])
        self.assertNotIn(t3.id, fam.child_ids)

        # Cleanup bei delete_person (löst verbleibende 1er-Gruppe auf)
        tree.delete_person(t2.id)
        self.assertEqual(fam.twin_groups, [])
        self.assertEqual(tree.twins_of(t1.id), [])

    def test_twin_relationship_and_plausibility_warning(self):
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Stefan", surname="Wolf", gender="m", birth_date="1965"))
        p2 = tree.add_person(Person(given_names="Petra", surname="Wolf", gender="f", birth_date="1967"))
        fam = tree.link_partners(p1.id, p2.id, relation_type="married")

        t_m, _ = tree.add_child(
            p1.id, Person(given_names="Jan", surname="Wolf", gender="m", birth_date="02.02.1995"), fam_id=fam.id
        )
        t_f, _ = tree.add_twin(t_m.id, Person(given_names="Jana", gender="f"))
        t_d, _ = tree.add_twin(t_m.id, Person(given_names="Jona", gender="d"))

        r_sister = find_relationship(tree, t_m.id, t_f.id)
        self.assertEqual(r_sister["label"], "Zwillingsschwester")
        self.assertIn("Zwillinge", r_sister["detail"])

        r_brother = find_relationship(tree, t_f.id, t_m.id)
        self.assertEqual(r_brother["label"], "Zwillingsbruder")

        r_neutral = find_relationship(tree, t_m.id, t_d.id)
        self.assertEqual(r_neutral["label"], "Zwilling")

        # Gleiches Geburtsjahr -> keine Zwillings-Warnung
        issues_ok = check_plausibility(tree, reference_year=2025)
        self.assertFalse(any("Zwilling" in i["message"] or "Mehrling" in i["message"] for i in issues_ok))

        # Unterschiedliche Geburtsjahre bei Zwillingen -> Warnung
        t_d.birth_date = "02.02.1997"
        issues_bad = check_plausibility(tree, reference_year=2025)
        self.assertTrue(
            any(
                i["severity"] == "warning"
                and t_m.id in i["person_ids"]
                and t_d.id in i["person_ids"]
                and ("Zwilling" in i["message"] or "Mehrling" in i["message"])
                for i in issues_bad
            ),
            f"Twin birth year warning missing in {[i['message'] for i in issues_bad]}",
        )


class TestMultiPartnerAndTwinsLayout(unittest.TestCase):
    def test_add_child_targets_specific_marriage_and_two_wives_layout(self):
        tree = FamilyTree()
        mann = tree.add_person(Person(given_names="Heinrich", surname="König", gender="m", birth_date="1950"))
        frau1, fam1 = tree.add_partner(
            mann.id, Person(given_names="Erste", surname="König", gender="f", birth_date="1952")
        )
        fam1.relation_type = "divorced"
        fam1.divorce_date = "1982"

        frau2, fam2 = tree.add_partner(
            mann.id,
            Person(given_names="Zweite", surname="König", gender="f", birth_date="1958"),
            with_children=False,
        )
        fam2.relation_type = "married"
        fam2.marriage_date = "1985"

        k1, f_k1 = tree.add_child(mann.id, Person(given_names="Kind1", surname="König", gender="m"), fam_id=fam1.id)
        k2, f_k2 = tree.add_child(mann.id, Person(given_names="Kind2", surname="König", gender="f"), fam_id=fam2.id)
        self.assertEqual(f_k1.id, fam1.id)
        self.assertEqual(f_k2.id, fam2.id)
        self.assertEqual(fam1.child_ids, [k1.id])
        self.assertEqual(fam2.child_ids, [k2.id])

        layout = layout_descendants(tree, [mann.id])
        self.assertFalse(_boxes_overlap(layout.nodes))
        nmap = layout.node_map()
        # Reihenfolge: [partner_0 (frau1), primary (mann), partner_1 (frau2)]
        self.assertLess(nmap[frau1.id].x, nmap[mann.id].x)
        self.assertLess(nmap[mann.id].x, nmap[frau2.id].x)

        couple_edges = [e for e in layout.edges if e.kind == "couple"]
        self.assertEqual(len(couple_edges), 2)
        # Kante 1 verbindet frau1 <-> mann, Kante 2 verbindet mann <-> frau2 (nicht frau1 <-> frau2!)
        for e in couple_edges:
            # Keine direkte Brücke zwischen den äußeren Rändern von frau1 und frau2 über mann hinweg
            self.assertLess(abs(e.x2 - e.x1), BOX_W)
        left_edge = min(couple_edges, key=lambda e: min(e.x1, e.x2))
        right_edge = max(couple_edges, key=lambda e: min(e.x1, e.x2))
        self.assertAlmostEqual(left_edge.x1, nmap[frau1.id].x + BOX_W / 2, places=1)
        self.assertAlmostEqual(left_edge.x2, nmap[mann.id].x - BOX_W / 2, places=1)
        self.assertAlmostEqual(right_edge.x1, nmap[mann.id].x + BOX_W / 2, places=1)
        self.assertAlmostEqual(right_edge.x2, nmap[frau2.id].x - BOX_W / 2, places=1)

    def test_three_partner_layout_with_overhead_bridge_and_no_overlap(self):
        tree = FamilyTree()
        primary = tree.add_person(Person(given_names="Karl", surname="Reich", gender="m", birth_date="1945"))
        p0, f0 = tree.add_partner(primary.id, Person(given_names="Ehe1", surname="Reich", gender="f"))
        p1, f1 = tree.add_partner(primary.id, Person(given_names="Ehe2", surname="Reich", gender="f"), with_children=False)
        p2, f2 = tree.add_partner(primary.id, Person(given_names="Ehe3", surname="Reich", gender="f"), with_children=False)
        tree.add_child(primary.id, Person(given_names="C1", surname="Reich", gender="m"), fam_id=f0.id)
        tree.add_child(primary.id, Person(given_names="C2", surname="Reich", gender="f"), fam_id=f1.id)
        tree.add_child(primary.id, Person(given_names="C3", surname="Reich", gender="m"), fam_id=f2.id)

        layout = layout_descendants(tree, [primary.id])
        self.assertFalse(_boxes_overlap(layout.nodes))
        nmap = layout.node_map()
        self.assertLess(nmap[p0.id].x, nmap[primary.id].x)
        self.assertLess(nmap[primary.id].x, nmap[p1.id].x)
        self.assertLess(nmap[p1.id].x, nmap[p2.id].x)

        # Überkopf-Brücke für 3. Partner: mindestens eine horizontal verlaufende Couple-Kante oberhalb der Box-Oberkante
        box_top = nmap[primary.id].y - BOX_H / 2
        overhead = [
            e for e in layout.edges
            if e.kind == "couple" and e.y1 < box_top - 1.0 and e.y2 < box_top - 1.0
        ]
        self.assertGreaterEqual(len(overhead), 1)

    def test_twins_and_triplets_chevron_layout_no_overlap(self):
        tree = FamilyTree()
        vater = tree.add_person(Person(given_names="Paul", surname="Stern", gender="m", birth_date="1970"))
        mutter = tree.add_person(Person(given_names="Lisa", surname="Stern", gender="f", birth_date="1972"))
        fam = tree.link_partners(vater.id, mutter.id, relation_type="married")

        t1, _ = tree.add_child(vater.id, Person(given_names="Tim", surname="Stern", gender="m", birth_date="2000"), fam_id=fam.id)
        t2, _ = tree.add_twin(t1.id, Person(given_names="Tom", gender="m"))
        solo, _ = tree.add_child(vater.id, Person(given_names="Tina", surname="Stern", gender="f", birth_date="2003"), fam_id=fam.id)

        layout = layout_descendants(tree, [vater.id])
        self.assertFalse(_boxes_overlap(layout.nodes))
        twin_edges = [e for e in layout.edges if e.kind == "twin"]
        self.assertEqual(len(twin_edges), 2)
        # Gemeinsamer Apex (x1, y1) und Label "Zwillinge"
        self.assertAlmostEqual(twin_edges[0].x1, twin_edges[1].x1, places=3)
        self.assertAlmostEqual(twin_edges[0].y1, twin_edges[1].y1, places=3)
        self.assertIn("Zwillinge", [e.label for e in twin_edges])
        self.assertIn(solo.id, layout.node_map())

        # 3. Mehrling -> "Drillinge"
        tree.add_twin(t1.id, Person(given_names="Timo", gender="m"))
        layout3 = layout_descendants(tree, [vater.id])
        self.assertFalse(_boxes_overlap(layout3.nodes))
        triplet_edges = [e for e in layout3.edges if e.kind == "twin"]
        self.assertEqual(len(triplet_edges), 3)
        self.assertIn("Drillinge", [e.label for e in triplet_edges])


class TestV12ExportsAndThemes(unittest.TestCase):
    def test_pdf_svg_and_html_chronicle_with_twins_and_name_changes(self):
        tree = FamilyTree()
        p1 = tree.add_person(
            Person(
                given_names="Alex",
                middle_names="Maria",
                birth_given_names="Alexander",
                birth_name="Altmann",
                surname="Neumann",
                gender="d",
                birth_date="1970",
            )
        )
        p2 = tree.add_person(Person(given_names="Klara", surname="Neumann", gender="f", birth_date="1972"))
        fam = tree.link_partners(p1.id, p2.id, relation_type="married")
        t1, _ = tree.add_child(
            p1.id, Person(given_names="Ben", surname="Neumann", gender="m", birth_date="2001"), fam_id=fam.id
        )
        tree.add_twin(t1.id, Person(given_names="Bea", gender="f"))
        tree.root_ids = [p1.id]

        with tempfile.TemporaryDirectory() as tmp:
            # PDF
            pdf_out = Path(tmp) / "twins.pdf"
            pages = export_view(tree, pdf_out, view="all", theme_name="Klassisch", mode="fit")
            self.assertEqual(pages, 1)
            raw_pdf = pdf_out.read_bytes()
            self.assertTrue(raw_pdf.startswith(b"%PDF-1.4"))
            decompressed = _decompress_pdf_streams(raw_pdf)
            self.assertIn("Zwillinge", decompressed)
            self.assertIn("geb. Altmann", decompressed)
            self.assertIn("ehem. Alexander", decompressed)

            # SVG
            svg_out = Path(tmp) / "twins.svg"
            export_svg(tree, svg_out, view="all", theme_name="Modern")
            svg_text = svg_out.read_text(encoding="utf-8")
            self.assertIn("Zwillinge", svg_text)
            self.assertIn("geb. Altmann", svg_text)
            self.assertIn("ehem. Alexander", svg_text)

            # HTML-Chronik
            html_out = Path(tmp) / "chronik_v12.html"
            generate_chronicle_html(tree, html_out, focus_id=p1.id, view="all", theme_name="Klassisch", use_ai=False)
            html_text = html_out.read_text(encoding="utf-8")
            self.assertIn("Maria", html_text)
            self.assertIn("geb. Altmann", html_text)
            self.assertIn("ehem. Alexander", html_text)
            self.assertIn("twin-badge", html_text)
            self.assertIn("Bea", html_text)

    def test_all_twelve_themes_have_ui_chrome_keys(self):
        self.assertGreaterEqual(len(THEMES), 14)
        self.assertIn("Lebensbaum", THEMES)
        self.assertIn("Familienfest", THEMES)
        ui_keys = {
            "is_dark",
            "ui_bg",
            "ui_surface",
            "ui_surface_alt",
            "ui_border",
            "ui_text",
            "ui_muted",
            "ui_accent",
            "ui_accent_fg",
        }
        dark_themes = set()
        for name, theme in THEMES.items():
            self.assertTrue(ui_keys.issubset(theme.keys()), f"Missing UI keys in theme {name}")
            self.assertIsInstance(theme["is_dark"], bool, f"is_dark must be bool in {name}")
            if theme["is_dark"]:
                dark_themes.add(name)
            for k in ui_keys - {"is_dark"}:
                self.assertRegex(theme[k], r"^#[0-9a-fA-F]{6}$", f"Invalid color {k}={theme[k]} in {name}")
        self.assertEqual(dark_themes, {"Modern", "Nachthimmel"})


def build_large_four_gen_tree() -> FamilyTree:
    """Erstellt einen 36-Personen-Stammbaum über 4 Generationen für Layout- & Splitter-Tests."""
    tree = FamilyTree()
    # Generation 0 (Wurzelpaar)
    root_m = tree.add_person(
        Person(given_names="Heinrich", surname="Waldmann", gender="m", birth_date="10.03.1920", birth_place="Freiburg")
    )
    root_f = tree.add_person(
        Person(given_names="Martha", birth_name="Berger", surname="Waldmann", gender="f", birth_date="14.05.1922", birth_place="Freiburg")
    )
    f0 = tree.link_partners(root_m.id, root_f.id, relation_type="married")
    f0.marriage_date = "12.06.1974"
    f0.marriage_place = "Freiburg"
    tree.root_ids = [root_m.id]

    # Generation 1: 4 Kinder mit je einem Partner (8 Personen)
    g1_specs = [
        ("Stefan", "m", "1945", "Petra", "f", "married", "04.08.1970"),
        ("Sabine", "f", "1948", "Klaus", "m", "married", "21.09.1973"),
        ("Martin", "m", "1951", "Ulrike", "f", "divorced", ""),
        ("Heike", "f", "1954", "Bernd", "m", "unmarried", ""),
    ]
    g1_fams = []
    for idx, (gn, g, bd, sp_gn, sp_g, rel, mdate) in enumerate(g1_specs):
        child, _ = tree.add_child(
            root_m.id,
            Person(given_names=gn, surname="Waldmann", gender=g, birth_date=bd, birth_place="Freiburg"),
            fam_id=f0.id,
        )
        spouse, sfam = tree.add_partner(
            child.id,
            Person(given_names=sp_gn, surname="Waldmann", gender=sp_g, birth_date=str(int(bd) + 1)),
            with_children=False,
        )
        sfam.relation_type = rel
        if mdate:
            sfam.marriage_date = mdate
        elif rel == "divorced":
            sfam.divorce_date = "03.05.2008"
        g1_fams.append((child, sfam, idx))

    # Generation 2: je 3 Kinder pro Gen-1-Familie (12 Kinder) + 4 Partner (16 Personen)
    g2_couples = []
    for parent, pfam, b_idx in g1_fams:
        for c_idx in range(3):
            c_gender = "m" if (b_idx + c_idx) % 2 == 0 else "f"
            c_person, _ = tree.add_child(
                parent.id,
                Person(
                    given_names=f"Kind{b_idx + 1}_{c_idx + 1}",
                    surname="Waldmann",
                    gender=c_gender,
                    birth_date=str(1975 + b_idx * 2 + c_idx),
                    birth_place="Stuttgart",
                ),
                fam_id=pfam.id,
            )
            if c_idx == 0:
                sp_g = "f" if c_gender == "m" else "m"
                _, c_fam = tree.add_partner(
                    c_person.id,
                    Person(
                        given_names=f"Partner{b_idx + 1}",
                        surname="Waldmann",
                        gender=sp_g,
                        birth_date=str(1976 + b_idx * 2),
                    ),
                    with_children=False,
                )
                c_fam.marriage_date = f"1{b_idx}.05.200{b_idx + 1}"
                g2_couples.append((c_person, c_fam, b_idx))

    # Generation 3: 10 Urenkel (3 + 3 + 2 + 2 = 10 Personen -> gesamt 2 + 8 + 16 + 10 = 36)
    g3_counts = [3, 3, 2, 2]
    for (p2, fam2, b_idx), count in zip(g2_couples, g3_counts):
        for k in range(count):
            tree.add_child(
                p2.id,
                Person(
                    given_names=f"Urenkel{b_idx + 1}_{k + 1}",
                    surname="Waldmann",
                    gender="f" if k % 2 else "m",
                    birth_date=str(2005 + b_idx + k),
                    birth_place="München",
                ),
                fam_id=fam2.id,
            )

    return tree


class TestV13ThemesAndAIDesign(unittest.TestCase):
    def test_register_custom_theme_merges_validates_and_clamps(self):
        custom_name = "TestCustomV13Theme"
        try:
            registered = register_custom_theme(
                custom_name,
                {
                    "artwork": "botanical",
                    "connector_style": "curved",
                    "card_style": "banner",
                    "card_radius": 99.0,  # muss auf 24.0 begrenzt werden
                    "accent": "#11AA22",
                    "bg": "ungueltige-farbe",  # muss ignoriert und aus Basis-Theme behalten werden
                    "ornament_color": "#abcdef",
                    "motto": "Gemeinsam stark",
                    "monogram": "GW",
                },
            )
            self.assertEqual(registered, custom_name)
            self.assertIn(custom_name, THEMES)
            t = THEMES[custom_name]
            self.assertEqual(t["artwork"], "botanical")
            self.assertEqual(t["connector_style"], "curved")
            self.assertEqual(t["card_style"], "banner")
            self.assertEqual(t["card_radius"], 24.0)
            self.assertEqual(t["accent"], "#11aa22")
            self.assertRegex(t["bg"], r"^#[0-9a-fA-F]{6}$")
            self.assertEqual(t["ornament_color"], "#abcdef")
            self.assertEqual(t["motto"], "Gemeinsam stark")
            self.assertEqual(t["monogram"], "GW")
            # UI-Chrome-Schlüssel wurden automatisch ergänzt
            self.assertIn("ui_bg", t)
            self.assertIn("ui_text", t)
            self.assertIsInstance(t["is_dark"], bool)
        finally:
            THEMES.pop(custom_name, None)

        # Leerer Name fällt auf "Benutzerdefiniert" zurück
        fallback_name = "Benutzerdefiniert"
        existed = fallback_name in THEMES
        try:
            res = register_custom_theme("   ", {"artwork": "minimal", "card_radius": -5})
            self.assertEqual(res, fallback_name)
            self.assertEqual(THEMES[fallback_name]["card_radius"], 0.0)
        finally:
            if not existed:
                THEMES.pop(fallback_name, None)

    def test_suggest_ai_design_offline_surname_and_place_motifs(self):
        def _tree_for(surname: str, place: str, given: str = "Anna") -> FamilyTree:
            t = FamilyTree()
            p1 = t.add_person(Person(given_names=given, surname=surname, gender="f", birth_date="1960", birth_place=place))
            p2 = t.add_person(Person(given_names="Lukas", surname=surname, gender="m", birth_date="1958", birth_place=place))
            t.link_partners(p1.id, p2.id, relation_type="married")
            t.root_ids = [p1.id]
            return t

        expected_cases = [
            ("Waldmann", "Schwarzwald", "botanical"),
            ("Rosenkranz", "Lindau", "floral"),
            ("König", "Schlossburg", "vintage"),
            ("Sternlicht", "Sonnenstadt", "celestial"),
        ]
        for surname, place, expected_artwork in expected_cases:
            proposal = suggest_ai_design(_tree_for(surname, place), use_ai=False)
            self.assertEqual(proposal["artwork"], expected_artwork, f"Mismatch for {surname}/{place}")
            self.assertIn(proposal["layout_style"], LAYOUT_STYLES)
            self.assertIn(proposal["connector_style"], {"curved", "orthogonal"})
            self.assertTrue(proposal["name"])
            self.assertTrue(proposal["rationale"])
            self.assertTrue(proposal["motto"])
            self.assertTrue(proposal["monogram"])
            self.assertRegex(proposal["theme"]["bg"], r"^#[0-9a-fA-F]{6}$")
            self.assertRegex(proposal["theme"]["ornament_color"], r"^#[0-9a-fA-F]{6}$")

        # Default-Nachname (kein Motiv-Schlüsselwort) -> deterministischer Hash-Fallback
        default_tree = _tree_for("Xaverius", "Ulm")
        prop_a = suggest_ai_design(default_tree, use_ai=False)
        prop_b = suggest_ai_design(default_tree, use_ai=False)
        self.assertEqual(prop_a, prop_b)
        self.assertIn(prop_a["artwork"], ARTWORK_STYLES)
        self.assertIn(prop_a["layout_style"], LAYOUT_STYLES)

        # Mood-Prompt überschreibt Layout-Stil
        prop_mood = suggest_ai_design(default_tree, mood_prompt="Kompakt quer im Hochformat", use_ai=False)
        self.assertEqual(prop_mood["layout_style"], "horizontal")

    def test_suggest_ai_design_mocked_llm_json_and_fallback(self):
        tree = build_sample_tree()
        cfg = AIConfig(provider="mistral", api_key="mock-key-123")
        llm_payload = {
            "name": "Familie Mustermann – Atelier",
            "rationale": "Inspiriert von Berlin und Hamburg in warmen Aquarelltönen.",
            "motto": "Gemeinsam durch alle Zeiten",
            "monogram": "FM",
            "artwork": "watercolor",
            "connector_style": "curved",
            "layout_style": "tree_up",
            "card_style": "modern",
            "card_radius": 14.0,
            "theme": {
                "bg": "#fff",  # 3-stelliges Hex wird zu #ffffff normalisiert
                "accent": "#c48b47",
                "ornament_color": "#abc",
            },
        }
        with mock.patch("stammbaum.ai_assistant.call_llm", return_value=json.dumps(llm_payload)) as m_llm:
            proposal = suggest_ai_design(tree, config=cfg, mood_prompt="freundlich", use_ai=True)
            m_llm.assert_called_once()
        self.assertEqual(proposal["name"], "Familie Mustermann – Atelier")
        self.assertEqual(proposal["artwork"], "watercolor")
        self.assertEqual(proposal["layout_style"], "tree_up")
        self.assertEqual(proposal["monogram"], "FM")
        self.assertEqual(proposal["card_radius"], 14.0)
        self.assertEqual(proposal["theme"]["bg"], "#ffffff")
        self.assertEqual(proposal["theme"]["ornament_color"], "#aabbcc")
        self.assertRegex(proposal["theme"]["ui_bg"], r"^#[0-9a-fA-F]{6}$")

        # Ungültiges JSON vom LLM fällt sauber auf Offline-Vorschlag zurück
        with mock.patch("stammbaum.ai_assistant.call_llm", return_value="kein json"):
            fallback = suggest_ai_design(tree, config=cfg, use_ai=True)
        self.assertIn(fallback["artwork"], ARTWORK_STYLES)
        self.assertIn(fallback["layout_style"], LAYOUT_STYLES)


class TestV13DynamicLayoutsAndSplitters(unittest.TestCase):
    def test_layout_styles_registry(self):
        expected_keys = {"classic", "tree_up", "horizontal", "radial"}
        self.assertEqual(set(LAYOUT_STYLES.keys()), expected_keys)
        self.assertEqual(set(LAYOUT_STYLES_EN.keys()), expected_keys)

    def test_dynamic_layouts_36_persons_no_overlap_and_marriage_dates(self):
        tree = build_large_four_gen_tree()
        self.assertGreaterEqual(len(tree.persons), 30)
        roots = tree.top_roots()

        # 1) tree_up (Lebensbaum: Wurzeln unten, Nachfahren oben)
        lu = layout_tree_up(tree, roots)
        self.assertEqual(len(lu.nodes), len(tree.persons))
        self.assertFalse(_boxes_overlap(lu.nodes))
        nmap_u = lu.node_map()
        root_y = nmap_u[roots[0]].y
        urenkel_ids = [p.id for p in tree.persons.values() if p.given_names.startswith("Urenkel")]
        self.assertTrue(all(nmap_u[uid].y < root_y for uid in urenkel_ids))

        # 2) horizontal (links -> rechts)
        lh = layout_horizontal(tree, roots)
        self.assertEqual(len(lh.nodes), len(tree.persons))
        self.assertFalse(_boxes_overlap(lh.nodes))
        nmap_h = lh.node_map()
        root_x = nmap_h[roots[0]].x
        self.assertTrue(all(nmap_h[uid].x > root_x for uid in urenkel_ids))

        # 3) radial (Kreis / Fächer)
        lr = layout_radial(tree, roots)
        self.assertEqual(len(lr.nodes), len(tree.persons))
        self.assertFalse(_boxes_overlap(lr.nodes))
        self.assertGreater(lr.width, BOX_W)
        self.assertGreater(lr.height, BOX_H)

        # 4) layout_for_view Dispatch für alle 4 Stile + vollständiges Heiratsdatum "oo 12.06.1974"
        for style in ("classic", "tree_up", "horizontal", "radial"):
            lay = layout_for_view(tree, roots, view="descendants", layout_style=style)
            self.assertEqual(len(lay.nodes), len(tree.persons), f"Missing nodes in {style}")
            self.assertFalse(_boxes_overlap(lay.nodes), f"Overlapping boxes in {style}")
            couple_labels = [e.label for e in lay.edges if e.kind == "couple" and e.label]
            self.assertTrue(
                any("oo 12.06.1974" in lbl for lbl in couple_labels),
                f"Full marriage date missing in {style}: {couple_labels}",
            )

        # 5) recommend_orientation
        classic_lay = layout_for_view(tree, roots, view="descendants", layout_style="classic")
        self.assertEqual(recommend_orientation(classic_lay), "landscape")
        self.assertEqual(recommend_orientation(lh), "portrait")

    def test_split_tree_into_branches_and_by_generations(self):
        tree = build_large_four_gen_tree()
        roots = tree.top_roots()

        # 1) Intelligente Zweig-Aufteilung
        branch_pages = split_tree_into_branches(tree, roots, max_persons_per_page=14)
        self.assertGreaterEqual(len(branch_pages), 2)
        overview = branch_pages[0]
        self.assertIn("title", overview)
        self.assertIn("tree", overview)
        self.assertIn("page_refs", overview)
        self.assertEqual(overview["back_ref"], "")
        self.assertTrue(overview["page_refs"], "Page 1 should contain branch page_refs")
        self.assertTrue(
            any("→ S. 2" in ref or "-> S. 2" in ref for ref in overview["page_refs"].values()),
            f"Expected '→ S. 2' in {overview['page_refs']}",
        )
        for sub_page in branch_pages[1:]:
            self.assertTrue(sub_page["back_ref"], f"Missing back_ref on sub-page {sub_page['title']}")
            self.assertGreater(len(sub_page["tree"].persons), 0)

        # 2) Generationen-Aufteilung
        gen_pages = split_tree_by_generations(tree, roots, gens_per_page=2)
        self.assertGreaterEqual(len(gen_pages), 2)
        covered_ids: set[str] = set()
        for gp in gen_pages:
            self.assertIn("title", gp)
            self.assertIn("tree", gp)
            self.assertIn("root_ids", gp)
            self.assertIn("page_refs", gp)
            self.assertIn("back_ref", gp)
            covered_ids.update(gp["tree"].persons.keys())
        self.assertEqual(covered_ids, set(tree.persons.keys()))


class TestV13ArtisticPdfAndSvgExport(unittest.TestCase):
    def test_all_six_artworks_and_connector_styles_in_pdf_and_svg(self):
        tree = build_sample_tree()
        self.assertEqual(len(ARTWORK_STYLES), 7)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for art in ARTWORK_STYLES:
                pdf_out = tmp_path / f"art_{art}.pdf"
                pages = export_view(
                    tree,
                    pdf_out,
                    view="all",
                    mode="fit",
                    theme_name="Lebensbaum",
                    artwork=art,
                    connector_style="curved",
                    motto="Wurzeln & Flügel",
                )
                self.assertEqual(pages, 1)
                raw_pdf = pdf_out.read_bytes()
                self.assertTrue(raw_pdf.startswith(b"%PDF-1.4"), f"Invalid PDF for artwork={art}")

                svg_out = tmp_path / f"art_{art}.svg"
                res_path = export_svg(
                    tree,
                    svg_out,
                    view="all",
                    theme_name="Familienfest",
                    artwork=art,
                    connector_style="curved",
                    motto="Wurzeln & Flügel",
                )
                self.assertEqual(res_path, svg_out)
                svg_text = svg_out.read_text(encoding="utf-8")
                self.assertIn("<svg", svg_text)
                self.assertIn("Gideon", svg_text)
                self.assertIn("Wurzeln", svg_text)

            # Curved vs. orthogonal connectors
            pdf_curved = tmp_path / "curved.pdf"
            export_view(tree, pdf_curved, view="all", mode="fit", theme_name="Lebensbaum", connector_style="curved")
            self.assertIn(" c S", _decompress_pdf_streams(pdf_curved.read_bytes()))

            pdf_ortho = tmp_path / "ortho.pdf"
            export_view(tree, pdf_ortho, view="all", mode="fit", theme_name="Bauhaus", connector_style="orthogonal")
            self.assertTrue(pdf_ortho.read_bytes().startswith(b"%PDF-1.4"))

            svg_curved = tmp_path / "curved.svg"
            export_svg(tree, svg_curved, view="all", theme_name="Lebensbaum", connector_style="curved")
            self.assertIn("<path ", svg_curved.read_text(encoding="utf-8"))

            svg_ortho = tmp_path / "ortho.svg"
            export_svg(tree, svg_ortho, view="all", theme_name="Bauhaus", connector_style="orthogonal")
            self.assertIn("<line ", svg_ortho.read_text(encoding="utf-8"))

    def test_auto_orient_and_all_four_export_modes(self):
        tree = build_large_four_gen_tree()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # auto_orient=True: breiter classic-Baum -> Querformat (w > h)
            pdf_land = tmp_path / "auto_land.pdf"
            p_land = export_view(
                tree,
                pdf_land,
                view="all",
                page_label="Buch A4 (210×297 mm)",
                mode="fit",
                layout_style="classic",
                auto_orient=True,
                landscape=False,
            )
            self.assertEqual(p_land, 1)
            raw_land = pdf_land.read_bytes()
            m_land = re.search(rb"/MediaBox \[0 0 ([0-9.]+) ([0-9.]+)\]", raw_land)
            self.assertIsNotNone(m_land)
            self.assertGreater(float(m_land.group(1)), float(m_land.group(2)))

            # auto_orient=True: hoher horizontal-Baum -> Hochformat (h > w)
            pdf_port = tmp_path / "auto_port.pdf"
            p_port = export_view(
                tree,
                pdf_port,
                view="all",
                page_label="Buch A4 (210×297 mm)",
                mode="fit",
                layout_style="horizontal",
                auto_orient=True,
                landscape=False,
            )
            self.assertEqual(p_port, 1)
            raw_port = pdf_port.read_bytes()
            m_port = re.search(rb"/MediaBox \[0 0 ([0-9.]+) ([0-9.]+)\]", raw_port)
            self.assertIsNotNone(m_port)
            self.assertGreater(float(m_port.group(2)), float(m_port.group(1)))

            # Alle 4 Export-Modi: fit, smart_branches, generations, tile
            pdf_fit = tmp_path / "mode_fit.pdf"
            pages_fit = export_view(tree, pdf_fit, view="all", mode="fit", theme_name="Lebensbaum")
            self.assertEqual(pages_fit, 1)
            self.assertTrue(pdf_fit.read_bytes().startswith(b"%PDF-1.4"))

            pdf_branches = tmp_path / "mode_branches.pdf"
            pages_branches = export_view(
                tree, pdf_branches, view="all", mode="smart_branches", theme_name="Familienfest"
            )
            self.assertGreaterEqual(pages_branches, 2)
            raw_br = pdf_branches.read_bytes()
            self.assertTrue(raw_br.startswith(b"%PDF-1.4"))
            self.assertIn("S. 2", _decompress_pdf_streams(raw_br))

            pdf_gens = tmp_path / "mode_gens.pdf"
            pages_gens = export_view(
                tree, pdf_gens, view="all", mode="generations", theme_name="Lebensbaum"
            )
            self.assertGreaterEqual(pages_gens, 2)
            self.assertTrue(pdf_gens.read_bytes().startswith(b"%PDF-1.4"))

            pdf_tile = tmp_path / "mode_tile.pdf"
            pages_tile = export_view(
                tree,
                pdf_tile,
                view="all",
                page_label="Buch A4 (210×297 mm)",
                mode="tile",
                theme_name="Klassisch",
            )
            self.assertGreaterEqual(pages_tile, 2)
            raw_tile = pdf_tile.read_bytes()
            self.assertTrue(raw_tile.startswith(b"%PDF-1.4"))
            self.assertIn("Kachel R1/S1", _decompress_pdf_streams(raw_tile))


class TestV14Features(unittest.TestCase):
    """v1.4.0 Tests: Altersreihenfolge, Patriarch/Matriarchin, Geburtstagskalender & Chronik."""

    def _build_unordered_children_tree(self):
        tree = FamilyTree()
        pat = tree.add_person(
            Person(
                given_names="Heinrich",
                surname="Althaus",
                gender="m",
                birth_date="14.03.1945",
                death_date="20.11.2015",
            )
        )
        mat = tree.add_person(
            Person(
                given_names="Elisabeth",
                birth_name="Berger",
                surname="Althaus",
                gender="f",
                birth_date="22.07.1948",
            )
        )
        # Kinder bewusst unsortiert anlegen: 1985, 1972, 1979 + undatiert
        c1985 = tree.add_person(
            Person(given_names="Clara", surname="Althaus", gender="f", birth_date="05.11.1985")
        )
        c1972 = tree.add_person(
            Person(given_names="Anton", surname="Althaus", gender="m", birth_date="10.02.1972")
        )
        c_undated = tree.add_person(
            Person(given_names="Undat", surname="Althaus", gender="m", birth_date="")
        )
        c1979 = tree.add_person(
            Person(given_names="Berta", surname="Althaus", gender="f", birth_date="19.06.1979")
        )
        fam = tree.add_family(
            Family(
                partner_ids=[pat.id, mat.id],
                child_ids=[c1985.id, c1972.id, c_undated.id, c1979.id],
                marriage_date="12.05.1970",
                marriage_place="München",
            )
        )
        return tree, pat, mat, fam, c1972, c1979, c1985, c_undated

    def test_sorted_child_ids_oldest_first_and_twins_adjacent(self):
        tree, pat, mat, fam, c1972, c1979, c1985, c_undated = self._build_unordered_children_tree()
        self.assertEqual(
            tree.sorted_child_ids(fam),
            [c1972.id, c1979.id, c1985.id, c_undated.id],
        )

        # Zwillinge hinzufügen: Zwilling A (1975) und Zwilling B (undatiert) müssen nebeneinander bleiben
        tw_a = tree.add_person(
            Person(given_names="Max", surname="Althaus", gender="m", birth_date="03.04.1975")
        )
        tw_b = tree.add_person(
            Person(given_names="Moritz", surname="Althaus", gender="m", birth_date="")
        )
        fam.child_ids.extend([tw_b.id, tw_a.id])
        fam.twin_groups.append([tw_a.id, tw_b.id])

        ordered = tree.sorted_child_ids(fam)
        self.assertEqual(ordered[0], c1972.id)
        # Zwillinge liegen zwischen 1972 und 1979 und direkt nebeneinander
        idx_a = ordered.index(tw_a.id)
        idx_b = ordered.index(tw_b.id)
        self.assertEqual(abs(idx_a - idx_b), 1)
        self.assertGreater(min(idx_a, idx_b), ordered.index(c1972.id))
        self.assertLess(max(idx_a, idx_b), ordered.index(c1979.id))
        self.assertEqual(ordered[-1], c_undated.id)

    def test_patriarch_matriarch_and_main_lineage_generations(self):
        tree, pat, mat, fam, c1972, c1979, c1985, c_undated = self._build_unordered_children_tree()
        # Ehepartner & Enkel für ältestes Kind Anton (1972)
        sp_anton = tree.add_person(
            Person(given_names="Sabine", surname="Althaus", gender="f", birth_date="14.08.1974")
        )
        gc_young = tree.add_person(
            Person(given_names="Lukas", surname="Althaus", gender="m", birth_date="02.09.2005")
        )
        gc_old = tree.add_person(
            Person(given_names="Emma", surname="Althaus", gender="f", birth_date="18.01.2000")
        )
        fam_anton = tree.add_family(
            Family(
                partner_ids=[c1972.id, sp_anton.id],
                child_ids=[gc_young.id, gc_old.id],
                marriage_date="20.06.1998",
            )
        )

        # view="all": startet beim ältesten Gründungspaar Patriarch (m) & Matriarchin (f)
        p_all, m_all, f_all = tree.patriarch_matriarch(view="all")
        self.assertIsNotNone(p_all)
        self.assertIsNotNone(m_all)
        self.assertEqual(p_all.id, pat.id)
        self.assertEqual(m_all.id, mat.id)
        self.assertEqual(f_all.id, fam.id)

        gens_all = tree.main_lineage_generations(view="all")
        self.assertGreaterEqual(len(gens_all), 3)
        self.assertEqual([p.id for p in gens_all[0]], [pat.id, mat.id])
        self.assertEqual(
            [p.id for p in gens_all[1]],
            [c1972.id, c1979.id, c1985.id, c_undated.id],
        )
        self.assertEqual([p.id for p in gens_all[2]], [gc_old.id, gc_young.id])

        # Zweig-Ansicht (view="descendants" mit focus_id=c1972.id) startet beim gewählten Paar
        p_br, m_br, f_br = tree.patriarch_matriarch(focus_id=c1972.id, view="descendants")
        self.assertIsNotNone(p_br)
        self.assertIsNotNone(m_br)
        self.assertEqual(p_br.id, c1972.id)
        self.assertEqual(m_br.id, sp_anton.id)
        self.assertEqual(f_br.id, fam_anton.id)

        gens_br = tree.main_lineage_generations(focus_id=c1972.id, view="descendants")
        self.assertEqual([p.id for p in gens_br[0]], [c1972.id, sp_anton.id])
        self.assertEqual([p.id for p in gens_br[1]], [gc_old.id, gc_young.id])

    def test_layouts_and_branch_pages_oldest_first(self):
        tree, pat, mat, fam, c1972, c1979, c1985, _ = self._build_unordered_children_tree()

        roots = tree.top_roots()
        # Classic & tree_up: 1972.x < 1979.x < 1985.x
        for style in ("classic", "tree_up"):
            lay = layout_for_view(tree, roots, view="all", layout_style=style)
            by_id = {n.person_id: n for n in lay.nodes}
            self.assertLess(by_id[c1972.id].x, by_id[c1979.id].x, f"style={style}")
            self.assertLess(by_id[c1979.id].x, by_id[c1985.id].x, f"style={style}")

        # Horizontal: 1972.y < 1979.y < 1985.y
        lay_h = layout_for_view(tree, roots, view="all", layout_style="horizontal")
        by_id_h = {n.person_id: n for n in lay_h.nodes}
        self.assertLess(by_id_h[c1972.id].y, by_id_h[c1979.id].y)
        self.assertLess(by_id_h[c1979.id].y, by_id_h[c1985.id].y)

        # Zweig-Seiten (split_tree_into_branches) in Altersreihenfolge ältestes -> jüngstes Kind
        for idx, child in enumerate((c1985, c1972, c1979)):
            sp = tree.add_person(
                Person(given_names=f"Partner{idx}", surname="Test", gender="m", birth_date="1975")
            )
            k1 = tree.add_person(
                Person(given_names=f"Enkel{idx}a", surname="Althaus", gender="f", birth_date="2001")
            )
            k2 = tree.add_person(
                Person(given_names=f"Enkel{idx}b", surname="Althaus", gender="m", birth_date="2004")
            )
            tree.add_family(Family(partner_ids=[child.id, sp.id], child_ids=[k1.id, k2.id]))

        pages = split_tree_into_branches(tree, root_ids=roots, max_persons_per_page=4)
        self.assertGreaterEqual(len(pages), 4)
        branch_titles = [pg["title"] for pg in pages[1:]]
        pos_anton = next(i for i, t in enumerate(branch_titles) if "Anton" in t)
        pos_berta = next(i for i, t in enumerate(branch_titles) if "Berta" in t)
        pos_clara = next(i for i, t in enumerate(branch_titles) if "Clara" in t)
        self.assertLess(pos_anton, pos_berta)
        self.assertLess(pos_berta, pos_clara)

    def test_birthday_calendar_apis_monthly_ics_html(self):
        tree, pat, mat, fam, c1972, c1979, c1985, _ = self._build_unordered_children_tree()

        # 1) monthly_birthday_list: immer 12 Monate, include_deceased=False vs True
        months_living = monthly_birthday_list(tree, include_deceased=False, reference_year=2026)
        self.assertEqual(len(months_living), 12)
        self.assertEqual([m["month"] for m in months_living], list(range(1, 13)))
        self.assertEqual([m["month_name"] for m in months_living], GERMAN_MONTHS)
        living_ids = {e["person_id"] for m in months_living for e in m["entries"]}
        self.assertNotIn(pat.id, living_ids)  # verstorben
        self.assertIn(mat.id, living_ids)
        self.assertIn(c1972.id, living_ids)
        self.assertIn(c1979.id, living_ids)
        self.assertIn(c1985.id, living_ids)

        months_all = monthly_birthday_list(tree, include_deceased=True, reference_year=2026)
        all_ids = {e["person_id"] for m in months_all for e in m["entries"]}
        self.assertIn(pat.id, all_ids)
        march_entries = months_all[2]["entries"]
        self.assertTrue(any(e["person_id"] == pat.id and e["deceased"] for e in march_entries))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # 2) export_birthdays_ics: RFC 5545, BEGIN:VCALENDAR, RRULE:FREQ=YEARLY, CRLF
            ics_path = tmp_path / "geburtstage.ics"
            export_birthdays_ics(tree, ics_path, include_deceased=True, include_anniversaries=True)
            raw_ics = ics_path.read_bytes()
            self.assertIn(b"\r\n", raw_ics)
            # Keine nackten LF ohne vorangehendes CR
            self.assertNotIn(b"\n", raw_ics.replace(b"\r\n", b""))
            ics_text = raw_ics.decode("utf-8")
            self.assertTrue(ics_text.startswith("BEGIN:VCALENDAR\r\n"))
            self.assertIn("END:VCALENDAR", ics_text)
            self.assertIn("RRULE:FREQ=YEARLY", ics_text)
            self.assertIn("Anton Althaus", ics_text)
            self.assertIn("Heinrich Althaus", ics_text)

            # 3) export_birthday_calendar_html: alle 12 deutschen Monate + Theme-HTML
            html_path = tmp_path / "kalender.html"
            export_birthday_calendar_html(
                tree,
                html_path,
                theme_name="Lebensbaum",
                include_deceased=True,
                include_anniversaries=True,
                title="Familie Althaus – Geburtstagskalender",
            )
            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE html>", html_text)
            self.assertIn("Familie Althaus – Geburtstagskalender", html_text)
            for month_name in GERMAN_MONTHS:
                self.assertIn(month_name, html_text)
            self.assertIn("Anton Althaus", html_text)
            self.assertIn("Elisabeth", html_text)

    def test_chronicle_html_patriarch_first_and_branch_focus(self):
        tree, pat, mat, fam, c1972, c1979, c1985, _ = self._build_unordered_children_tree()
        sp_berta = tree.add_person(
            Person(given_names="Thomas", surname="Klein", gender="m", birth_date="01.04.1977")
        )
        kid_b2 = tree.add_person(
            Person(given_names="Noah", surname="Klein", gender="m", birth_date="15.08.2008")
        )
        kid_b1 = tree.add_person(
            Person(given_names="Mia", surname="Klein", gender="f", birth_date="10.03.2003")
        )
        tree.add_family(
            Family(partner_ids=[c1979.id, sp_berta.id], child_ids=[kid_b2.id, kid_b1.id])
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # view="all" (Offline-Chronik): Patriarch & Matriarchin zuerst, Kinder älteste -> jüngste
            out_all = generate_chronicle_html(
                tree,
                tmp_path / "chronik_all.html",
                view="all",
                config=None,
                use_ai=False,
            )
            html_all = out_all.read_text(encoding="utf-8")
            pos_pat = html_all.index("Heinrich Althaus")
            pos_mat = html_all.index("Elisabeth")
            pos_anton = html_all.index("Anton Althaus")
            pos_berta = html_all.index("Berta Althaus")
            pos_clara = html_all.index("Clara Althaus")
            self.assertLess(pos_pat, pos_anton)
            self.assertLess(pos_mat, pos_anton)
            self.assertLess(pos_anton, pos_berta)
            self.assertLess(pos_berta, pos_clara)

            # Zweig-Ansicht (view="descendants" mit focus_id=c1979.id): öffnet mit gewählter Fokus-Person
            out_branch = generate_chronicle_html(
                tree,
                tmp_path / "chronik_branch.html",
                focus_id=c1979.id,
                view="descendants",
                config=None,
                use_ai=False,
            )
            html_branch = out_branch.read_text(encoding="utf-8")
            pos_berta_br = html_branch.index("Berta Althaus")
            pos_mia = html_branch.index("Mia Klein")
            pos_noah = html_branch.index("Noah Klein")
            self.assertLess(pos_berta_br, pos_mia)
            self.assertLess(pos_mia, pos_noah)


class TestV15DynamicDesignAndBrandingFreeExports(unittest.TestCase):
    def test_parse_design_proposal_text_paste_json(self):
        tree = build_sample_tree()
        payload = {
            "name": "Familie Mustermann \u2013 Festlich",
            "rationale": "Per Paste uebernommen.",
            "motto": "Gemeinsam stark",
            "monogram": "M",
            "artwork": "festlich",
            "connector_style": "curved",
            "layout_style": "classic",
            "card_style": "modern",
            "card_radius": 10.0,
            "theme": {"accent": "#aa3344", "bg": "#fff8f0"},
        }
        fenced = "```json\n" + json.dumps(payload) + "\n```"
        prop = parse_design_proposal_text(fenced, tree)
        self.assertEqual(prop["artwork"], "festlich")
        self.assertEqual(prop["connector_style"], "curved")
        self.assertEqual(prop["theme"]["accent"], "#aa3344")
        self.assertEqual(prop["theme"]["bg"], "#fff8f0")
        self.assertIn("motto", prop)
        with self.assertRaises(ValueError):
            parse_design_proposal_text("kein json", tree)
        with self.assertRaises(ValueError):
            parse_design_proposal_text("[1, 2, 3]", tree)

    def test_festlich_artwork_in_pdf_and_svg(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pdf_out = tmp_path / "festlich.pdf"
            export_view(tree, pdf_out, view="all", mode="fit", theme_name="Klassisch", artwork="festlich")
            self.assertTrue(pdf_out.read_bytes().startswith(b"%PDF-1.4"))
            svg_out = tmp_path / "festlich.svg"
            export_svg(tree, svg_out, view="all", theme_name="Klassisch", artwork="festlich")
            self.assertIn("poster-artwork", svg_out.read_text(encoding="utf-8"))

    def test_exports_do_not_contain_software_name(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pdf_out = tmp_path / "b.pdf"
            export_view(tree, pdf_out, view="all", mode="fit", theme_name="Klassisch")
            svg_out = tmp_path / "b.svg"
            export_svg(tree, svg_out, view="all", theme_name="Klassisch")
            svg_text = svg_out.read_text(encoding="utf-8")
            self.assertNotIn("Gideon's Stammbaum", svg_text)
            self.assertNotIn("GideonsStammbaum", svg_text)
            self.assertIn("Familienstammbaum</text>", svg_text)
            chron = generate_chronicle_html(tree, tmp_path / "c.html", config=None, use_ai=False)
            html_text = chron.read_text(encoding="utf-8")
            self.assertNotIn("Gideon&rsquo;s Stammbaum", html_text)
            self.assertNotIn("zusammengestellt mit", html_text)
            cal_html = export_birthday_calendar_html(tree, tmp_path / "cal.html")
            cal_text = cal_html.read_text(encoding="utf-8")
            self.assertNotIn("Gideon&rsquo;s Stammbaum", cal_text)
            self.assertNotIn("Erstellt mit", cal_text)
            ics_path = export_birthdays_ics(tree, tmp_path / "b.ics")
            ics = ics_path.read_text(encoding="utf-8")
            self.assertNotIn("Gideon's Stammbaum", ics)
            ged = export_gedcom(tree)
            self.assertNotIn("Gideon's Stammbaum", ged)
            self.assertNotIn("GIDEONS_STAMMBAUM", ged)


class TestV15VersesAndEventImages(unittest.TestCase):
    def test_event_verse_images_and_marriage_verse_roundtrip(self):
        tree = build_sample_tree()
        p = next(iter(tree.persons.values()))
        ev = Event(kind="Taufe", date="01.05.1975", place="St. Marien",
                   note="Paten: …", verse="Der Herr ist mein Hirte", images=["/tmp/taufe1.jpg", "/tmp/taufe2.png"])
        p.events.append(ev)
        fam = next(iter(tree.families.values()))
        fam.marriage_verse = "Was Gott zusammengefügt hat …"
        raw = json.dumps(tree.to_dict(), ensure_ascii=False)
        loaded = FamilyTree.from_dict(json.loads(raw))
        lp = loaded.persons[p.id]
        self.assertEqual(lp.events[-1].verse, "Der Herr ist mein Hirte")
        self.assertEqual(lp.events[-1].images, ["/tmp/taufe1.jpg", "/tmp/taufe2.png"])
        self.assertEqual(loaded.families[fam.id].marriage_verse, "Was Gott zusammengefügt hat …")
        # Abwärtskompatibilität: alte Dateien ohne die neuen Felder laden sauber
        old = json.loads(raw)
        for pe in old["persons"]:
            for e in pe.get("events", []):
                e.pop("verse", None)
                e.pop("images", None)
        for fe in old["families"]:
            fe.pop("marriage_verse", None)
        loaded_old = FamilyTree.from_dict(old)
        self.assertEqual(loaded_old.persons[p.id].events[-1].verse, "")
        self.assertEqual(loaded_old.persons[p.id].events[-1].images, [])
        self.assertEqual(loaded_old.families[fam.id].marriage_verse, "")

    def test_chronicle_shows_verse_and_images_and_bundle_collects_event_images(self):
        tree = build_sample_tree()
        p = next(iter(tree.persons.values()))
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "taufe.png"
            img.write_bytes(base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
            ))
            p.events.append(Event(kind="Konfirmation", date="1990", verse="Gott ist Liebe", images=[str(img)]))
            fam = next(iter(tree.families.values()))
            fam.marriage_verse = "Trauvers-Test 1Joh4"
            html_path = generate_chronicle_html(tree, Path(tmp) / "c.html", config=None, use_ai=False)
            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn("Gott ist Liebe", html_text)
            self.assertIn("Trauvers-Test 1Joh4", html_text)
            self.assertIn("ev-img", html_text)
            self.assertIn("data:image/png;base64,", html_text)
            bundle_path = export_bundle(tree, Path(tmp) / "b.stammbaum.zip")
            with zipfile.ZipFile(bundle_path) as zf:
                names = zf.namelist()
                self.assertIn("media/taufe.png", names)
                data = json.loads(zf.read("tree.json").decode("utf-8"))
                ev_imgs = [e["images"] for pe in data["persons"] for e in pe.get("events", []) if e.get("images")]
                self.assertIn(["media/taufe.png"], ev_imgs)


class TestV16ChronikAquarellDesignSystem(unittest.TestCase):
    def test_chonik_aquarell_theme_and_chronicle_typography(self):
        self.assertIn("Chronik & Aquarell", THEMES)
        theme = get_theme("Chronik & Aquarell")
        self.assertEqual(theme["bg"], "#FCF9F2")
        self.assertEqual(theme["accent"], "#A04028")
        self.assertEqual(theme["male_bar"], "#51634F")
        self.assertEqual(theme["card_radius"], 0.0)
        self.assertEqual(theme["artwork"], "watercolor")
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            out = generate_chronicle_html(
                tree, Path(tmp) / "c.html", theme_name="Chronik & Aquarell", config=None, use_ai=False
            )
            text = out.read_text(encoding="utf-8")
            self.assertIn("Bodoni Moda", text)
            self.assertIn("Crimson Pro", text)
            self.assertIn("Spline Sans Mono", text)
            self.assertIn("--card-radius: 0.0px", text)
            pdf_out = Path(tmp) / "c.pdf"
            export_view(tree, pdf_out, view="all", mode="fit", theme_name="Chronik & Aquarell")
            self.assertTrue(pdf_out.read_bytes().startswith(b"%PDF-1.4"))


_TINY_JPG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAYEBQYFBAYGBQYHBwYIChAKCgkJChQODwwQFxQYGBcUFhYaHSUfGhsjHBYWICwgIyYnKSopGR8tMC0oMCUoKSj/"
    "2wBDAQcHBwoIChMKChMoGhYaKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCj/wAARCAAIAAgDASIAAhEBAxEB/"
    "8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2Jygg"
    "kKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXG"
    "x8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAEC"
    "AxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhY"
    "aHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDLooor50+2P//Z"
)

_FORBIDDEN_BRANDING = (
    "Gideon's Stammbaum",
    "GideonsStammbaum",
    "Gideon&rsquo;s Stammbaum",
    "zusammengestellt mit",
    "Erstellt mit",
    "GIDEONS_STAMMBAUM",
)


def _unique_jpeg_bytes(idx: int) -> bytes:
    """Erzeugt gültige 8x8-JPEG-Bytes mit eindeutigem COM-Marker für Deduplizierungstests."""
    marker = f"IMG{idx:04d}".encode("ascii")
    return b"\xff\xd8\xff\xfe" + len(marker + b"\x00\x00").to_bytes(2, "big") + marker + _TINY_JPG[2:]


def _decompress_pdf_page_streams(pdf_bytes: bytes) -> list[str]:
    streams: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, flags=re.DOTALL):
        try:
            streams.append(zlib.decompress(match.group(1)).decode("latin-1"))
        except zlib.error:
            pass
    return streams


def _assert_pdf_streams_balanced(testcase: unittest.TestCase, streams: list[str]) -> None:
    testcase.assertTrue(streams)
    for idx, stream in enumerate(streams):
        no_strings = re.sub(r"\((?:\\.|[^\\)])*\)", " () ", stream)
        q_depth = 0
        bt_depth = 0
        for tok in no_strings.split():
            if tok == "q":
                q_depth += 1
            elif tok == "Q":
                q_depth -= 1
                testcase.assertGreaterEqual(q_depth, 0, f"Stream {idx}: unmatched Q")
            elif tok == "BT":
                bt_depth += 1
                testcase.assertEqual(bt_depth, 1, f"Stream {idx}: nested BT")
            elif tok == "ET":
                bt_depth -= 1
                testcase.assertEqual(bt_depth, 0, f"Stream {idx}: unmatched ET")
        testcase.assertEqual(q_depth, 0, f"Stream {idx}: unclosed q state")
        testcase.assertEqual(bt_depth, 0, f"Stream {idx}: unclosed BT state")


class TestV16CozyOverhaulAndBookMemories(unittest.TestCase):
    def test_new_themes_default_and_i18n_parity(self):
        self.assertEqual(len(THEMES), 17)
        self.assertEqual(len(ARTWORK_STYLES), 7)
        self.assertIn("Bilderbuch", THEMES)
        self.assertIn("Kuschelig", THEMES)
        self.assertEqual(DEFAULT_THEME, "Bilderbuch")

        bilderbuch = get_theme("Bilderbuch")
        self.assertEqual(bilderbuch["artwork"], "botanical")
        self.assertEqual(bilderbuch["card_style"], "banner")
        self.assertEqual(bilderbuch["card_radius"], 15.0)
        self.assertFalse(bilderbuch["is_dark"])

        kuschelig = get_theme("Kuschelig")
        self.assertEqual(kuschelig["artwork"], "floral")
        self.assertEqual(kuschelig["card_style"], "double_border")
        self.assertEqual(kuschelig["card_radius"], 14.0)
        self.assertFalse(kuschelig["is_dark"])

        self.assertEqual(set(STRINGS["de"].keys()), set(STRINGS["en"].keys()))
        for lang in ("de", "en"):
            for key, val in STRINGS[lang].items():
                self.assertIsInstance(val, str)
                self.assertTrue(val, f"Empty i18n value for {lang}.{key}")
                val.encode("utf-8")

    def test_pdf_book_modes_with_memories_and_overflow_album(self):
        tree = build_large_four_gen_tree()
        root_m = tree.get_person(tree.root_ids[0])
        root_fam = tree.partner_families(root_m.id)[0]
        root_fam.marriage_verse = "Liebe traegt uns durch alle Zeiten – 1. Kor 13"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            portrait = tmp_path / "portrait_root.jpg"
            portrait.write_bytes(_unique_jpeg_bytes(0))
            root_m.photo = str(portrait)

            ev_imgs = []
            for idx in range(1, 10):
                p_img = tmp_path / f"mem_{idx}.jpg"
                p_img.write_bytes(_unique_jpeg_bytes(idx))
                ev_imgs.append(str(p_img))

            root_m.events.append(
                Event(
                    kind="Taufe",
                    date="01.04.1920",
                    place="Freiburg",
                    verse="Der Herr behuete deinen Ausgang und Eingang",
                    images=ev_imgs[:5],
                )
            )
            # Zweig-Personen mit eigenen Versen & Bildern anreichern, um Familienalbum-Überlauf auszulösen
            branch_fams = [f for f in tree.families.values() if f.id != root_fam.id]
            branch_fams[0].marriage_verse = "Gemeinsam wachsen unter einem Dach"
            for idx, fam in enumerate(branch_fams[:4], start=1):
                if fam.partner_ids:
                    partner = tree.get_person(fam.partner_ids[0])
                    if partner is not None:
                        partner.events.append(
                            Event(
                                kind="Konfirmation",
                                date=f"196{idx}",
                                verse=f"Zweigvers Nummer {idx}: Mut und Zuversicht",
                                images=[ev_imgs[(idx + 3) % len(ev_imgs)]],
                            )
                        )

            for mode in ("smart_branches", "generations"):
                pdf_out = tmp_path / f"book_{mode}.pdf"
                pages = export_view(
                    tree,
                    pdf_out,
                    view="all",
                    mode=mode,
                    theme_name="Bilderbuch",
                    include_memories=True,
                )
                self.assertGreaterEqual(pages, 3)
                raw = pdf_out.read_bytes()
                self.assertTrue(raw.startswith(b"%PDF-1.4"))
                self.assertIn(b"/Subtype /Image", raw)
                self.assertIn(b"/DCTDecode", raw)
                self.assertIn(b"/Times-Bold", raw)
                self.assertIn(b"/Times-Italic", raw)

                streams = _decompress_pdf_page_streams(raw)
                _assert_pdf_streams_balanced(self, streams)
                joined = "\n".join(streams)

                self.assertIn("S. 2", streams[0], f"Missing S. 2 cross-ref on page 1 in {mode}")
                self.assertIn("Familienalbum", streams[-1], f"Missing overflow Familienalbum in {mode}")
                self.assertNotIn("Familienalbum", streams[0])
                self.assertIn("Liebe traegt uns durch alle Zeiten", joined)
                self.assertIn("Der Herr behuete deinen Ausgang und Eingang", joined)
                for forbidden in _FORBIDDEN_BRANDING:
                    self.assertNotIn(forbidden, joined)

    def test_pdf_fit_without_memories_fonts_and_svg_xml_embedded_photos(self):
        tree = build_sample_tree()
        gideon = tree.get_person(tree.root_ids[0])
        fam = tree.partner_families(gideon.id)[0]
        fam.marriage_verse = "Unsichtbarer Vers bei include_memories=False"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            portrait = tmp_path / "gideon.jpg"
            portrait.write_bytes(_unique_jpeg_bytes(42))
            gideon.photo = str(portrait)
            ev_img = tmp_path / "taufe.jpg"
            ev_img.write_bytes(_unique_jpeg_bytes(43))
            gideon.events.append(Event(kind="Taufe", date="1950", verse="Taufspruch Test", images=[str(ev_img)]))

            pdf_fit = tmp_path / "fit_nomem.pdf"
            pages = export_view(
                tree,
                pdf_fit,
                view="all",
                mode="fit",
                theme_name="Kuschelig",
                include_memories=False,
            )
            self.assertEqual(pages, 1)
            raw = pdf_fit.read_bytes()
            self.assertTrue(raw.startswith(b"%PDF-1.4"))
            self.assertIn(b"/Times-Bold", raw)
            self.assertIn(b"/Times-Italic", raw)
            self.assertIn(b"/WinAnsiEncoding", raw)
            streams = _decompress_pdf_page_streams(raw)
            _assert_pdf_streams_balanced(self, streams)
            joined = "\n".join(streams)
            self.assertNotIn("Erinnerungen & Verse", joined)
            self.assertNotIn("Familienalbum", joined)
            self.assertNotIn("Unsichtbarer Vers", joined)

            # SVG: wohlgeformtes XML, kreisförmiges Foto via <clipPath> + <image>, Standardtitel & ohne Branding
            svg_out = tmp_path / "bilderbuch.svg"
            export_svg(tree, svg_out, view="all", theme_name="Bilderbuch", motto="Wurzeln & Flügel")
            svg_text = svg_out.read_text(encoding="utf-8")
            root = ET.fromstring(svg_text)
            self.assertTrue(root.tag.endswith("svg"))
            self.assertIn("<image", svg_text)
            self.assertIn("<clipPath", svg_text)
            self.assertIn("Familienstammbaum</text>", svg_text)
            for forbidden in _FORBIDDEN_BRANDING:
                self.assertNotIn(forbidden, svg_text)

            # Chronik & Aquarell behält scharfe Ecken in SVG & PDF
            svg_ca = tmp_path / "chronik_aquarell.svg"
            export_svg(tree, svg_ca, view="all", theme_name="Chronik & Aquarell")
            svg_ca_text = svg_ca.read_text(encoding="utf-8")
            ET.fromstring(svg_ca_text)
            self.assertIn('rx="0.0"', svg_ca_text)

    def test_html_chronicle_family_galleries_polaroids_and_branch_verse(self):
        tree = build_sample_tree()
        gideon = tree.get_person(tree.root_ids[0])
        clara = next(p for p in tree.persons.values() if p.given_names == "Clara")
        fam = tree.partner_families(gideon.id)[0]
        fam.marriage_verse = "Was Gott zusammenfügt, bleibt bestehen"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            p_photo = tmp_path / "gideon_port.jpg"
            p_photo.write_bytes(_unique_jpeg_bytes(10))
            gideon.photo = str(p_photo)

            ev_photo1 = tmp_path / "taufe_clara.jpg"
            ev_photo1.write_bytes(_unique_jpeg_bytes(11))
            doc_photo = tmp_path / "familienbild.png"
            doc_photo.write_bytes(_TINY_PNG)

            clara.events.append(
                Event(
                    kind="Taufe",
                    date="1975",
                    verse="Von allen Seiten umgibst du mich",
                    images=[str(ev_photo1)],
                )
            )
            gideon.documents.append(str(doc_photo))

            out_all = tmp_path / "chronik_v16.html"
            generate_chronicle_html(
                tree, out_all, view="all", theme_name="Bilderbuch", config=None, use_ai=False
            )
            html_text = out_all.read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE html>", html_text)
            self.assertIn('class="family-card"', html_text)
            self.assertIn("family-verses-gallery", html_text)
            self.assertIn("family-photo-gallery", html_text)
            self.assertIn("polaroid-img", html_text)
            self.assertIn("Von allen Seiten umgibst du mich", html_text)
            self.assertIn("Was Gott zusammenfügt, bleibt bestehen", html_text)
            self.assertIn("corner-svg", html_text)
            self.assertIn("<svg", html_text)
            self.assertIn("data:image/jpeg;base64,", html_text)
            for forbidden in _FORBIDDEN_BRANDING:
                self.assertNotIn(forbidden, html_text)

            # Zweigansicht behält marriage_verse ebenfalls
            out_branch = tmp_path / "chronik_branch_v16.html"
            generate_chronicle_html(
                tree,
                out_branch,
                focus_id=gideon.id,
                view="descendants",
                theme_name="Kuschelig",
                config=None,
                use_ai=False,
            )
            branch_text = out_branch.read_text(encoding="utf-8")
            self.assertIn("Was Gott zusammenfügt, bleibt bestehen", branch_text)
            self.assertIn("family-verses-gallery", branch_text)
            self.assertIn("family-photo-gallery", branch_text)

    def test_html_birthday_calendar_seasonal_styling_and_branding_free(self):
        tree = FamilyTree()
        p_win = tree.add_person(Person(given_names="Lukas", surname="Winter", gender="m", birth_date="15.01.1980"))
        p_spr = tree.add_person(Person(given_names="Klara", surname="Frühling", gender="f", birth_date="20.04.1982"))
        p_sum = tree.add_person(Person(given_names="Emil", surname="Sommer", gender="m", birth_date="10.07.2008"))
        p_aut = tree.add_person(Person(given_names="Nora", surname="Herbst", gender="f", birth_date="05.10.2011"))
        fam = tree.link_partners(p_win.id, p_spr.id, relation_type="married")
        fam.marriage_date = "18.06.2005"
        tree.link_existing_child(fam.id, p_sum.id)
        tree.link_existing_child(fam.id, p_aut.id)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for theme_name in ("Bilderbuch", "Kuschelig", "Nachthimmel", "Chronik & Aquarell"):
                cal_path = tmp_path / f"cal_{theme_name.replace(' ', '_')}.html"
                export_birthday_calendar_html(
                    tree,
                    cal_path,
                    theme_name=theme_name,
                    include_deceased=True,
                    include_anniversaries=True,
                    title="Familien-Geburtstagskalender",
                )
                cal_text = cal_path.read_text(encoding="utf-8")
                self.assertIn("<!DOCTYPE html>", cal_text)
                self.assertIn("Familien-Geburtstagskalender", cal_text)
                for month_name in GERMAN_MONTHS:
                    self.assertIn(month_name, cal_text)
                for season_cls in ("season-winter", "season-spring", "season-summer", "season-autumn"):
                    self.assertIn(season_cls, cal_text)
                for icon in ("❄️", "🌸", "☀️", "🍂"):
                    self.assertIn(icon, cal_text)
                self.assertIn("cal-corner-svg", cal_text)
                if theme_name == "Chronik & Aquarell":
                    self.assertIn("--card-radius: 0px", cal_text)
                for forbidden in _FORBIDDEN_BRANDING:
                    self.assertNotIn(forbidden, cal_text)


class TestV161CalendarYearSelection(unittest.TestCase):
    def _build_calendar_tree(self) -> FamilyTree:
        tree = FamilyTree()
        p1 = tree.add_person(
            Person(given_names="Lukas", surname="Sommer", gender="m", birth_date="15.03.1972")
        )
        p2 = tree.add_person(
            Person(given_names="Elena", surname="Sommer", gender="f", birth_date="14.06.1975")
        )
        p_leap = tree.add_person(
            Person(given_names="Schalt", surname="Kind", gender="d", birth_date="29.02.2000")
        )
        fam = tree.link_partners(p1.id, p2.id, relation_type="married")
        fam.marriage_date = "14.06.2002"
        tree.link_existing_child(fam.id, p_leap.id)
        return tree

    def test_html_calendar_custom_year_weekdays_and_leap_year(self):
        tree = self._build_calendar_tree()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cal_2027 = tmp_path / "cal_2027.html"
            export_birthday_calendar_html(
                tree,
                cal_2027,
                theme_name="Bilderbuch",
                include_deceased=False,
                include_anniversaries=True,
                title="Geburtstagskalender",
                reference_year=2027,
            )
            html_2027 = cal_2027.read_text(encoding="utf-8")
            self.assertIn("Jahr 2027", html_2027)
            self.assertIn("Jahres-Wandkalender 2027", html_2027)
            self.assertIn("Geburtstagskalender 2027", html_2027)
            self.assertIn("(55 J.)", html_2027)  # 2027 - 1972
            self.assertIn("25. Silberhochzeit", html_2027)  # 2027 - 2002
            # 15.03.2027 ist Montag -> Mo
            self.assertIn('<span class="cal-day-num">15.</span><span class="cal-wd">Mo</span>', html_2027)
            # 29.02. im Nicht-Schaltjahr 2027 crasht nicht und rendert ohne Wochentag
            self.assertIn('<span class="cal-day-num">29.</span>', html_2027)
            for forbidden in _FORBIDDEN_BRANDING:
                self.assertNotIn(forbidden, html_2027)

            # Schaltjahr 2028: 29.02.2028 ist Dienstag -> Di
            cal_2028 = tmp_path / "cal_2028.html"
            export_birthday_calendar_html(
                tree,
                cal_2028,
                theme_name="Kuschelig",
                reference_year=2028,
            )
            html_2028 = cal_2028.read_text(encoding="utf-8")
            self.assertIn("Jahr 2028", html_2028)
            self.assertIn('<span class="cal-day-num">29.</span><span class="cal-wd">Di</span>', html_2028)

            # Ungültige Jahre werden abgewiesen
            for bad_year in (0, -5, 10000, True):
                with self.assertRaises(ValueError):
                    export_birthday_calendar_html(tree, tmp_path / "bad.html", reference_year=bad_year)

    def test_ics_calendar_custom_year_and_legacy_default(self):
        tree = self._build_calendar_tree()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ics_2027 = tmp_path / "bdays_2027.ics"
            export_birthdays_ics(
                tree,
                ics_2027,
                include_deceased=False,
                include_anniversaries=True,
                reference_year=2027,
            )
            raw = ics_2027.read_bytes()
            self.assertIn(b"\r\n", raw)
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
            text_2027 = raw.decode("utf-8")
            self.assertIn("X-WR-CALNAME:Geburtstagskalender 2027", text_2027)
            self.assertIn("DTSTART;VALUE=DATE:20270315", text_2027)
            self.assertIn("DTSTART;VALUE=DATE:20270614", text_2027)
            self.assertIn("RRULE:FREQ=YEARLY", text_2027)
            self.assertIn("55 Jahre (2027)", text_2027)
            self.assertIn("25. Silberhochzeit (2027)", text_2027)
            self.assertNotIn("Gideon's Stammbaum", text_2027)

            # Legacy-Verhalten ohne reference_year bleibt erhalten
            ics_legacy = tmp_path / "bdays_legacy.ics"
            export_birthdays_ics(tree, ics_legacy, reference_year=None)
            text_legacy = ics_legacy.read_bytes().decode("utf-8")
            self.assertIn("X-WR-CALNAME:Geburtstagskalender\r\n", text_legacy)
            self.assertIn("DTSTART;VALUE=DATE:19720315", text_legacy)

            with self.assertRaises(ValueError):
                export_birthdays_ics(tree, tmp_path / "bad.ics", reference_year=0)

    def test_i18n_calendar_year_keys_parity(self):
        self.assertEqual(set(STRINGS["de"].keys()), set(STRINGS["en"].keys()))
        for key in (
            "cal_year_label",
            "cal_year_this",
            "cal_year_next",
            "cal_invalid_year",
            "cal_upcoming_year_header",
            "cal_yearly_count_year",
        ):
            self.assertIn(key, STRINGS["de"])
            self.assertIn(key, STRINGS["en"])


if __name__ == "__main__":
    unittest.main()



