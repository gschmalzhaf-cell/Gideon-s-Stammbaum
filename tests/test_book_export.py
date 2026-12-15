"""Tests für Buchformate (2a) & dynamisches, immer lesbares Buch-/Seiten-Layout (2b)."""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from stammbaum.htmlexport import (
    BOOK_FORMATS as HTML_BOOK_FORMATS,
    export_familienbuch_html,
)
from stammbaum.layout import (
    BOX_H,
    BOX_W,
    MIN_READABLE_NAME_FS,
    MIN_READABLE_SCALE,
    estimate_page_capacity,
    layout_descendants,
    layout_dynamic,
    measure_layout_fit,
    split_tree_into_pages,
)
from stammbaum.model import Family, FamilyTree, Person
from stammbaum.pdfexport import (
    BOOK_FIT_MODES,
    BOOK_FORMATS,
    DEFAULT_BOOK_FORMAT,
    compute_printable_tree_area,
    export_book_pdf,
    export_view,
    get_book_format,
)


def _decompress_pdf_streams(raw: bytes) -> list[str]:
    streams: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.DOTALL):
        chunk = m.group(1)
        try:
            streams.append(zlib.decompress(chunk).decode("latin1", errors="replace"))
        except zlib.error:
            streams.append(chunk.decode("latin1", errors="replace"))
    return streams


def _extract_mediaboxes(raw: bytes) -> list[tuple[float, float]]:
    boxes: list[tuple[float, float]] = []
    for m in re.finditer(rb"/MediaBox \[0 0 ([0-9.]+) ([0-9.]+)\]", raw):
        boxes.append((float(m.group(1)), float(m.group(2))))
    return boxes


def _build_large_multigen_tree(n_branches: int = 4) -> FamilyTree:
    """Erzeugt einen großen 4-Generationen-Stammbaum (38+ Personen) für Stresstests."""
    tree = FamilyTree()
    root_m = tree.add_person(Person(given_names="Heinrich", surname="Chronik", gender="m", birth_date="1910", death_date="1988"))
    root_f = tree.add_person(Person(given_names="Elisabeth", surname="Chronik", birth_name="Weber", gender="f", birth_date="1914", death_date="1995"))
    tree.root_ids = [root_m.id]

    gen2_children: list[str] = []
    for b in range(n_branches):
        child = tree.add_person(
            Person(
                given_names=f"Kind{b + 1}",
                surname="Chronik",
                gender="m" if b % 2 == 0 else "f",
                birth_date=str(1936 + b * 3),
            )
        )
        spouse = tree.add_person(
            Person(
                given_names=f"Partner{b + 1}",
                surname="Chronik",
                gender="f" if b % 2 == 0 else "m",
                birth_date=str(1938 + b * 3),
            )
        )
        gen2_children.append(child.id)

        gen3_children: list[str] = []
        for g in range(3):
            gc = tree.add_person(
                Person(
                    given_names=f"Enkel{b + 1}_{g + 1}",
                    surname="Chronik",
                    gender="m" if g % 2 == 0 else "f",
                    birth_date=str(1962 + b * 2 + g * 2),
                )
            )
            gen3_children.append(gc.id)
            if g < 2:
                gc_sp = tree.add_person(
                    Person(
                        given_names=f"EnkelPartner{b + 1}_{g + 1}",
                        surname="Chronik",
                        gender="f" if g % 2 == 0 else "m",
                        birth_date=str(1964 + b * 2 + g * 2),
                    )
                )
                ug1 = tree.add_person(
                    Person(
                        given_names=f"Urenkel{b + 1}_{g + 1}a",
                        surname="Chronik",
                        gender="m",
                        birth_date=str(1992 + g),
                    )
                )
                ug2 = tree.add_person(
                    Person(
                        given_names=f"Urenkel{b + 1}_{g + 1}b",
                        surname="Chronik",
                        gender="f",
                        birth_date=str(1995 + g),
                    )
                )
                tree.add_family(
                    Family(
                        partner_ids=[gc.id, gc_sp.id],
                        child_ids=[ug1.id, ug2.id],
                        marriage_date=str(1990 + g),
                    )
                )

        tree.add_family(
            Family(
                partner_ids=[child.id, spouse.id],
                child_ids=gen3_children,
                marriage_date=str(1960 + b * 2),
            )
        )

    tree.add_family(
        Family(
            partner_ids=[root_m.id, root_f.id],
            child_ids=gen2_children,
            marriage_date="1934",
            marriage_verse="Gemeinsam durch alle Zeiten",
        )
    )
    return tree


