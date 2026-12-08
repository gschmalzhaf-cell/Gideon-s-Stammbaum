"""Minimaler PDF-Exporter (nur Standardbibliothek).

Erzeugt mehrseitige PDFs im Poster-, Buch- oder benutzerdefinierten Format.
Zeichnet Personen-Boxen, Verbindungslinien und Text; JPEG-Fotos können
über DCTDecode direkt eingebettet werden. Export ist auf Teilbäume
(Nebenzweige) begrenzbar.
"""

from __future__ import annotations

import zlib
from pathlib import Path

from .layout import BOX_W, BOX_H, COUPLE_GAP, Layout
from .model import FamilyTree, date_sort_key
from .themes import get_theme


def _hex_to_rgb(color: str) -> tuple[float, float, float]:
    c = color.lstrip("#")
    return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _fmt(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _esc(text: str) -> str:
    out = []
    for ch in text:
        if ch in "()\\":
            out.append("\\" + ch)
        elif ord(ch) < 32 or ord(ch) > 126:
            out.append(f"\\{ord(ch):03o}")
        else:
            out.append(ch)
    return "".join(out)


class PDF:
    """Sehr kleiner PDF-Writer: Seiten, Rechtecke, Linien, Text, JPEG-Bilder."""

    def __init__(self) -> None:
        self.pages: list[dict] = []

    def add_page(self, width: float, height: float) -> list[str]:
        stream: list[str] = []
        self.pages.append({"w": width, "h": height, "stream": stream, "images": []})
        return stream

    def _page_images(self) -> list[dict]:
        return self.pages[-1]["images"]

    def rect(self, x: float, y: float, w: float, h: float,
             fill: str | None = None, stroke: str | None = None, lw: float = 1.0) -> None:
        s = self.pages[-1]["stream"]
        if fill:
            r, g, b = _hex_to_rgb(fill)
            s.append(f"{r:.3f} {g:.3f} {b:.3f} rg {_fmt(x)} {_fmt(y)} {_fmt(w)} {_fmt(h)} re f")
        if stroke:
            r, g, b = _hex_to_rgb(stroke)
            s.append(f"{r:.3f} {g:.3f} {b:.3f} RG {_fmt(lw)} w {_fmt(x)} {_fmt(y)} {_fmt(w)} {_fmt(h)} re S")

    def line(self, x1: float, y1: float, x2: float, y2: float,
             color: str = "#000000", lw: float = 1.0) -> None:
        r, g, b = _hex_to_rgb(color)
        self.pages[-1]["stream"].append(
            f"{r:.3f} {g:.3f} {b:.3f} RG {_fmt(lw)} w {_fmt(x1)} {_fmt(y1)} m {_fmt(x2)} {_fmt(y2)} l S")

    def text(self, x: float, y: float, content: str, size: float = 10,
             color: str = "#000000", bold: bool = False) -> None:
        r, g, b = _hex_to_rgb(color)
        font = "/F2" if bold else "/F1"
        self.pages[-1]["stream"].append(
            f"BT {r:.3f} {g:.3f} {b:.3f} rg {font} {_fmt(size)} Tf "
            f"{_fmt(x)} {_fmt(y)} Td ({_esc(content)}) Tj ET")

    def text_centered(self, cx: float, y: float, content: str, size: float = 10,
                      color: str = "#000000", bold: bool = False, max_width: float = BOX_W - 12) -> None:
        approx_w = len(content) * size * 0.5
        self.text(cx - min(approx_w, max_width) / 2, y, content, size, color, bold)

    def jpeg(self, path: str, x: float, y: float, w: float, h: float) -> None:
        data = Path(path).read_bytes()
        name = f"/Im{len(self._page_images()) + 1}"
        self._page_images().append({"name": name, "data": data, "w": w, "h": h,
                                     "x": x, "y": y})

    def save(self, path: str | Path) -> None:
        objects: list[bytes] = []

        def add(body: bytes) -> int:
            objects.append(body)
            return len(objects)  # 1-basierte Objektnummer

        font1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
        font2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
        page_ids: list[int] = []
        pages_obj_index = add(b"<< /Type /Pages /Kids [] /Count 0 >>")  # Platzhalter
        for page in self.pages:
            xobjects = ""
            res_entries = []
            for img in page["images"]:
                jw, jh = _jpeg_size(img["data"])
                img_id = add(
                    b"<< /Type /XObject /Subtype /Image /Width " + str(jw).encode()
                    + b" /Height " + str(jh).encode()
                    + b" /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length "
                    + str(len(img["data"])).encode() + b" >>\nstream\n"
                    + img["data"] + b"\nendstream")
                res_entries.append(f"{img['name']} {img_id} 0 R")
                page["stream"].append(
                    f"q {_fmt(img['w'])} 0 0 {_fmt(img['h'])} {_fmt(img['x'])} {_fmt(img['y'])} cm "
                    f"{img['name']} Do Q")
            if res_entries:
                xobjects = "/XObject << " + " ".join(res_entries) + " >>"
            content = "\n".join(page["stream"]).encode("latin-1", "replace")
            compressed = zlib.compress(content)
            content_id = add(
                b"<< /Length " + str(len(compressed)).encode()
                + b" /Filter /FlateDecode >>\nstream\n" + compressed + b"\nendstream")
            page_id = add(
                ("<< /Type /Page /Parent " + str(pages_obj_index) + " 0 R /MediaBox [0 0 "
                 + _fmt(page["w"]) + " " + _fmt(page["h"]) + "] /Resources << /Font << /F1 "
                 + str(font1) + " 0 R /F2 " + str(font2) + " 0 R >> "
                 + xobjects + " >> /Contents " + str(content_id) + " 0 R >>").encode())
            page_ids.append(page_id)
        kids = " ".join(f"{pid} 0 R" for pid in page_ids)
        objects[pages_obj_index - 1] = (
            f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode())
        catalog_id = add(
            f"<< /Type /Catalog /Pages {pages_obj_index} 0 R >>".encode())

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
        out += (f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
                f"startxref\n{xref_pos}\n%%EOF\n").encode()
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


def render_tree_to_pdf(tree: FamilyTree, layout: Layout, path: str | Path,
                       page_size: tuple[float, float] = (595.0, 842.0),
                       mode: str = "fit", theme_name: str = "Klassisch",
                       margin: float = 30.0, title: str = "Gideon's Stammbaum") -> int:
    """Rendert das Layout in ein PDF.

    mode "fit": kompletter Baum auf eine Seite skaliert (Poster).
    mode "tile": Baum in Seiten-Kacheln fester Skalierung (Buch/Poster mehrseitig).
    Gibt die Seitenzahl zurück.
    """
    theme = get_theme(theme_name)
    pdf = PDF()
    pw, ph = page_size
    avail_w, avail_h = pw - 2 * margin, ph - 2 * margin
    header_h = 40.0

    if not layout.nodes:
        stream = pdf.add_page(pw, ph)
        stream.append(" ")
        pdf.text(margin, ph - margin - 14, "Keine Daten", 14, theme["text"], bold=True)
        pdf.save(path)
        return 1

    scale = min(avail_w / layout.width, (avail_h - header_h) / layout.height)
    if mode == "tile":
        scale = min(scale, 2.0)  # im Kachelmodus max. 200 %

    def to_page_x(x: float, off_x: float) -> float:
        return margin + (x - layout_min_x) * scale - off_x

    def to_page_y(y: float, off_y: float) -> float:
        return ph - margin - header_h - (y - layout_min_y) * scale - off_y

    layout_min_x = min(n.x for n in layout.nodes) - BOX_W / 2
    layout_min_y = min(n.y for n in layout.nodes) - BOX_H / 2

    if mode == "fit":
        stream = pdf.add_page(pw, ph)
        _draw_header(stream, pdf, pw, ph, margin, title, theme, scale, 1, 1)
        _draw_layout(pdf, tree, layout, theme, scale, to_page_x, to_page_y, 0.0, 0.0)
    else:
        cols = max(1, int(layout.width * scale / avail_w) + 1)
        rows = max(1, int(layout.height * scale / avail_h) + 1)
        for row in range(rows):
            for col in range(cols):
                off_x = col * avail_w
                off_y = row * (avail_h)
                stream = pdf.add_page(pw, ph)
                page_no = row * cols + col + 1
                _draw_header(stream, pdf, pw, ph, margin, title, theme, scale, page_no, rows * cols)
                _draw_layout(pdf, tree, layout, theme, scale, to_page_x, to_page_y, off_x, off_y)
    pdf.save(path)
    return len(pdf.pages)


def _draw_header(stream, pdf, pw, ph, margin, title, theme, scale, page_no, total) -> None:
    pdf.rect(0, ph - margin - 24, pw, margin + 24, fill=theme["bg"])
    pdf.text(margin, ph - margin - 16, title, 16, theme["text"], bold=True)
    if total > 1:
        pdf.text(pw - margin - 60, ph - margin - 16, f"Seite {page_no}/{total}", 10, theme["subtext"])
    pdf.line(margin, ph - margin - 28, pw - margin, ph - margin - 28, theme["line"], 1.0)


def _draw_layout(pdf, tree, layout, theme, scale, to_x, to_y, off_x, off_y) -> None:
    for e in layout.edges:
        pdf.line(to_x(e.x1, off_x), to_y(e.y1, off_y),
                 to_x(e.x2, off_x), to_y(e.y2, off_y), theme["line"], 1.4 * scale)
    for n in layout.nodes:
        p = tree.get_person(n.person_id)
        if p is None:
            continue
        x, y = to_x(n.x, off_x), to_y(n.y, off_y)
        w, h = BOX_W * scale, BOX_H * scale
        fill = theme.get(p.gender, theme["diverse"]) if p.gender in ("m", "f") else theme["box_fill"]
        pdf.rect(x - w / 2, y - h / 2, w, h, fill=fill, stroke=theme["box_outline"], lw=1.2 * scale)
        name = p.full_name()
        if p.birth_name and p.surname and p.birth_name != p.surname:
            name += f" (geb. {p.birth_name})"
        fs = max(6.0, 11 * scale)
        pdf.text_centered(x, y + h * 0.18, name, fs, theme["text"], bold=True)
        pdf.text_centered(x, y - h * 0.22, p.life_span(), max(5.0, 9 * scale), theme["subtext"])
        if n.partner_id and n.partner_id in tree.persons:
            partner = tree.persons[n.partner_id]
            px = x + (BOX_W + COUPLE_GAP) * scale / 2 + w / 2
            fill = theme.get(partner.gender, theme["diverse"]) if partner.gender in ("m", "f") else theme["box_fill"]
            pdf.rect(px - w / 2, y - h / 2, w, h, fill=fill, stroke=theme["box_outline"], lw=1.2 * scale)
            pname = partner.full_name()
            if partner.birth_name and partner.surname and partner.birth_name != partner.surname:
                pname += f" (geb. {partner.birth_name})"
            pdf.text_centered(px, y + h * 0.18, pname, fs, theme["text"], bold=True)
            pdf.text_centered(px, y - h * 0.22, partner.life_span(), max(5.0, 9 * scale), theme["subtext"])


def export_view(tree: FamilyTree, path: str | Path, view: str = "all",
                focus_id: str | None = None, page_label: str = "Buch A4 (210×297 mm)",
                custom_size: tuple[float, float] | None = None, mode: str = "tile",
                theme_name: str = "Klassisch") -> int:
    """Exportiert eine Ansicht (gesamter Baum oder Teilbaum) als PDF."""
    from .layout import layout_for_view
    from .themes import PAGE_SIZES

    ids = tree.subtree_ids(focus_id, view) if focus_id else set(tree.persons.keys())
    sub = FamilyTree()
    sub.persons = {k: v for k, v in tree.persons.items() if k in ids}
    sub.families = {k: v for k, v in tree.families.items()
                    if any(p in ids for p in v.partner_ids + v.child_ids)}
    roots = [r for r in tree.root_ids if r in ids] or ([focus_id] if focus_id in ids else list(ids)[:1])
    sub.root_ids = roots
    layout = layout_for_view(sub, roots, "ancestors" if view == "ancestors" else "descendants",
                             focus_id)
    size = custom_size if custom_size else PAGE_SIZES.get(page_label, (595.0, 842.0))
    title = "Gideon's Stammbaum"
    if focus_id and view != "all":
        p = tree.get_person(focus_id)
        if p:
            title += f" – {p.full_name()}"
    return render_tree_to_pdf(sub, layout, path, size, mode, theme_name, title=title)
