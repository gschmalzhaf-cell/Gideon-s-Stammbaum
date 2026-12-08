"""PDF- und SVG-Exporter für Gideon's Stammbaum.

Erzeugt mehrseitige PDFs im Poster-, Buch- oder benutzerdefinierten Format
(mit WinAnsiEncoding für deutsche Umlaute und Sonderzeichen wie †, „, “).
Zeichnet Personen-Karten, orthogonale Verbindungslinien, Hochzeitsjahre,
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

from .layout import BOX_W, BOX_H, Layout, layout_for_view
from .model import FamilyTree
from .themes import PAGE_SIZES, get_theme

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


def _truncate_text(text: str, max_width: float, font_size: float) -> str:
    if not text or max_width <= 0:
        return ""
    avg_char = max(font_size * 0.52, 1.0)
    max_chars = max(3, int(max_width / avg_char))
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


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
    ) -> None:
        r, g, b = _hex_to_rgb(color)
        self.pages[-1]["stream"].append(
            f"{r:.3f} {g:.3f} {b:.3f} RG {_fmt(lw)} w {_fmt(x1)} {_fmt(y1)} m {_fmt(x2)} {_fmt(y2)} l S"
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
    avail_w = max(pw - 2 * margin, 50.0)
    avail_h = max(ph - 2 * margin - header_h, 50.0)

    if not layout.nodes:
        pdf.add_page(pw, ph)
        pdf.rect(0, 0, pw, ph, fill=page_bg)
        pdf.text(margin, ph - margin - 16, title, 15, theme["text"], bold=True)
        pdf.text(margin, ph - margin - 42, "Keine Personen vorhanden.", 11, theme["subtext"])
        pdf.save(path)
        return 1

    layout_min_x = min(n.x for n in layout.nodes) - BOX_W / 2
    layout_min_y = min(n.y for n in layout.nodes) - BOX_H / 2
    content_w = max(max(n.x for n in layout.nodes) + BOX_W / 2 - layout_min_x, BOX_W)
    content_h = max(max(n.y for n in layout.nodes) + BOX_H / 2 - layout_min_y, BOX_H)

    if mode == "fit":
        scale = min(avail_w / content_w, avail_h / content_h, 1.8)
        extra_x = (avail_w - content_w * scale) / 2.0
        extra_y = (avail_h - content_h * scale) / 2.0
        pdf.add_page(pw, ph)
        pdf.rect(0, 0, pw, ph, fill=page_bg)
        _draw_header(pdf, pw, ph, margin, title, theme, 1, 1)
        pdf.push_clip(margin - 2, margin - 2, avail_w + 4, avail_h + 4)

        def to_x(x: float, _ox: float) -> float:
            return margin + extra_x + (x - layout_min_x) * scale

        def to_y(y: float, _oy: float) -> float:
            return ph - margin - header_h - extra_y - (y - layout_min_y) * scale

        _draw_layout(pdf, tree, layout, theme, scale, to_x, to_y, 0.0, 0.0)
        pdf.pop_state()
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
                pdf.push_clip(margin - 2, margin - 2, avail_w + 4, avail_h + 4)
                _draw_layout(pdf, tree, layout, theme, scale, to_x, to_y, off_x, off_y)
                pdf.pop_state()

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
    pdf.text(margin, ph - margin - 16, title, 14, theme["text"], bold=True)
    if total > 1:
        pdf.text(pw - margin - 72, ph - margin - 15, f"Seite {page_no}/{total}", 9, theme["subtext"])
    pdf.line(margin, ph - margin - 26, pw - margin, ph - margin - 26, theme["line"], 0.9)


def _draw_layout(pdf: PDF, tree: FamilyTree, layout: Layout, theme: dict, scale: float, to_x, to_y, off_x: float, off_y: float) -> None:
    photo_cache: dict[str, tuple[bytes, int, int] | None] = {}

    # 1. Verbindungslinien
    for e in layout.edges:
        x1, y1 = to_x(e.x1, off_x), to_y(e.y1, off_y)
        x2, y2 = to_x(e.x2, off_x), to_y(e.y2, off_y)
        lw = (1.8 if e.kind == "couple" else 1.2) * scale
        pdf.line(x1, y1, x2, y2, theme["line"], max(0.6, lw))
        if e.label:
            mx = (x1 + x2) / 2
            my = (y1 + y2) / 2 + 4 * scale
            pdf.text_centered(mx, my, e.label, max(5.0, 7.5 * scale), theme["subtext"], max_width=40 * scale)

    # 2. Personen-Karten
    for n in layout.nodes:
        p = tree.get_person(n.person_id)
        if p is None:
            continue
        x, y = to_x(n.x, off_x), to_y(n.y, off_y)
        w, h = BOX_W * scale, BOX_H * scale
        left = x - w / 2
        bottom = y - h / 2

        # Schatten
        shadow = theme.get("box_shadow")
        if shadow:
            pdf.rect(left + 2.0 * scale, bottom - 2.0 * scale, w, h, fill=shadow)

        # Kartenkörper
        fill = theme.get(p.gender, theme["diverse"]) if p.gender in ("m", "f") else theme["diverse"]
        pdf.rect(left, bottom, w, h, fill=fill, stroke=theme["box_outline"], lw=max(0.6, 1.1 * scale))

        # Farbstreifen links (Geschlecht)
        bar_key = {"m": "male_bar", "f": "female_bar"}.get(p.gender, "diverse_bar")
        bar_color = theme.get(bar_key, theme["accent"])
        bar_w = max(2.0, 4.5 * scale)
        pdf.rect(left, bottom, bar_w, h, fill=bar_color)

        # Foto (falls vorhanden)
        text_left = left + bar_w + 5 * scale
        if p.photo:
            if p.photo not in photo_cache:
                photo_cache[p.photo] = _load_photo_as_jpeg(p.photo)
            loaded = photo_cache[p.photo]
            if loaded is not None:
                data, jw, jh = loaded
                thumb = min(h - 10 * scale, 44 * scale)
                if thumb >= 8:
                    px = left + bar_w + 5 * scale
                    py = y - thumb / 2
                    pdf.jpeg_bytes(data, jw, jh, px, py, thumb, thumb)
                    pdf.rect(px, py, thumb, thumb, stroke=theme["box_outline"], lw=max(0.4, 0.6 * scale))
                    text_left = px + thumb + 5 * scale

        text_w = max((left + w - 5 * scale) - text_left, 20 * scale)
        text_cx = text_left + text_w / 2

        name_fs = max(5.5, 9.8 * scale)
        sub_fs = max(4.8, 7.8 * scale)
        birth_sub = p.display_birth_name()

        if birth_sub:
            pdf.text_centered(text_cx, y + h * 0.20, p.full_name(), name_fs, theme["text"], bold=True, max_width=text_w)
            pdf.text_centered(text_cx, y - h * 0.04, birth_sub, sub_fs, theme["subtext"], max_width=text_w)
            pdf.text_centered(text_cx, y - h * 0.30, p.life_span(), sub_fs, theme["subtext"], max_width=text_w)
        else:
            pdf.text_centered(text_cx, y + h * 0.14, p.full_name(), name_fs, theme["text"], bold=True, max_width=text_w)
            pdf.text_centered(text_cx, y - h * 0.20, p.life_span(), sub_fs, theme["subtext"], max_width=text_w)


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
    """Exportiert eine Ansicht (gesamter Baum oder Teilbaum) als PDF."""
    sub = tree.subtree(focus_id, view)
    layout = layout_for_view(
        sub,
        sub.root_ids,
        "ancestors" if view == "ancestors" else "descendants",
        focus_id,
    )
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


def export_svg(
    tree: FamilyTree,
    path: str | Path,
    view: str = "all",
    focus_id: str | None = None,
    theme_name: str = "Klassisch",
    bg_color: str | None = None,
) -> Path:
    """Exportiert den Stammbaum (oder Teilbaum) als verlustfreie SVG-Vektorgrafik."""
    theme = get_theme(theme_name)
    fill_bg = bg_color or theme["bg"]
    sub = tree.subtree(focus_id, view)
    layout = layout_for_view(
        sub,
        sub.root_ids,
        "ancestors" if view == "ancestors" else "descendants",
        focus_id,
    )
    header_h = 46.0
    w = max(layout.width, 400.0)
    h = max(layout.height + header_h, 240.0)
    title = "Gideon's Stammbaum"
    if focus_id and view != "all":
        p = tree.get_person(focus_id)
        if p:
            title += f" – {p.full_name()}"

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" viewBox="0 0 {w:.0f} {h:.0f}">',
        f'  <rect width="100%" height="100%" fill="{fill_bg}" />',
        f'  <text x="24" y="30" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="18" font-weight="bold" fill="{theme["text"]}">{html_escape(title)}</text>',
        f'  <line x1="24" y1="40" x2="{w - 24:.0f}" y2="40" stroke="{theme["line"]}" stroke-width="1.2" />',
        f'  <g transform="translate(0, {header_h:.0f})">',
    ]
    for e in layout.edges:
        sw = 2.2 if e.kind == "couple" else 1.5
        lines.append(
            f'    <line x1="{e.x1:.1f}" y1="{e.y1:.1f}" x2="{e.x2:.1f}" y2="{e.y2:.1f}" '
            f'stroke="{theme["line"]}" stroke-width="{sw}" />'
        )
        if e.label:
            mx, my = (e.x1 + e.x2) / 2, (e.y1 + e.y2) / 2 - 5
            lines.append(
                f'    <text x="{mx:.1f}" y="{my:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="10" fill="{theme["subtext"]}">{html_escape(e.label)}</text>'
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
        birth_sub = p.display_birth_name()
        if birth_sub:
            lines.append(
                f'    <text x="{n.x + 3:.1f}" y="{n.y - 12:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="12" font-weight="bold" fill="{theme["text"]}">{html_escape(p.full_name())}</text>'
            )
            lines.append(
                f'    <text x="{n.x + 3:.1f}" y="{n.y + 4:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="10" fill="{theme["subtext"]}">{html_escape(birth_sub)}</text>'
            )
            lines.append(
                f'    <text x="{n.x + 3:.1f}" y="{n.y + 20:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="10" fill="{theme["subtext"]}">{html_escape(p.life_span())}</text>'
            )
        else:
            lines.append(
                f'    <text x="{n.x + 3:.1f}" y="{n.y - 5:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="12" font-weight="bold" fill="{theme["text"]}">{html_escape(p.full_name())}</text>'
            )
            lines.append(
                f'    <text x="{n.x + 3:.1f}" y="{n.y + 15:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="10" fill="{theme["subtext"]}">{html_escape(p.life_span())}</text>'
            )
    lines.append("  </g>")
    lines.append("</svg>")
    out = Path(path)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