def _build_wide_flat_tree(num_children: int = 10) -> FamilyTree:
    """Flache Familie mit sehr vielen Kindern in einer Generation."""
    tree = FamilyTree()
    p1 = tree.add_person(Person(given_names="Anton", surname="Breit", gender="m", birth_date="1950"))
    p2 = tree.add_person(Person(given_names="Berta", surname="Breit", gender="f", birth_date="1952"))
    tree.root_ids = [p1.id]
    kids: list[str] = []
    for idx in range(num_children):
        c = tree.add_person(
            Person(
                given_names=f"Kind{idx + 1}",
                surname="Breit",
                gender="m" if idx % 2 == 0 else "f",
                birth_date=str(1975 + idx),
            )
        )
        kids.append(c.id)
    tree.add_family(Family(partner_ids=[p1.id, p2.id], child_ids=kids, marriage_date="1974"))
    return tree


class TestBookFormatsRegistry(unittest.TestCase):
    def test_all_expected_book_formats_present_and_consistent(self):
        expected_keys = {
            "a4_landscape",
            "a4_portrait",
            "a5_portrait",
            "a5_landscape",
            "a3_landscape",
            "square_21",
            "letter_landscape",
            "letter_portrait",
        }
        self.assertTrue(expected_keys.issubset(set(BOOK_FORMATS.keys())))
        self.assertEqual(BOOK_FORMATS, HTML_BOOK_FORMATS)
        self.assertIn(DEFAULT_BOOK_FORMAT, BOOK_FORMATS)
        self.assertIn("auto", BOOK_FIT_MODES)
        self.assertIn("single_page", BOOK_FIT_MODES)

        for key, spec in BOOK_FORMATS.items():
            self.assertEqual(spec["key"], key)
            self.assertGreater(spec["width_mm"], 100.0)
            self.assertGreater(spec["height_mm"], 100.0)
            self.assertGreater(spec["width_pt"], 300.0)
            self.assertGreater(spec["height_pt"], 300.0)
            self.assertTrue(spec["label"])
            self.assertTrue(spec["short_label"])

            # Lookup per Key, Label und Short-Label funktioniert
            self.assertEqual(get_book_format(key)["key"], key)
            self.assertEqual(get_book_format(spec["label"])["key"], key)
            self.assertEqual(get_book_format(spec["short_label"])["key"], key)

        # Unbekanntes Format fällt sicher auf Standard zurück
        self.assertEqual(get_book_format("unbekanntes_format")["key"], DEFAULT_BOOK_FORMAT)
        self.assertEqual(get_book_format(None)["key"], DEFAULT_BOOK_FORMAT)


