"""Tests für Datenmodell, Layout, PDF/SVG-Export, GEDCOM, Krypto und Statistik."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stammbaum.crypto import decrypt_bytes, encrypt_bytes
from stammbaum.gedcom import export_gedcom, from_gedcom_date, import_gedcom, to_gedcom_date
from stammbaum.layout import BOX_H, BOX_W, layout_ancestors, layout_descendants
from stammbaum.model import FamilyTree, Person, date_sort_key
from stammbaum.pdfexport import export_svg, export_view
from stammbaum.stats import compute_statistics, timeline
from stammbaum.themes import MM_TO_PT, THEMES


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


if __name__ == "__main__":
    unittest.main()
