"""Tests für Datenmodell, Layout und PDF-Export (ohne GUI)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stammbaum.layout import BOX_W, layout_ancestors, layout_descendants
from stammbaum.model import FamilyTree, Person, date_sort_key
from stammbaum.pdfexport import export_view, render_tree_to_pdf
from stammbaum.themes import PAGE_SIZES, THEMES


def build_sample_tree() -> FamilyTree:
    tree = FamilyTree()
    gideon = tree.add_person(Person(given_names="Gideon", surname="Mustermann",
                                    gender="m", birth_date="01.01.1950", birth_place="Berlin"))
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
    vater = tree.add_parent(gideon.id, Person(given_names="Otto", surname="Mustermann",
                                              gender="m", birth_date="1920", death_date="1990"))[0]
    tree.root_ids = [gideon.id]
    assert vater.id != gideon.id
    return tree


class TestModel(unittest.TestCase):
    def test_relationships(self):
        tree = build_sample_tree()
        g = tree.root_ids[0]
        self.assertEqual(len(tree.children(g)), 2)
        self.assertEqual(len(tree.spouses(g)), 1)
        self.assertEqual(len(tree.parents(g)), 1)

    def test_subtrees(self):
        tree = build_sample_tree()
        g = tree.root_ids[0]
        self.assertIn(g, tree.descendants(g))
        self.assertEqual(len(tree.descendants(g)), 3)
        anc = tree.ancestors(g)
        self.assertEqual(len(anc), 2)

    def test_save_load_roundtrip(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "familie.stammbaum.json"
            tree.save(path)
            loaded = FamilyTree.load(path)
            self.assertEqual(set(loaded.persons), set(tree.persons))
            self.assertEqual(set(loaded.families), set(tree.families))
            g = loaded.root_ids[0]
            self.assertEqual(loaded.get_person(g).birth_name, "")
            self.assertEqual(loaded.get_person(g).surname, "Mustermann")

    def test_date_sort_key(self):
        self.assertEqual(date_sort_key("12.03.1950"), "1950-03-12")
        self.assertEqual(date_sort_key("1950-3-1"), "1950-03-01")
        self.assertEqual(date_sort_key("1950"), "1950")
        self.assertEqual(date_sort_key("März 1950"), "")


class TestLayout(unittest.TestCase):
    def test_descendants_no_overlap(self):
        tree = build_sample_tree()
        layout = layout_descendants(tree, tree.root_ids)
        self.assertGreaterEqual(len(layout.nodes), 3)
        xs = [n.x for n in layout.nodes]
        self.assertGreater(layout.width, BOX_W)
        # Geschwister duerfen sich nicht ueberlappen
        self.assertEqual(len(xs), len(set(xs)))

    def test_ancestors(self):
        tree = build_sample_tree()
        g = tree.root_ids[0]
        layout = layout_ancestors(tree, g)
        self.assertEqual(len(layout.nodes), 2)
        self.assertGreater(layout.height, 0)


class TestPdfExport(unittest.TestCase):
    def test_export_all_and_subtree(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            out1 = Path(tmp) / "poster.pdf"
            pages1 = export_view(tree, out1, view="all", page_label="Poster A2 (420×594 mm)",
                                 mode="fit", theme_name="Klassisch")
            data = out1.read_bytes()
            self.assertTrue(data.startswith(b"%PDF-1.4"))
            self.assertIn(b"%%EOF", data)
            self.assertGreaterEqual(pages1, 1)

            g = tree.root_ids[0]
            out2 = Path(tmp) / "teilbaum.pdf"
            pages2 = export_view(tree, out2, view="descendants", focus_id=g,
                                 page_label="Buch A4 (210×297 mm)", mode="tile",
                                 theme_name="Modern")
            self.assertTrue(out2.read_bytes().startswith(b"%PDF-1.4"))
            self.assertGreaterEqual(pages2, 1)

    def test_all_themes_render(self):
        tree = build_sample_tree()
        with tempfile.TemporaryDirectory() as tmp:
            for theme in THEMES:
                out = Path(tmp) / f"{theme}.pdf"
                export_view(tree, out, view="all", page_label="Buch A5 (148×210 mm)",
                            mode="fit", theme_name=theme)
                self.assertTrue(out.exists())


if __name__ == "__main__":
    unittest.main()
