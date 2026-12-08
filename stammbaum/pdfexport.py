"""PDF- und SVG-Exporter für Gideon's Stammbaum.

Erzeugt mehrseitige PDFs im Poster-, Buch- oder benutzerdefinierten Format
(mit WinAnsiEncoding für deutsche Umlaute und Sonderzeichen wie †, „, “).
Zeichnet Personen-Karten (mit Theme-Kartenstilen), orthogonale Verbindungslinien
(durchgezogen, gestrichelt, gepunktet, doppelt), Beziehungs-Badges, Legende,
Hintergrundfarbe und Fotos (mit Pillow für alle Bildformate, ohne Pillow
direkt für JPEGs). Zusätzlich: verlustfreier SVG-Export.
"""

from __future__ import annotations

import io
import math
import os
import zlib
from html import escape as html_escape
from pathlib import Path

from .layout import BOX_W, BOX_H, Edge, Layout, layout_for_view
from .model import FamilyTree
from .themes import PAGE_SIZES, RELATION_VISUALS, get_theme

try:
    from PIL import Image as _PILImage
except ImportError:  # pragma: no cover - optional dependency
    _PILImage = None


def _hex_to_rgb(color: str) -> tuple[float, float, float]:
    c = color.lstrip("#")
    if len(c) != 6:
        return (0.0, 0.0, 0.0)
    return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _fmt(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _esc_winansi(text: str) -> str:
    """Kodiert Text nach WinAnsi (cp1252) für PDF-Standard-Schriften."""
    raw = text.encode("cp1252", errors="replace")
    out: list[str] = []
    for b in raw:
        if b in (ord("("), ord(")"), ord("\\")):
            out.append("\\" + chr(b))
        elif b < 32 or b > 126:
            out.append(f"\\{b:03o}")
        else:
            out.append(chr(b))
    return "".join(out)


def _pdf_safe_label(text: str) -> str:
    """Ersetzt Nicht-WinAnsi-Beziehungssymbole durch PDF-kompatible Zeichen."""
    if not text:
        return text
    out = text
    for spec in RELATION_VISUALS.values():
        sym = spec.get("symbol", "")
        pdf_sym = spec.get("pdf_symbol", sym)
        if sym and sym != pdf_sym and sym in out:
            out = out.replace(sym, pdf_sym)
    return out


def _truncate_text(text: str, max_width: float, font_size: float) -> str:
    if not text or max_width <= 0:
        return ""
    avg_char = max(font_size * 0.52, 1.0)
    max_chars = max(3, int(max_width / avg_char))
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def _edge_color(edge: Edge, theme: dict) -> str:
    rel = getattr(edge, "relation_type", "") or ""
    if edge.kind == "couple":
        if rel in ("divorced", "separated"):
            return theme.get("couple_divorced", theme["line"])
        if rel == "unmarried":
            return theme.get("couple_unmarried", theme["accent"])
        return theme.get("couple_married", theme["accent"])
    if edge.kind == "twin":
        if rel in ("adopted", "foster", "step"):
            return theme.get("couple_unmarried", theme["accent"])
        return theme.get("accent", theme["line"])
    if rel in ("adopted", "foster", "step"):
        return theme.get("couple_unmarried", theme["accent"])
    return theme["line"]


def _person_name_changes(person) -> str:
    """Liefert Namensänderungen (geb. / ehem.) mit sicherem Fallback auf display_birth_name."""
    fn = getattr(person, "display_name_changes", None)
    if callable(fn):
        return fn()
    return person.display_birth_name()


def _load_photo_as_jpeg(path: str, max_px: int = 160) -> tuple[bytes, int, int] | None:
    """Lädt ein Foto als RGB-JPEG-Bytes + (Breite, Höhe) für PDF-DCTDecode."""
    if not path or not os.path.isfile(path):
        return None
    if _PILImage is not None:
        try:
            with _PILImage.open(path) as img:
                img = img.convert("RGB")
                img.thumbnail((max_px, max_px), _PILImage.Resampling.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=88)
                return buf.getvalue(), img.width, img.height
        except Exception:
            return None
    # Fallback ohne Pillow: nur echte JPEGs direkt einbetten
    if path.lower().endswith((".jpg", ".jpeg")):
        try:
            data = Path(path).read_bytes()
            w, h = _jpeg_size(data)
            if w > 1 and h > 1:
                return data, w, h
        except Exception:
            return None
    return None


class PDF:
    """Kompakter PDF-Writer: Seiten, Rechtecke, Clipping, Linien, Text, JPEG-Bilder."""

    def __init__(self) -> None:
        self.pages: list[dict] = []

    def add_page(self, width: float, height: float) -> list[str]:
        stream: list[str] = []
        self.pages.append({"w": width, "h": height, "stream": stream, "images": []})
        return stream

    def _page_images(self) -> list[dict]:
        return self.pages[-1]["images"]

    def push_clip(self, x: float, y: float, w: float, h: float) -> None:
        self.pages[-1]["stream"].append(
            f"q {_fmt(x)} {_fmt(y)} {_fmt(w)} {_fmt(h)} re W n"
        )

    def pop_state(self) -> None:
        self.pages[-1]["stream"].append("Q")

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        fill: str | None = None,
        stroke: str | None = None,
        lw: float = 1.0,
    ) -> None:
        s = self.pages[-1]["stream"]
        if fill:
            r, g, b = _hex_to_rgb(fill)
            s.append(f"{r:.3f} {g:.3f} {b:.3f} rg {_fmt(x)} {_fmt(y)} {_fmt(w)} {_fmt(h)} re f")
        if stroke:
            r, g, b = _hex_to_rgb(stroke)
            s.append(f"{r:.3f} {g:.3f} {b:.3f} RG {_fmt(lw)} w {_fmt(x)} {_fmt(y)} {_fmt(w)} {_fmt(h)} re S")

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        color: str = "#000000",
        lw: float = 1.0,
        style: str = "solid",
    ) -> None:
        r, g, b = _hex_to_rgb(color)
        s = self.pages[-1]["stream"]
        if style == "double":
            dx = x2 - x1
            dy = y2 - y1
            length = math.hypot(dx, dy)
            if length > 0.01:
                off = max(1.1, lw * 0.85)
                nx = -dy / length * off
                ny = dx / length * off
                sub_lw = max(0.5, lw * 0.65)
                s.append(
                    f"{r:.3f} {g:.3f} {b:.3f} RG {_fmt(sub_lw)} w "
                    f"{_fmt(x1 + nx)} {_fmt(y1 + ny)} m {_fmt(x2 + nx)} {_fmt(y2 + ny)} l S"
                )
                s.append(
                    f"{r:.3f} {g:.3f} {b:.3f} RG {_fmt(sub_lw)} w "
                    f"{_fmt(x1 - nx)} {_fmt(y1 - ny)} m {_fmt(x2 - nx)} {_fmt(y2 - ny)} l S"
                )
                return
        if style == "dashed":
            s.append(
                f"q [4 3] 0 d {r:.3f} {g:.3f} {b:.3f} RG {_fmt(lw)} w "
                f"{_fmt(x1)} {_fmt(y1)} m {_fmt(x2)} {_fmt(y2)} l S [] 0 d Q"
            )
            return
        if style == "dotted":
            s.append(
                f"q [1.5 2] 0 d {r:.3f} {g:.3f} {b:.3f} RG {_fmt(lw)} w "
                f"{_fmt(x1)} {_fmt(y1)} m {_fmt(x2)} {_fmt(y2)} l S [] 0 d Q"
            )
            return
        s.append(
            f"[] 0 d {r:.3f} {g:.3f} {b:.3f} RG {_fmt(lw)} w {_fmt(x1)} {_fmt(y1)} m {_fmt(x2)} {_fmt(y2)} l S"
        )

    def text(
        self,
        x: float,
        y: float,
        content: str,
        size: float = 10,
        color: str = "#000000",
        bold: bool = False,
    ) -> None:
        if not content:
            return
        r, g, b = _hex_to_rgb(color)
        font = "/F2" if bold else "/F1"
        self.pages[-1]["stream"].append(
            f"BT {r:.3f} {g:.3f} {b:.3f} rg {font} {_fmt(size)} Tf "
            f"{_fmt(x)} {_fmt(y)} Td ({_esc_winansi(content)}) Tj ET"
        )

    def text_centered(
        self,
        cx: float,
        y: float,
        content: str,
        size: float = 10,
        color: str = "#000000",
        bold: bool = False,
        max_width: float = BOX_W - 14,
    ) -> None:
        clipped = _truncate_text(content, max_width, size)
        approx_w = len(clipped) * size * 0.50
        self.text(cx - min(approx_w, max_width) / 2, y, clipped, size, color, bold)

    def jpeg_bytes(
        self, data: bytes, jw: int, jh: int, x: float, y: float, w: float, h: float
    ) -> None:
        name = f"/Im{len(self._page_images()) + 1}"
        self._page_images().append({"name": name, "data": data, "jw": jw, "jh": jh})
        self.pages[-1]["stream"].append(
            f"q {_fmt(w)} 0 0 {_fmt(h)} {_fmt(x)} {_fmt(y)} cm {name} Do Q"
        )

    def jpeg(self, path: str, x: float, y: float, w: float, h: float) -> None:
        loaded = _load_photo_as_jpeg(path)
        if loaded is not None:
            data, jw, jh = loaded
            self.jpeg_bytes(data, jw, jh, x, y, w, h)

    def save(self, path: str | Path) -> None:
        objects: list[bytes] = []

        def add(body: bytes) -> int:
            objects.append(body)
            return len(objects)  # 1-basierte Objektnummer

        font1 = add(
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
        )
        font2 = add(
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
        )
        page_ids: list[int] = []
        pages_obj_index = add(b"<< /Type /Pages /Kids [] /Count 0 >>")  # Platzhalter
        for page in self.pages:
            xobjects = ""
            res_entries = []
            for img in page["images"]:
                img_id = add(
                    b"<< /Type /XObject /Subtype /Image /Width "
                    + str(img["jw"]).encode()
                    + b" /Height "
                    + str(img["jh"]).encode()
                    + b" /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length "
                    + str(len(img["data"])).encode()
                    + b" >>\nstream\n"
                    + img["data"]
                    + b"\nendstream"
                )
                res_entries.append(f"{img['name']} {img_id} 0 R")
            if res_entries:
                xobjects = "/XObject << " + " ".join(res_entries) + " >>"
            content = "\n".join(page["stream"]).encode("latin-1", "replace")
            compressed = zlib.compress(content)
            content_id = add(
                b"<< /Length "
                + str(len(compressed)).encode()
                + b" /Filter /FlateDecode >>\nstream\n"
                + compressed
                + b"\nendstream"
            )
            page_id = add(
                (
                    "<< /Type /Page /Parent "
                    + str(pages_obj_index)
                    + " 0 R /MediaBox [0 0 "
                    + _fmt(page["w"])
                    + " "
                    + _fmt(page["h"])
                    + "] /Resources << /Font << /F1 "
                    + str(font1)
                    + " 0 R /F2 "
                    + str(font2)
                    + " 0 R >> "
                    + xobjects
                    + " >> /Contents "
                    + str(content_id)
                    + " 0 R >>"
                ).encode()
            )
            page_ids.append(page_id)
        kids = " ".join(f"{pid} 0 R" for pid in page_ids)
        objects[pages_obj_index - 1] = (
            f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()
        )
        catalog_id = add(f"<< /Type /Catalog /Pages {pages_obj_index} 0 R >>".encode())

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = [0]
        for i, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
        xref_pos = len(out)
        out += f"xref\n0 {len(objects) + 1}\n".encode()
        out += b"0000000000 65535 f \n"
        for off in offsets[1:]:
            out += f"{off:010d} 00000 n \n".encode()
        out += (
            f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode()
        Path(path).write_bytes(bytes(out))


def _jpeg_size(data: bytes) -> tuple[int, int]:
    """Liest Breite/Höhe aus einem JPEG (SOF0/SOF2-Segment)."""
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h = int.from_bytes(data[i + 5:i + 7], "big")
            w = int.from_bytes(data[i + 7:i + 9], "big")
            return w, h
        length = int.from_bytes(data[i + 2:i + 4], "big")
        i += 2 + length
    return 1, 1


def _draw_legend_pdf(pdf: PDF, margin: float, pw: float, theme: dict) -> None:
    """Zeichnet eine kompakte Beziehungs-Legende unten links."""
    items = [
        ("Verheiratet", "solid", theme.get("couple_married", theme["accent"])),
        ("Unverheiratet/Eltern", "dashed", theme.get("couple_unmarried", theme["accent"])),
        ("Geschieden", "dotted", theme.get("couple_divorced", theme["line"])),
        ("Adoptiert", "dashed", theme.get("line", "#666666")),
        ("Zwillinge", "twin", theme.get("accent", theme["line"])),
    ]
    box_h = 18.0
    box_y = margin
    box_w = min(pw - 2 * margin, 440.0)
    if box_w < 120.0:
        return
    legend_bg = theme.get("header_bg", theme["box_fill"])
    pdf.rect(margin, box_y, box_w, box_h, fill=legend_bg, stroke=theme["line"], lw=0.6)

    cur_x = margin + 8.0
    mid_y = box_y + box_h / 2.0
    line_len = 14.0
    font_size = 6.8
    for label, style, col in items:
        item_w = line_len + 4.0 + len(label) * font_size * 0.52 + 10.0
        if cur_x + item_w > margin + box_w - 4.0:
            break
        if style == "twin":
            apex_x = cur_x + line_len / 2.0
            pdf.line(apex_x, mid_y + 3.5, cur_x + 1.5, mid_y - 3.5, col, 1.3, style="solid")
            pdf.line(apex_x, mid_y + 3.5, cur_x + line_len - 1.5, mid_y - 3.5, col, 1.3, style="solid")
        else:
            pdf.line(cur_x, mid_y, cur_x + line_len, mid_y, col, 1.3, style=style)
        pdf.text(cur_x + line_len + 4.0, mid_y - 2.3, label, font_size, theme["text"])
        cur_x += item_w


def render_tree_to_pdf(
    tree: FamilyTree,
    layout: Layout,
    path: str | Path,
    page_size: tuple[float, float] = (595.0, 842.0),
    mode: str = "fit",
    theme_name: str = "Klassisch",
    margin: float = 30.0,
    title: str = "Gideon's Stammbaum",
    bg_color: str | None = None,
    landscape: bool = False,
) -> int:
    """Rendert das Layout in ein PDF.

    mode "fit": kompletter Baum auf eine Seite skaliert (Poster).
    mode "tile": Baum in Seiten-Kacheln fester Skalierung (Buch/Poster mehrseitig).
    Gibt die Seitenzahl zurück.
    """
    theme = get_theme(theme_name)
    page_bg = bg_color or theme["bg"]
    pdf = PDF()
    pw, ph = (max(page_size), min(page_size)) if landscape else page_size
    header_h = 38.0
    legend_h = 24.0
    avail_w = max(pw - 2 * margin, 50.0)
    avail_h = max(ph - 2 * margin - header_h - legend_h, 50.0)

    if not layout.nodes:
        pdf.add_page(pw, ph)
        pdf.rect(0, 0, pw, ph, fill=page_bg)
        _draw_header(pdf, pw, ph, margin, title, theme, 1, 1)
        pdf.text(margin, ph - margin - 52, "Keine Personen vorhanden.", 11, theme["subtext"])
        _draw_legend_pdf(pdf, margin, pw, theme)
        pdf.save(path)
        return 1

    layout_min_x = min(n.x for n in layout.nodes) - BOX_W / 2
    layout_max_x = max(n.x for n in layout.nodes) + BOX_W / 2
    layout_min_y = min(n.y for n in layout.nodes) - BOX_H / 2
    layout_max_y = max(n.y for n in layout.nodes) + BOX_H / 2
    if layout.edges:
        layout_min_x = min(layout_min_x, min(min(e.x1, e.x2) for e in layout.edges))
        layout_max_x = max(layout_max_x, max(max(e.x1, e.x2) for e in layout.edges))
        layout_min_y = min(layout_min_y, min(min(e.y1, e.y2) for e in layout.edges) - 10.0)
        layout_max_y = max(layout_max_y, max(max(e.y1, e.y2) for e in layout.edges))
    content_w = max(layout_max_x - layout_min_x, BOX_W)
    content_h = max(layout_max_y - layout_min_y, BOX_H)

    if mode == "fit":
        scale = min(avail_w / content_w, avail_h / content_h, 1.8)
        extra_x = (avail_w - content_w * scale) / 2.0
        extra_y = (avail_h - content_h * scale) / 2.0
        pdf.add_page(pw, ph)
        pdf.rect(0, 0, pw, ph, fill=page_bg)
        _draw_header(pdf, pw, ph, margin, title, theme, 1, 1)
        pdf.push_clip(margin - 2, margin + legend_h - 2, avail_w + 4, avail_h + 4)

        def to_x(x: float, _ox: float) -> float:
            return margin + extra_x + (x - layout_min_x) * scale

        def to_y(y: float, _oy: float) -> float:
            return ph - margin - header_h - extra_y - (y - layout_min_y) * scale

        _draw_layout(pdf, tree, layout, theme, scale, to_x, to_y, 0.0, 0.0)
        pdf.pop_state()
        _draw_legend_pdf(pdf, margin, pw, theme)
    else:
        # Kachelmodus (Buch / mehrseitiges Poster): lesbare 100-%-Skalierung (0.85 pt/px)
        scale = 0.85
        cols = max(1, math.ceil((content_w * scale - 1.0) / avail_w))
        rows = max(1, math.ceil((content_h * scale - 1.0) / avail_h))
        total_pages = cols * rows

        def to_x(x: float, ox: float) -> float:
            return margin + (x - layout_min_x) * scale - ox

        def to_y(y: float, oy: float) -> float:
            return ph - margin - header_h - (y - layout_min_y) * scale + oy

        for row in range(rows):
            for col in range(cols):
                off_x = col * avail_w
                off_y = row * avail_h
                pdf.add_page(pw, ph)
                pdf.rect(0, 0, pw, ph, fill=page_bg)
                page_no = row * cols + col + 1
                _draw_header(pdf, pw, ph, margin, title, theme, page_no, total_pages)
                pdf.push_clip(margin - 2, margin + legend_h - 2, avail_w + 4, avail_h + 4)
                _draw_layout(pdf, tree, layout, theme, scale, to_x, to_y, off_x, off_y)
                pdf.pop_state()
                _draw_legend_pdf(pdf, margin, pw, theme)

    pdf.save(path)
    return len(pdf.pages)


def _draw_header(
    pdf: PDF,
    pw: float,
    ph: float,
    margin: float,
    title: str,
    theme: dict,
    page_no: int,
    total: int,
) -> None:
    header_bg = theme.get("header_bg")
    if header_bg:
        pdf.rect(margin, ph - margin - 26, pw - 2 * margin, 24, fill=header_bg)
    pdf.text(margin + 6, ph - margin - 18, title, 14, theme["text"], bold=True)
    if total > 1:
        pdf.text(pw - margin - 72, ph - margin - 16, f"Seite {page_no}/{total}", 9, theme["subtext"])
    pdf.line(margin, ph - margin - 26, pw - margin, ph - margin - 26, theme["line"], 0.9)


def _draw_card_pdf(
    pdf: PDF,
    left: float,
    bottom: float,
    w: float,
    h: float,
    fill: str,
    bar_color: str,
    theme: dict,
    scale: float,
) -> tuple[float, float, float]:
    """Zeichnet den Kartenrahmen gemäß theme['card_style'].

    Gibt (content_left, content_bottom, content_height) zurück.
    """
    card_style = theme.get("card_style", "classic")
    shadow = theme.get("box_shadow")
    outline = theme["box_outline"]
    accent = theme["accent"]

    if card_style == "modern":
        # Klare, flache Karte mit kräftigem linkem Farbstreifen
        pdf.rect(left, bottom, w, h, fill=fill, stroke=outline, lw=max(0.6, 1.0 * scale))
        bar_w = max(3.0, 6.5 * scale)
        pdf.rect(left, bottom, bar_w, h, fill=bar_color)
        return left + bar_w, bottom, h

    if card_style == "banner":
        if shadow:
            pdf.rect(left + 2.0 * scale, bottom - 2.0 * scale, w, h, fill=shadow)
        pdf.rect(left, bottom, w, h, fill=fill, stroke=outline, lw=max(0.6, 1.1 * scale))
        banner_h = max(4.5, 9.5 * scale)
        pdf.rect(left, bottom + h - banner_h, w, banner_h, fill=bar_color)
        return left + 2.0 * scale, bottom, h - banner_h

    if card_style in ("double_border", "ornate"):
        if shadow:
            pdf.rect(left + 2.0 * scale, bottom - 2.0 * scale, w, h, fill=shadow)
        pdf.rect(left, bottom, w, h, fill=fill, stroke=outline, lw=max(0.7, 1.2 * scale))
        inset = max(1.8, 3.2 * scale)
        if w > inset * 4 and h > inset * 4:
            pdf.rect(
                left + inset,
                bottom + inset,
                w - 2 * inset,
                h - 2 * inset,
                stroke=accent,
                lw=max(0.4, 0.7 * scale),
            )
        # Dekorative Eck-Akzente
        corner = max(2.2, (4.2 if card_style == "ornate" else 3.0) * scale)
        pdf.rect(left, bottom + h - corner, corner, corner, fill=accent)
        pdf.rect(left + w - corner, bottom + h - corner, corner, corner, fill=accent)
        pdf.rect(left, bottom, corner, corner, fill=accent)
        pdf.rect(left + w - corner, bottom, corner, corner, fill=accent)
        bar_w = max(1.8, 3.2 * scale)
        pdf.rect(left + inset, bottom + inset, bar_w, max(1.0, h - 2 * inset), fill=bar_color)
        return left + inset + bar_w, bottom + inset, max(1.0, h - 2 * inset)

    # classic (Standard)
    if shadow:
        pdf.rect(left + 2.0 * scale, bottom - 2.0 * scale, w, h, fill=shadow)
    pdf.rect(left, bottom, w, h, fill=fill, stroke=outline, lw=max(0.6, 1.1 * scale))
    bar_w = max(2.0, 4.5 * scale)
    pdf.rect(left, bottom, bar_w, h, fill=bar_color)
    return left + bar_w, bottom, h


def _draw_layout(
    pdf: PDF,
    tree: FamilyTree,
    layout: Layout,
    theme: dict,
    scale: float,
    to_x,
    to_y,
    off_x: float,
    off_y: float,
) -> None:
    photo_cache: dict[str, tuple[bytes, int, int] | None] = {}

    # 1. Verbindungslinien
    for e in layout.edges:
        x1, y1 = to_x(e.x1, off_x), to_y(e.y1, off_y)
        x2, y2 = to_x(e.x2, off_x), to_y(e.y2, off_y)
        if e.kind == "couple":
            lw = 1.8 * scale
        elif e.kind == "twin":
            lw = 1.4 * scale
        else:
            lw = 1.2 * scale
        edge_col = _edge_color(e, theme)
        edge_style = getattr(e, "style", "solid") or "solid"
        pdf.line(x1, y1, x2, y2, edge_col, max(0.6, lw), style=edge_style)
        if e.label:
            safe_lbl = _pdf_safe_label(e.label)
            mx = (x1 + x2) / 2.0
            fs = max(4.8, 7.0 * scale)
            pill_w = max(18.0 * scale, (len(safe_lbl) * fs * 0.56) + 7.0 * scale)
            pill_h = fs + 4.0 * scale
            if e.kind == "couple":
                py = (y1 + y2) / 2.0 + 4.0 * scale
                pdf.rect(
                    mx - pill_w / 2.0,
                    py,
                    pill_w,
                    pill_h,
                    fill=theme["box_fill"],
                    stroke=edge_col,
                    lw=max(0.4, 0.7 * scale),
                )
                pdf.text_centered(
                    mx,
                    py + 2.2 * scale,
                    safe_lbl,
                    fs,
                    edge_col,
                    bold=True,
                    max_width=pill_w - 3.0 * scale,
                )
            elif e.kind == "twin":
                # Zwillings-Pill direkt am gemeinsamen Verzweigungspunkt (x1, y1)
                pdf.rect(
                    x1 - pill_w / 2.0,
                    y1 - pill_h / 2.0,
                    pill_w,
                    pill_h,
                    fill=theme["box_fill"],
                    stroke=edge_col,
                    lw=max(0.4, 0.7 * scale),
                )
                pdf.text_centered(
                    x1,
                    y1 - fs * 0.32,
                    safe_lbl,
                    fs,
                    edge_col,
                    bold=True,
                    max_width=pill_w - 2.0 * scale,
                )
            else:
                my = (y1 + y2) / 2.0
                pdf.rect(
                    mx - pill_w / 2.0,
                    my - pill_h / 2.0,
                    pill_w,
                    pill_h,
                    fill=theme["box_fill"],
                    stroke=edge_col,
                    lw=max(0.4, 0.6 * scale),
                )
                pdf.text_centered(
                    mx,
                    my - fs * 0.32,
                    safe_lbl,
                    fs,
                    edge_col,
                    max_width=pill_w - 2.0 * scale,
                )

    # 2. Personen-Karten
    for n in layout.nodes:
        p = tree.get_person(n.person_id)
        if p is None:
            continue
        x, y = to_x(n.x, off_x), to_y(n.y, off_y)
        w, h = BOX_W * scale, BOX_H * scale
        left = x - w / 2
        bottom = y - h / 2

        fill = theme.get(p.gender, theme["diverse"]) if p.gender in ("m", "f") else theme["diverse"]
        bar_key = {"m": "male_bar", "f": "female_bar"}.get(p.gender, "diverse_bar")
        bar_color = theme.get(bar_key, theme["accent"])

        c_left, c_bottom, c_h = _draw_card_pdf(
            pdf, left, bottom, w, h, fill, bar_color, theme, scale
        )
        c_cy = c_bottom + c_h / 2.0

        # Foto (falls vorhanden)
        text_left = c_left + 5 * scale
        if p.photo:
            if p.photo not in photo_cache:
                photo_cache[p.photo] = _load_photo_as_jpeg(p.photo)
            loaded = photo_cache[p.photo]
            if loaded is not None:
                data, jw, jh = loaded
                thumb = min(c_h - 8 * scale, 42 * scale)
                if thumb >= 8:
                    px = c_left + 5 * scale
                    py = c_cy - thumb / 2
                    pdf.jpeg_bytes(data, jw, jh, px, py, thumb, thumb)
                    pdf.rect(px, py, thumb, thumb, stroke=theme["box_outline"], lw=max(0.4, 0.6 * scale))
                    text_left = px + thumb + 5 * scale

        text_w = max((left + w - 6 * scale) - text_left, 20 * scale)
        text_cx = text_left + text_w / 2

        name_fs = max(5.5, 9.5 * scale)
        sub_fs = max(4.8, 7.6 * scale)
        birth_sub = _person_name_changes(p)

        if birth_sub:
            pdf.text_centered(text_cx, c_cy + c_h * 0.20, p.full_name(), name_fs, theme["text"], bold=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.05, birth_sub, sub_fs, theme["subtext"], max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.31, p.life_span(), sub_fs, theme["subtext"], max_width=text_w)
        else:
            pdf.text_centered(text_cx, c_cy + c_h * 0.14, p.full_name(), name_fs, theme["text"], bold=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.21, p.life_span(), sub_fs, theme["subtext"], max_width=text_w)


def _resolve_view_and_tree(
    tree: FamilyTree, view: str, focus_id: str | None
) -> tuple[FamilyTree, Layout]:
    if view == "hourglass" and focus_id and focus_id in tree.persons:
        return tree, layout_for_view(tree, tree.root_ids, "hourglass", focus_id)
    sub = tree.subtree(focus_id, view)
    layout_mode = "ancestors" if view == "ancestors" else "descendants"
    return sub, layout_for_view(sub, sub.root_ids, layout_mode, focus_id)


def export_view(
    tree: FamilyTree,
    path: str | Path,
    view: str = "all",
    focus_id: str | None = None,
    page_label: str = "Buch A4 (210×297 mm)",
    custom_size: tuple[float, float] | None = None,
    mode: str = "tile",
    theme_name: str = "Klassisch",
    bg_color: str | None = None,
    landscape: bool = False,
) -> int:
    """Exportiert eine Ansicht (gesamter Baum, Teilbaum oder Sanduhr) als PDF."""
    sub, layout = _resolve_view_and_tree(tree, view, focus_id)
    size = custom_size if custom_size else PAGE_SIZES.get(page_label, (595.0, 842.0))
    title = "Gideon's Stammbaum"
    if focus_id and view != "all":
        p = tree.get_person(focus_id)
        if p:
            title += f" – {p.full_name()}"
    return render_tree_to_pdf(
        sub,
        layout,
        path,
        size,
        mode,
        theme_name,
        title=title,
        bg_color=bg_color,
        landscape=landscape,
    )


def _svg_line_elements(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    color: str,
    sw: float,
    style: str = "solid",
    indent: str = "    ",
) -> list[str]:
    if style == "double":
        dx = x2 - x1
        dy = y2 - y1
        length = math.hypot(dx, dy)
        if length > 0.01:
            off = max(1.5, sw * 0.75)
            nx = -dy / length * off
            ny = dx / length * off
            sub_sw = max(0.8, sw * 0.65)
            return [
                f'{indent}<line x1="{x1 + nx:.1f}" y1="{y1 + ny:.1f}" x2="{x2 + nx:.1f}" y2="{y2 + ny:.1f}" '
                f'stroke="{color}" stroke-width="{sub_sw:.1f}" />',
                f'{indent}<line x1="{x1 - nx:.1f}" y1="{y1 - ny:.1f}" x2="{x2 - nx:.1f}" y2="{y2 - ny:.1f}" '
                f'stroke="{color}" stroke-width="{sub_sw:.1f}" />',
            ]
    dash = ""
    if style == "dashed":
        dash = ' stroke-dasharray="6,4"'
    elif style == "dotted":
        dash = ' stroke-dasharray="2,3"'
    return [
        f'{indent}<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
        f'stroke="{color}" stroke-width="{sw:.1f}"{dash} />'
    ]


def _svg_legend(y_top: float, width: float, theme: dict) -> list[str]:
    items = [
        ("Verheiratet", "solid", theme.get("couple_married", theme["accent"])),
        ("Unverheiratet/Eltern", "dashed", theme.get("couple_unmarried", theme["accent"])),
        ("Geschieden", "dotted", theme.get("couple_divorced", theme["line"])),
        ("Adoptiert", "dashed", theme.get("line", "#666666")),
        ("Zwillinge", "twin", theme.get("accent", theme["line"])),
    ]
    box_w = min(width - 48.0, 560.0)
    box_h = 24.0
    legend_bg = theme.get("header_bg", theme["box_fill"])
    out = [
        f'  <rect x="24" y="{y_top:.1f}" width="{box_w:.1f}" height="{box_h:.1f}" rx="4" '
        f'fill="{legend_bg}" stroke="{theme["line"]}" stroke-width="0.9" />'
    ]
    cur_x = 34.0
    mid_y = y_top + box_h / 2.0
    for label, style, col in items:
        item_w = 22.0 + len(label) * 5.6 + 14.0
        if cur_x + item_w > 24.0 + box_w - 4.0:
            break
        if style == "twin":
            apex_x = cur_x + 9.0
            out.append(
                f'  <polyline points="{cur_x + 2.0:.1f},{mid_y + 4.0:.1f} {apex_x:.1f},{mid_y - 4.0:.1f} {cur_x + 16.0:.1f},{mid_y + 4.0:.1f}" '
                f'fill="none" stroke="{col}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />'
            )
        else:
            out.extend(_svg_line_elements(cur_x, mid_y, cur_x + 18.0, mid_y, col, 1.8, style=style, indent="  "))
        out.append(
            f'  <text x="{cur_x + 23.0:.1f}" y="{mid_y + 3.5:.1f}" '
            f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="10" fill="{theme["text"]}">{html_escape(label)}</text>'
        )
        cur_x += item_w
    return out


def export_svg(
    tree: FamilyTree,
    path: str | Path,
    view: str = "all",
    focus_id: str | None = None,
    theme_name: str = "Klassisch",
    bg_color: str | None = None,
) -> Path:
    """Exportiert den Stammbaum (oder Teilbaum / Sanduhr) als verlustfreie SVG-Vektorgrafik."""
    theme = get_theme(theme_name)
    fill_bg = bg_color or theme["bg"]
    card_style = theme.get("card_style", "classic")
    sub, layout = _resolve_view_and_tree(tree, view, focus_id)

    header_h = 48.0
    legend_h = 36.0
    w = max(layout.width, 480.0)
    h = max(layout.height + header_h + legend_h, 280.0)
    title = "Gideon's Stammbaum"
    if focus_id and view != "all":
        p = tree.get_person(focus_id)
        if p:
            title += f" – {p.full_name()}"

    header_bg = theme.get("header_bg")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" viewBox="0 0 {w:.0f} {h:.0f}">',
        f'  <rect width="100%" height="100%" fill="{fill_bg}" />',
    ]
    if header_bg:
        lines.append(
            f'  <rect x="24" y="8" width="{w - 48:.0f}" height="32" rx="4" fill="{header_bg}" />'
        )
    lines.extend([
        f'  <text x="34" y="30" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="18" font-weight="bold" fill="{theme["text"]}">{html_escape(title)}</text>',
        f'  <line x1="24" y1="42" x2="{w - 24:.0f}" y2="42" stroke="{theme["line"]}" stroke-width="1.2" />',
        f'  <g transform="translate(0, {header_h:.0f})">',
    ])

    for e in layout.edges:
        if e.kind == "couple":
            sw = 2.2
        elif e.kind == "twin":
            sw = 1.7
        else:
            sw = 1.5
        edge_col = _edge_color(e, theme)
        edge_style = getattr(e, "style", "solid") or "solid"
        lines.extend(_svg_line_elements(e.x1, e.y1, e.x2, e.y2, edge_col, sw, style=edge_style))
        if e.label:
            mx = (e.x1 + e.x2) / 2.0
            pill_w = max(26.0, len(e.label) * 6.2 + 12.0)
            pill_h = 16.0
            if e.kind == "couple":
                my = (e.y1 + e.y2) / 2.0 - 12.0
                lines.append(
                    f'    <rect x="{mx - pill_w / 2:.1f}" y="{my - pill_h / 2:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="7" '
                    f'fill="{theme["box_fill"]}" stroke="{edge_col}" stroke-width="1.0" />'
                )
                lines.append(
                    f'    <text x="{mx:.1f}" y="{my + 3.5:.1f}" text-anchor="middle" '
                    f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="10" font-weight="bold" fill="{edge_col}">{html_escape(e.label)}</text>'
                )
            elif e.kind == "twin":
                # Zwillings-Pill direkt am gemeinsamen Verzweigungspunkt (e.x1, e.y1)
                tx, ty = e.x1, e.y1
                tpill_w = max(32.0, len(e.label) * 5.8 + 12.0)
                tpill_h = 15.0
                lines.append(
                    f'    <rect x="{tx - tpill_w / 2:.1f}" y="{ty - tpill_h / 2:.1f}" width="{tpill_w:.1f}" height="{tpill_h:.1f}" rx="7" '
                    f'fill="{theme["box_fill"]}" stroke="{edge_col}" stroke-width="0.9" />'
                )
                lines.append(
                    f'    <text x="{tx:.1f}" y="{ty + 3.2:.1f}" text-anchor="middle" '
                    f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="9" font-weight="bold" fill="{edge_col}">{html_escape(e.label)}</text>'
                )
            else:
                my = (e.y1 + e.y2) / 2.0
                lines.append(
                    f'    <rect x="{mx - pill_w / 2:.1f}" y="{my - pill_h / 2:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="4" '
                    f'fill="{theme["box_fill"]}" stroke="{edge_col}" stroke-width="0.9" />'
                )
                lines.append(
                    f'    <text x="{mx:.1f}" y="{my + 3.5:.1f}" text-anchor="middle" '
                    f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="9" fill="{edge_col}">{html_escape(e.label)}</text>'
                )

    for n in layout.nodes:
        p = sub.get_person(n.person_id)
        if not p:
            continue
        left = n.x - BOX_W / 2
        top = n.y - BOX_H / 2
        card_fill = theme.get(p.gender, theme["diverse"]) if p.gender in ("m", "f") else theme["diverse"]
        bar_key = {"m": "male_bar", "f": "female_bar"}.get(p.gender, "diverse_bar")
        bar_color = theme.get(bar_key, theme["accent"])
        shadow = theme.get("box_shadow")
        accent = theme["accent"]

        text_y_offset = 0.0
        text_x = n.x + 3.0

        if card_style == "modern":
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="3" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.2" />'
            )
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="8" height="{BOX_H:.1f}" rx="2" fill="{bar_color}" />'
            )
            text_x = n.x + 4.0
        elif card_style == "banner":
            if shadow:
                lines.append(
                    f'    <rect x="{left + 3:.1f}" y="{top + 3:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="6" fill="{shadow}" />'
                )
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="6" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.4" />'
            )
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="10" rx="3" fill="{bar_color}" />'
            )
            text_x = n.x
            text_y_offset = 5.0
        elif card_style in ("double_border", "ornate"):
            if shadow:
                lines.append(
                    f'    <rect x="{left + 3:.1f}" y="{top + 3:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="4" fill="{shadow}" />'
                )
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="4" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.5" />'
            )
            lines.append(
                f'    <rect x="{left + 4:.1f}" y="{top + 4:.1f}" width="{BOX_W - 8:.1f}" height="{BOX_H - 8:.1f}" rx="2" '
                f'fill="none" stroke="{accent}" stroke-width="0.9" />'
            )
            cs = 5.0 if card_style == "ornate" else 3.5
            lines.append(f'    <rect x="{left:.1f}" y="{top:.1f}" width="{cs:.1f}" height="{cs:.1f}" fill="{accent}" />')
            lines.append(f'    <rect x="{left + BOX_W - cs:.1f}" y="{top:.1f}" width="{cs:.1f}" height="{cs:.1f}" fill="{accent}" />')
            lines.append(f'    <rect x="{left:.1f}" y="{top + BOX_H - cs:.1f}" width="{cs:.1f}" height="{cs:.1f}" fill="{accent}" />')
            lines.append(f'    <rect x="{left + BOX_W - cs:.1f}" y="{top + BOX_H - cs:.1f}" width="{cs:.1f}" height="{cs:.1f}" fill="{accent}" />')
            lines.append(
                f'    <rect x="{left + 4:.1f}" y="{top + 4:.1f}" width="4" height="{BOX_H - 8:.1f}" fill="{bar_color}" />'
            )
            text_x = n.x + 3.0
        else:
            # classic
            if shadow:
                lines.append(
                    f'    <rect x="{left + 3:.1f}" y="{top + 3:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="6" fill="{shadow}" />'
                )
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="6" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.4" />'
            )
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="6" height="{BOX_H:.1f}" rx="2" fill="{bar_color}" />'
            )

        birth_sub = _person_name_changes(p)
        ny = n.y + text_y_offset
        if birth_sub:
            lines.append(
                f'    <text x="{text_x:.1f}" y="{ny - 12:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="12" font-weight="bold" fill="{theme["text"]}">{html_escape(p.full_name())}</text>'
            )
            lines.append(
                f'    <text x="{text_x:.1f}" y="{ny + 4:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="10" fill="{theme["subtext"]}">{html_escape(birth_sub)}</text>'
            )
            lines.append(
                f'    <text x="{text_x:.1f}" y="{ny + 20:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="10" fill="{theme["subtext"]}">{html_escape(p.life_span())}</text>'
            )
        else:
            lines.append(
                f'    <text x="{text_x:.1f}" y="{ny - 5:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="12" font-weight="bold" fill="{theme["text"]}">{html_escape(p.full_name())}</text>'
            )
            lines.append(
                f'    <text x="{text_x:.1f}" y="{ny + 15:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="10" fill="{theme["subtext"]}">{html_escape(p.life_span())}</text>'
            )

    lines.append("  </g>")
    lines.extend(_svg_legend(h - legend_h + 4.0, w, theme))
    lines.append("</svg>")
    out = Path(path)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
