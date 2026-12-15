"""Tests für das Export-Update (PDF, SVG & HTML-Familienbuch mit Heritage-Artworks)."""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from stammbaum import pdfexport
from stammbaum.htmlexport import export_familienbuch_html, export_html
from stammbaum.model import FamilyTree
from stammbaum.pdfexport import clear_heritage_asset_cache, export_svg, export_view


_FORBIDDEN_BRANDING = (
    "Gideon's Stammbaum",
    "GideonsStammbaum",
    "Gideon&rsquo;s Stammbaum",
    "zusammengestellt mit",
    "Erstellt mit",
    "GIDEONS_STAMMBAUM",
)


def _load_musterfamilie() -> FamilyTree:
    sample_path = REPO_ROOT / "examples" / "musterfamilie.stammbaum.json"
    return FamilyTree.load(sample_path)


def _decompress_pdf_streams(pdf_bytes: bytes) -> list[str]:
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


class TestExportUpdate(unittest.TestCase):
    def setUp(self) -> None:
        clear_heritage_asset_cache()
        self.tree = _load_musterfamilie()

    def test_pdf_heritage_exports_light_and_dark_themes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for theme_name in ("Bilderbuch", "Klassisch", "Chronik & Aquarell", "Nachthimmel"):
                pdf_out = tmp_path / f"{theme_name}.pdf"
                pages = export_view(
                    self.tree,
                    pdf_out,
                    view="all",
                    mode="fit",
                    theme_name=theme_name,
                    motto="Wurzeln & Flügel",
                )
                self.assertEqual(pages, 1)
                raw = pdf_out.read_bytes()
                self.assertTrue(raw.startswith(b"%PDF-1.4"))
                if pdfexport._PILImage is not None:
                    self.assertIn(b"/Subtype /Image", raw)
                    self.assertIn(b"/DCTDecode", raw)
                streams = _decompress_pdf_streams(raw)
                _assert_pdf_streams_balanced(self, streams)
                joined = "\n".join(streams)
                for forbidden in _FORBIDDEN_BRANDING:
                    self.assertNotIn(forbidden, joined)

    def test_pdf_multipage_deduplicates_heritage_image_xobjects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pdf_out = tmp_path / "tiled.pdf"
            pages = export_view(
                self.tree,
                pdf_out,
                view="all",
                page_label="Buch A5 (148×210 mm)",
                mode="tile",
                theme_name="Bilderbuch",
            )
            self.assertGreaterEqual(pages, 2)
            raw = pdf_out.read_bytes()
            streams = _decompress_pdf_streams(raw)
            _assert_pdf_streams_balanced(self, streams)
            # 6 eindeutige Heritage-Assets (Watermark + 4 Ecken + Crest) statt 6 * Seitenanzahl
            img_xobj_count = raw.count(b"/Subtype /Image")
            self.assertLessEqual(img_xobj_count, 8)

    def test_svg_heritage_artwork_and_minimal_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            svg_out = tmp_path / "bilderbuch.svg"
            export_svg(self.tree, svg_out, view="all", theme_name="Bilderbuch", motto="Wurzeln & Flügel")
            svg_text = svg_out.read_text(encoding="utf-8")
            root = ET.fromstring(svg_text)
            self.assertTrue(root.tag.endswith("svg"))
            self.assertIn("poster-artwork", svg_text)
            self.assertIn("heritage-corner-ornament", svg_text)
            self.assertIn("clip-header-crest", svg_text)
            self.assertIn("data:image/png;base64,", svg_text)
            self.assertIn("Familienstammbaum</text>", svg_text)
            for forbidden in _FORBIDDEN_BRANDING:
                self.assertNotIn(forbidden, svg_text)

            # Minimal-Artwork verzichtet auf Heritage-PNG-Overlays
            svg_min = tmp_path / "minimal.svg"
            export_svg(self.tree, svg_min, view="all", theme_name="Modern", artwork="minimal")
            min_text = svg_min.read_text(encoding="utf-8")
            ET.fromstring(min_text)
            self.assertNotIn("heritage-corner-ornament", min_text)
            self.assertNotIn("clip-header-crest", min_text)

    def test_html_familienbuch_export_with_embedded_heritage_artwork(self) -> None:
        self.assertIs(export_html, export_familienbuch_html)
        self.assertIs(pdfexport.export_familienbuch_html, export_familienbuch_html)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            html_out = tmp_path / "familienbuch.html"
            res = export_familienbuch_html(
                self.tree,
                html_out,
                view="all",
                theme_name="Bilderbuch",
                motto="Wurzeln geben Halt, Flügel geben Weite",
            )
            self.assertEqual(res, html_out)
            html_text = html_out.read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE html>", html_text)
            self.assertIn("cover-medallion", html_text)
            self.assertIn("cover-corner tl", html_text)
            self.assertIn("watermark-layer", html_text)
            self.assertIn("data:image/png;base64,", html_text)
            self.assertIn("<svg", html_text)
            self.assertIn("@media print", html_text)
            self.assertIn("@page", html_text)
            for forbidden in _FORBIDDEN_BRANDING:
                self.assertNotIn(forbidden, html_text)

            # Chronik & Aquarell behält Chronik-Typografie und scharfe Ecken
            html_ca = tmp_path / "chronik.html"
            export_familienbuch_html(self.tree, html_ca, theme_name="Chronik & Aquarell")
            ca_text = html_ca.read_text(encoding="utf-8")
            self.assertIn("Bodoni Moda", ca_text)
            self.assertIn("Crimson Pro", ca_text)
            self.assertIn("Spline Sans Mono", ca_text)
            self.assertIn("--card-radius: 0.0px", ca_text)

    def test_graceful_fallback_when_assets_missing(self) -> None:
        with patch.object(pdfexport, "_resolve_asset_path", return_value=None):
            clear_heritage_asset_cache()
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                pdf_out = tmp_path / "fallback.pdf"
                svg_out = tmp_path / "fallback.svg"
                html_out = tmp_path / "fallback.html"

                pages = export_view(self.tree, pdf_out, view="all", mode="fit", theme_name="Bilderbuch")
                self.assertEqual(pages, 1)
                raw = pdf_out.read_bytes()
                self.assertTrue(raw.startswith(b"%PDF-1.4"))
                _assert_pdf_streams_balanced(self, _decompress_pdf_streams(raw))

                export_svg(self.tree, svg_out, view="all", theme_name="Bilderbuch")
                svg_text = svg_out.read_text(encoding="utf-8")
                ET.fromstring(svg_text)
                self.assertNotIn("heritage-corner-ornament", svg_text)

                export_familienbuch_html(self.tree, html_out, view="all", theme_name="Bilderbuch")
                html_text = html_out.read_text(encoding="utf-8")
                self.assertIn("cover-medallion-fallback", html_text)
                for forbidden in _FORBIDDEN_BRANDING:
                    self.assertNotIn(forbidden, html_text)


if __name__ == "__main__":
    unittest.main()