class TestBookFormatsPdfAndHtmlExport(unittest.TestCase):
    def setUp(self):
        muster_path = Path(ROOT) / "examples" / "musterfamilie.stammbaum.json"
        self.muster_tree = FamilyTree.load(muster_path)

    def test_export_book_pdf_all_formats_exact_mediabox(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for fmt_key, spec in BOOK_FORMATS.items():
                out_pdf = tmp_path / f"book_{fmt_key}.pdf"
                pages = export_book_pdf(
                    self.muster_tree,
                    out_pdf,
                    book_format=fmt_key,
                    fit_mode="auto",
                    theme_name="Klassisch",
                )
                self.assertGreaterEqual(pages, 1, f"Format {fmt_key} produced 0 pages")
                raw = out_pdf.read_bytes()
                self.assertTrue(raw.startswith(b"%PDF-1.4"))
                boxes = _extract_mediaboxes(raw)
                self.assertEqual(len(boxes), pages)
                for w_pt, h_pt in boxes:
                    self.assertAlmostEqual(w_pt, spec["width_pt"], delta=0.5, msg=f"Width mismatch for {fmt_key}")
                    self.assertAlmostEqual(h_pt, spec["height_pt"], delta=0.5, msg=f"Height mismatch for {fmt_key}")

    def test_export_view_accepts_book_format_and_fit_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "via_export_view_square.pdf"
            pages = export_view(
                self.muster_tree,
                out_pdf,
                book_format="square_21",
                fit_mode="single_page",
                theme_name="Lebensbaum",
            )
            self.assertEqual(pages, 1)
            boxes = _extract_mediaboxes(out_pdf.read_bytes())
            self.assertEqual(len(boxes), 1)
            self.assertAlmostEqual(boxes[0][0], BOOK_FORMATS["square_21"]["width_pt"], delta=0.5)
            self.assertAlmostEqual(boxes[0][1], BOOK_FORMATS["square_21"]["height_pt"], delta=0.5)

    def test_export_familienbuch_html_all_formats_page_css(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            shell_widths: dict[str, int] = {}
            for fmt_key, spec in BOOK_FORMATS.items():
                out_html = tmp_path / f"book_{fmt_key}.html"
                export_familienbuch_html(
                    self.muster_tree,
                    out_html,
                    book_format=fmt_key,
                    include_tree_svg=False,
                )
                html = out_html.read_text(encoding="utf-8")
                self.assertIn(f'data-book-format="{fmt_key}"', html)
                w_str = f"{spec['width_mm']:.1f}".rstrip("0").rstrip(".")
                h_str = f"{spec['height_mm']:.1f}".rstrip("0").rstrip(".")
                m_str = f"{spec['margin_mm']:.1f}".rstrip("0").rstrip(".")
                self.assertIn(f"size: {w_str}mm {h_str}mm;", html, f"@page size missing for {fmt_key}")
                self.assertIn(f"margin: {m_str}mm;", html, f"@page margin missing for {fmt_key}")

                m_shell = re.search(r"max-width:\s*min\(96vw,\s*(\d+)px\)", html)
                self.assertIsNotNone(m_shell, f"Responsive .book-shell width missing for {fmt_key}")
                shell_widths[fmt_key] = int(m_shell.group(1))

            # Containerbreite skaliert sinnvoll mit dem gewählten Buchformat
            self.assertLess(shell_widths["a5_portrait"], shell_widths["a4_landscape"])
            self.assertLess(shell_widths["a4_landscape"], shell_widths["a3_landscape"])


class TestDynamicReadableLayoutAndSplitting(unittest.TestCase):
    def setUp(self):
        self.large_tree = _build_large_multigen_tree(n_branches=4)
        self.assertGreaterEqual(len(self.large_tree.persons), 35)
        muster_path = Path(ROOT) / "examples" / "musterfamilie.stammbaum.json"
        self.muster_tree = FamilyTree.load(muster_path)

    def test_dynamic_layout_compresses_spacing_for_better_scale_without_overlaps(self):
        wide_tree = _build_wide_flat_tree(num_children=6)
        avail_w, avail_h = compute_printable_tree_area(
            (BOOK_FORMATS["a4_landscape"]["width_pt"], BOOK_FORMATS["a4_landscape"]["height_pt"]),
            margin=BOOK_FORMATS["a4_landscape"]["margin_pt"],
        )
        default_lay = layout_descendants(wide_tree, wide_tree.root_ids)
        default_m = measure_layout_fit(default_lay, avail_w, avail_h)

        dyn_lay, dyn_m = layout_dynamic(
            wide_tree,
            wide_tree.root_ids,
            avail_w=avail_w,
            avail_h=avail_h,
            allow_ultra_compact=True,
        )
        # Kompaktere Abstände führen zu spürbar größerem (lesbarerem) Maßstab
        self.assertGreater(dyn_m["scale"], default_m["scale"])
        self.assertEqual(len(dyn_lay.nodes), len(wide_tree.persons))

        # Keine überlappenden Karten im dynamischen Layout!
        for i, n1 in enumerate(dyn_lay.nodes):
            for n2 in dyn_lay.nodes[i + 1 :]:
                overlap_x = abs(n1.x - n2.x) < BOX_W - 0.5
                overlap_y = abs(n1.y - n2.y) < BOX_H - 0.5
                self.assertFalse(overlap_x and overlap_y, f"Cards overlap: {n1.person_id} vs {n2.person_id}")

    def test_format_aware_splitting_scales_pages_and_guarantees_readability(self):
        results: dict[str, list[dict]] = {}
        for fmt_key in ("a5_portrait", "a4_landscape", "a3_landscape"):
            spec = BOOK_FORMATS[fmt_key]
            avail_w, avail_h = compute_printable_tree_area(
                (spec["width_pt"], spec["height_pt"]),
                margin=spec["margin_pt"],
                has_motto=True,
                has_memories=False,
            )
            pages = split_tree_into_pages(
                self.large_tree,
                self.large_tree.root_ids,
                avail_w=avail_w,
                avail_h=avail_h,
                strategy="auto",
            )
            results[fmt_key] = pages
            self.assertGreaterEqual(len(pages), 2)

            # Jede Person des 38-Personen-Baums muss auf mindestens einer Seite erscheinen
            covered_ids: set[str] = set()
            for idx, page in enumerate(pages, start=1):
                covered_ids.update(page["tree"].persons.keys())
                m = page["fit_metrics"]
                self.assertGreaterEqual(
                    m["scale"],
                    MIN_READABLE_SCALE - 1e-6,
                    f"{fmt_key} page {idx} ({page['title']}) scale {m['scale']:.3f} < {MIN_READABLE_SCALE}",
                )
                self.assertGreaterEqual(
                    m["name_font_pt"],
                    MIN_READABLE_NAME_FS - 1e-6,
                    f"{fmt_key} page {idx} name font {m['name_font_pt']:.2f} < {MIN_READABLE_NAME_FS}",
                )
            self.assertEqual(covered_ids, set(self.large_tree.persons.keys()))

        # Kleineres Format (A5 Hochformat) braucht mehr Seiten als Großformat (A3 Querformat)
        self.assertGreater(len(results["a5_portrait"]), len(results["a3_landscape"]))

    def test_wide_flat_family_splits_cleanly_on_a5_portrait(self):
        wide_tree = _build_wide_flat_tree(num_children=10)
        spec = BOOK_FORMATS["a5_portrait"]
        avail_w, avail_h = compute_printable_tree_area(
            (spec["width_pt"], spec["height_pt"]),
            margin=spec["margin_pt"],
        )
        pages = split_tree_into_pages(
            wide_tree,
            wide_tree.root_ids,
            avail_w=avail_w,
            avail_h=avail_h,
            strategy="auto",
        )
        self.assertGreaterEqual(len(pages), 3)
        covered: set[str] = set()
        for p in pages:
            covered.update(p["tree"].persons.keys())
            self.assertGreaterEqual(p["fit_metrics"]["scale"], MIN_READABLE_SCALE - 1e-6)
        self.assertEqual(covered, set(wide_tree.persons.keys()))

    def test_pdf_rendered_fonts_never_drop_below_readable_floor(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for fmt_key in ("a5_portrait", "a4_landscape", "square_21"):
                out_pdf = tmp_path / f"large_{fmt_key}.pdf"
                pages = export_book_pdf(
                    self.large_tree,
                    out_pdf,
                    book_format=fmt_key,
                    fit_mode="auto",
                    include_memories=False,
                )
                self.assertGreaterEqual(pages, 2)
                raw = out_pdf.read_bytes()
                streams = _decompress_pdf_streams(raw)
                # /F4 ist Times-Bold (Karten-Personennamen & Titel)
                bold_sizes = [
                    float(m.group(1))
                    for st in streams
                    for m in re.finditer(r"/F4\s+([0-9.]+)\s+Tf", st)
                ]
                self.assertTrue(bold_sizes, f"No bold text found in {fmt_key}")
                # Mindest-Schriftgröße im gesamten PDF >= 6.5 pt (inkl. Karten-Namen >= 6.8 pt)
                self.assertGreaterEqual(
                    min(bold_sizes),
                    6.5,
                    f"Microscopic bold font {min(bold_sizes)} pt found in {fmt_key}",
                )

    def test_single_page_and_generations_and_tile_fit_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            p_single = export_book_pdf(
                self.large_tree,
                tmp_path / "large_single.pdf",
                book_format="a3_landscape",
                fit_mode="single_page",
                include_memories=False,
            )
            self.assertEqual(p_single, 1)

            p_gens = export_book_pdf(
                self.large_tree,
                tmp_path / "large_gens.pdf",
                book_format="a4_landscape",
                fit_mode="generations",
                include_memories=False,
            )
            self.assertGreaterEqual(p_gens, 2)

            p_tile = export_book_pdf(
                self.large_tree,
                tmp_path / "large_tile.pdf",
                book_format="a4_portrait",
                fit_mode="tile",
                include_memories=False,
            )
            self.assertGreaterEqual(p_tile, 2)

            # Musterfamilie passt auf A3 Querformat dynamisch auf 1 einzige Seite
            p_muster_a3 = export_book_pdf(
                self.muster_tree,
                tmp_path / "muster_a3.pdf",
                book_format="a3_landscape",
                fit_mode="auto",
                include_memories=False,
            )
            self.assertEqual(p_muster_a3, 1)

    def test_estimate_page_capacity_increases_with_format_size(self):
        cap_a5 = estimate_page_capacity(375.0, 480.0)
        cap_a4 = estimate_page_capacity(780.0, 480.0)
        cap_a3 = estimate_page_capacity(1120.0, 700.0)
        self.assertLess(cap_a5["max_cols"], cap_a4["max_cols"])
        self.assertLess(cap_a4["max_cols"], cap_a3["max_cols"])
        self.assertLess(cap_a5["max_persons_per_page"], cap_a3["max_persons_per_page"])


if __name__ == "__main__":
    unittest.main()
