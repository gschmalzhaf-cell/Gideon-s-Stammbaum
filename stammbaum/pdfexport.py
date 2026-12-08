"""PDF- und SVG-Exporter für Gideon's Stammbaum.

Erzeugt druckreife, künstlerische PDFs im Poster-, Buch-, Zweig-, Generationen-
oder Kachelformat (mit WinAnsiEncoding für deutsche Umlaute und Sonderzeichen
wie †, „, “). Unterstützt abgerundete Karten mit echten Bézier-Ecken,
organisch geschwungene Verbindungslinien, dekorative Poster-Artworks
(botanical, watercolor, floral, vintage, celestial, minimal), Monogramm-Avatare,
2-zeiligen Namensumbruch, lesbare Ehe-/Beziehungs-Badges, Seitenverweis-Badges
und verlustfreien SVG-Export.
"""

from __future__ import annotations

import inspect
import io
import math
import os
import random
import zlib
from html import escape as html_escape
from pathlib import Path

from . import layout as _layout_mod
from .layout import BOX_H, BOX_W, Edge, Layout, layout_for_view
from .model import FamilyTree
from .themes import PAGE_SIZES, RELATION_VISUALS, get_theme

try:
    from PIL import Image as _PILImage
except ImportError:  # pragma: no cover - optional dependency
    _PILImage = None

# Kubische Bézier-Konstante für 90°-Kreisbögen: 4 * (sqrt(2) - 1) / 3
_KAPPA = 0.5522847498


def _hex_to_rgb(color: str) -> tuple[float, float, float]:
    c = (color or "").lstrip("#")
    if len(c) != 6:
        return (0.0, 0.0, 0.0)
    try:
        return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        return (0.0, 0.0, 0.0)


def _rgb_to_hex(r: float, g: float, b: float) -> str:
    ri = max(0, min(255, int(round(r * 255))))
    gi = max(0, min(255, int(round(g * 255))))
    bi = max(0, min(255, int(round(b * 255))))
    return f"#{ri:02x}{gi:02x}{bi:02x}"


def _blend_hex(c1: str, c2: str, t: float) -> str:
    """Mischt zwei Hex-Farben linear (t=0 -> c1, t=1 -> c2)."""
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    return _rgb_to_hex(r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t)


def _contrast_text_color(bg_hex: str) -> str:
    r, g, b = _hex_to_rgb(bg_hex)
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    return "#ffffff" if lum < 0.58 else "#1c1c1c"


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
    """Ersetzt Nicht-WinAnsi-Symbole durch PDF-kompatible Zeichen."""
    if not text:
        return text
    out = text
    for spec in RELATION_VISUALS.values():
        sym = spec.get("symbol", "")
        pdf_sym = spec.get("pdf_symbol", sym)
        if sym and sym != pdf_sym and sym in out:
            out = out.replace(sym, pdf_sym)
    out = out.replace("→", "->").replace("←", "<-").replace("♥", "~").replace("∞", "=")
    return out


def _truncate_text(text: str, max_width: float, font_size: float) -> str:
    if not text or max_width <= 0:
        return ""
    avg_char = max(font_size * 0.52, 1.0)
    max_chars = max(3, int(max_width / avg_char))
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def _wrap_name_lines(name: str, max_width: float, font_size: float) -> list[str]:
    """Bricht einen Personennamen sauber auf bis zu 2 Zeilen um statt hart abzuschneiden."""
    if not name or max_width <= 0:
        return [""]
    avg_char = max(font_size * 0.51, 1.0)
    max_chars = max(6, int(max_width / avg_char))
    if len(name) <= max_chars:
        return [name]

    words = name.split()
    if len(words) >= 2:
        # Optimalen Zeilenumbruch zwischen Wörtern suchen (möglichst balanciert)
        best_split = 1
        best_score = float("inf")
        for idx in range(1, len(words)):
            l1 = " ".join(words[:idx])
            l2 = " ".join(words[idx:])
            overflow = max(0, len(l1) - max_chars) * 3 + max(0, len(l2) - max_chars) * 2
            balance = abs(len(l1) - len(l2))
            score = overflow * 10 + balance
            if score < best_score:
                best_score = score
                best_split = idx
        line1 = " ".join(words[:best_split])
        line2 = " ".join(words[best_split:])
        if len(line1) > max_chars:
            line1 = _truncate_text(line1, max_width, font_size)
        if len(line2) > max_chars:
            line2 = _truncate_text(line2, max_width, font_size)
        return [line1, line2]

    # Einzelnes sehr langes Wort sauber trennen
    cut = max(4, max_chars - 1)
    line1 = name[:cut] + "-"
    line2 = _truncate_text(name[cut:], max_width, font_size)
    return [line1, line2]


def _person_initials(person) -> str:
    """Erzeugt 1–2 Initialen für den Monogramm-Avatar."""
    given = (getattr(person, "given_names", "") or "").strip()
    surname = (getattr(person, "surname", "") or getattr(person, "birth_name", "") or "").strip()
    parts: list[str] = []
    if given:
        parts.append(given[0].upper())
    if surname:
        parts.append(surname[0].upper())
    elif len(given.split()) > 1:
        parts.append(given.split()[-1][0].upper())
    return "".join(parts[:2]) or "?"


def _title_monogram(title: str, theme: dict) -> str:
    explicit = theme.get("monogram")
    if explicit:
        return str(explicit).strip()[:2].upper()
    cleaned = (title or "").replace("Gideon's", "").replace("Stammbaum", "").replace("Familie", "").strip(" –-:")
    tokens = [t for t in cleaned.split() if t and t[0].isalpha()]
    if tokens:
        return tokens[0][0].upper()
    if title:
        for ch in title:
            if ch.isalpha():
                return ch.upper()
    return "G"


def _effective_artwork(theme: dict, artwork: str | None) -> str:
    if artwork:
        return artwork
    return str(theme.get("artwork") or "vintage")


def _effective_connector_style(theme: dict, connector_style: str | None) -> str:
    if connector_style:
        return connector_style
    return str(theme.get("connector_style") or "orthogonal")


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
    """Kompakter PDF-Writer: Seiten, Rechtecke, abgerundete Karten, Bézier-Kurven, Ellipsen, Text, JPEG."""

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

    def rounded_rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        r: float,
        fill: str | None = None,
        stroke: str | None = None,
        lw: float = 1.0,
    ) -> None:
        """Zeichnet ein abgerundetes Rechteck mit kubischen PDF-Bézier-Ecken."""
        if not fill and not stroke:
            return
        rad = max(0.0, min(r, w / 2.0, h / 2.0))
        if rad <= 0.05:
            self.rect(x, y, w, h, fill=fill, stroke=stroke, lw=lw)
            return
        k = _KAPPA * rad
        x2 = x + w
        y2 = y + h
        path = (
            f"{_fmt(x + rad)} {_fmt(y)} m "
            f"{_fmt(x2 - rad)} {_fmt(y)} l "
            f"{_fmt(x2 - rad + k)} {_fmt(y)} {_fmt(x2)} {_fmt(y + rad - k)} {_fmt(x2)} {_fmt(y + rad)} c "
            f"{_fmt(x2)} {_fmt(y2 - rad)} l "
            f"{_fmt(x2)} {_fmt(y2 - rad + k)} {_fmt(x2 - rad + k)} {_fmt(y2)} {_fmt(x2 - rad)} {_fmt(y2)} c "
            f"{_fmt(x + rad)} {_fmt(y2)} l "
            f"{_fmt(x + rad - k)} {_fmt(y2)} {_fmt(x)} {_fmt(y2 - rad + k)} {_fmt(x)} {_fmt(y2 - rad)} c "
            f"{_fmt(x)} {_fmt(y + rad)} l "
            f"{_fmt(x)} {_fmt(y + rad - k)} {_fmt(x + rad - k)} {_fmt(y)} {_fmt(x + rad)} {_fmt(y)} c h"
        )
        s = self.pages[-1]["stream"]
        if fill and stroke:
            fr, fg, fb = _hex_to_rgb(fill)
            sr, sg, sb = _hex_to_rgb(stroke)
            s.append(
                f"{fr:.3f} {fg:.3f} {fb:.3f} rg {sr:.3f} {sg:.3f} {sb:.3f} RG {_fmt(lw)} w {path} B"
            )
        elif fill:
            fr, fg, fb = _hex_to_rgb(fill)
            s.append(f"{fr:.3f} {fg:.3f} {fb:.3f} rg {path} f")
        elif stroke:
            sr, sg, sb = _hex_to_rgb(stroke)
            s.append(f"{sr:.3f} {sg:.3f} {sb:.3f} RG {_fmt(lw)} w {path} S")

    def ellipse(
        self,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        fill: str | None = None,
        stroke: str | None = None,
        lw: float = 1.0,
        angle: float = 0.0,
    ) -> None:
        """Zeichnet eine Ellipse aus 4 kubischen Bézier-Bögen (optional gedreht in Grad)."""
        if (not fill and not stroke) or rx <= 0 or ry <= 0:
            return
        kx = _KAPPA * rx
        ky = _KAPPA * ry

        if abs(angle) > 0.01:
            rad = math.radians(angle)
            ca, sa = math.cos(rad), math.sin(rad)
            # Lokales Koordinatensystem um (cx, cy)
            path = (
                f"{_fmt(rx)} 0 m "
                f"{_fmt(rx)} {_fmt(ky)} {_fmt(kx)} {_fmt(ry)} 0 {_fmt(ry)} c "
                f"{_fmt(-kx)} {_fmt(ry)} {_fmt(-rx)} {_fmt(ky)} {_fmt(-rx)} 0 c "
                f"{_fmt(-rx)} {_fmt(-ky)} {_fmt(-kx)} {_fmt(-ry)} 0 {_fmt(-ry)} c "
                f"{_fmt(kx)} {_fmt(-ry)} {_fmt(rx)} {_fmt(-ky)} {_fmt(rx)} 0 c h"
            )
            prefix = f"q {_fmt(ca)} {_fmt(sa)} {_fmt(-sa)} {_fmt(ca)} {_fmt(cx)} {_fmt(cy)} cm "
            suffix = " Q"
        else:
            path = (
                f"{_fmt(cx + rx)} {_fmt(cy)} m "
                f"{_fmt(cx + rx)} {_fmt(cy + ky)} {_fmt(cx + kx)} {_fmt(cy + ry)} {_fmt(cx)} {_fmt(cy + ry)} c "
                f"{_fmt(cx - kx)} {_fmt(cy + ry)} {_fmt(cx - rx)} {_fmt(cy + ky)} {_fmt(cx - rx)} {_fmt(cy)} c "
                f"{_fmt(cx - rx)} {_fmt(cy - ky)} {_fmt(cx - kx)} {_fmt(cy - ry)} {_fmt(cx)} {_fmt(cy - ry)} c "
                f"{_fmt(cx + kx)} {_fmt(cy - ry)} {_fmt(cx + rx)} {_fmt(cy - ky)} {_fmt(cx + rx)} {_fmt(cy)} c h"
            )
            prefix = ""
            suffix = ""

        s = self.pages[-1]["stream"]
        if fill and stroke:
            fr, fg, fb = _hex_to_rgb(fill)
            sr, sg, sb = _hex_to_rgb(stroke)
            s.append(
                f"{prefix}{fr:.3f} {fg:.3f} {fb:.3f} rg {sr:.3f} {sg:.3f} {sb:.3f} RG "
                f"{_fmt(lw)} w {path} B{suffix}"
            )
        elif fill:
            fr, fg, fb = _hex_to_rgb(fill)
            s.append(f"{prefix}{fr:.3f} {fg:.3f} {fb:.3f} rg {path} f{suffix}")
        elif stroke:
            sr, sg, sb = _hex_to_rgb(stroke)
            s.append(f"{prefix}{sr:.3f} {sg:.3f} {sb:.3f} RG {_fmt(lw)} w {path} S{suffix}")

    def circle(
        self,
        cx: float,
        cy: float,
        r: float,
        fill: str | None = None,
        stroke: str | None = None,
        lw: float = 1.0,
    ) -> None:
        """Zeichnet einen Kreis mit 4 kubischen Bézier-Bögen."""
        self.ellipse(cx, cy, r, r, fill=fill, stroke=stroke, lw=lw)

    def cubic_curve(
        self,
        x1: float,
        y1: float,
        cx1: float,
        cy1: float,
        cx2: float,
        cy2: float,
        x2: float,
        y2: float,
        color: str = "#000000",
        lw: float = 1.0,
        style: str = "solid",
    ) -> None:
        """Zeichnet eine kubische Bézier-Kurve für organisch geschwungene Äste."""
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
                for sign in (1.0, -1.0):
                    ox, oy = nx * sign, ny * sign
                    s.append(
                        f"q 1 J {r:.3f} {g:.3f} {b:.3f} RG {_fmt(sub_lw)} w "
                        f"{_fmt(x1 + ox)} {_fmt(y1 + oy)} m "
                        f"{_fmt(cx1 + ox)} {_fmt(cy1 + oy)} {_fmt(cx2 + ox)} {_fmt(cy2 + oy)} "
                        f"{_fmt(x2 + ox)} {_fmt(y2 + oy)} c S Q"
                    )
                return

        dash_prefix = ""
        if style == "dashed":
            dash_prefix = "[4 3] 0 d "
        elif style == "dotted":
            dash_prefix = "[1.5 2] 0 d "
        else:
            dash_prefix = "[] 0 d "

        s.append(
            f"q 1 J {dash_prefix}{r:.3f} {g:.3f} {b:.3f} RG {_fmt(lw)} w "
            f"{_fmt(x1)} {_fmt(y1)} m {_fmt(cx1)} {_fmt(cy1)} {_fmt(cx2)} {_fmt(cy2)} "
            f"{_fmt(x2)} {_fmt(y2)} c S Q"
        )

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


# ---------------------------------------------------------------------------
# Dekorative Poster-Artworks (PDF & SVG)
# ---------------------------------------------------------------------------

def _draw_leaf_pair_pdf(
    pdf: PDF, cx: float, cy: float, scale: float, fill1: str, fill2: str, stem_col: str, angle_base: float
) -> None:
    rad = math.radians(angle_base)
    sx, sy = cx - math.cos(rad) * 14 * scale, cy - math.sin(rad) * 14 * scale
    ex, ey = cx + math.cos(rad) * 16 * scale, cy + math.sin(rad) * 16 * scale
    pdf.cubic_curve(sx, sy, cx, cy + 4 * scale, cx, cy - 2 * scale, ex, ey, stem_col, lw=max(0.6, 0.9 * scale))
    pdf.ellipse(cx + math.cos(rad + 0.55) * 9 * scale, cy + math.sin(rad + 0.55) * 9 * scale,
                10 * scale, 4.2 * scale, fill=fill1, angle=angle_base + 32)
    pdf.ellipse(cx + math.cos(rad - 0.55) * 9 * scale, cy + math.sin(rad - 0.55) * 9 * scale,
                9.5 * scale, 4.0 * scale, fill=fill2, angle=angle_base - 32)
    pdf.ellipse(ex, ey, 7.5 * scale, 3.2 * scale, fill=fill1, angle=angle_base)


def _draw_blossom_pdf(
    pdf: PDF, cx: float, cy: float, r: float, petal_col: str, center_col: str, leaf_col: str
) -> None:
    pdf.ellipse(cx - r * 1.15, cy - r * 0.45, r * 0.85, r * 0.36, fill=leaf_col, angle=-28)
    pdf.ellipse(cx + r * 1.15, cy + r * 0.35, r * 0.80, r * 0.34, fill=leaf_col, angle=24)
    for i in range(5):
        ang = i * 72.0 + 18.0
        rad = math.radians(ang)
        px = cx + math.cos(rad) * r * 0.72
        py = cy + math.sin(rad) * r * 0.72
        pdf.ellipse(px, py, r * 0.62, r * 0.38, fill=petal_col, angle=ang)
    pdf.circle(cx, cy, r * 0.28, fill=center_col)


def _draw_starburst_pdf(pdf: PDF, cx: float, cy: float, r: float, color: str, halo: str) -> None:
    pdf.circle(cx, cy, r * 0.55, fill=halo)
    pdf.line(cx - r, cy, cx + r, cy, color, lw=0.8)
    pdf.line(cx, cy - r, cx, cy + r, color, lw=0.8)
    d = r * 0.58
    pdf.line(cx - d, cy - d, cx + d, cy + d, color, lw=0.55)
    pdf.line(cx - d, cy + d, cx + d, cy - d, color, lw=0.55)
    pdf.circle(cx, cy, max(1.2, r * 0.18), fill=color)


def _draw_page_artwork_pdf(
    pdf: PDF,
    pw: float,
    ph: float,
    margin: float,
    theme: dict,
    page_bg: str,
    artwork: str | None = None,
    monogram: str = "",
) -> None:
    """Zeichnet das künstlerische Poster-Artwork hinter dem Stammbaum (PDF)."""
    art = _effective_artwork(theme, artwork)
    ornament = theme.get("ornament_color", theme["accent"])
    line_col = theme["line"]
    soft_1 = _blend_hex(page_bg, ornament, 0.16)
    soft_2 = _blend_hex(page_bg, theme["accent"], 0.11)
    soft_3 = _blend_hex(page_bg, line_col, 0.20)
    tint_m = _blend_hex(page_bg, theme.get("male_bar", ornament), 0.14)
    tint_f = _blend_hex(page_bg, theme.get("female_bar", theme["accent"]), 0.14)
    s = max(0.7, min(pw, ph) / 620.0)
    ins = max(10.0, margin * 0.45)

    if art == "botanical":
        # Zarter botanischer Rahmen
        pdf.rounded_rect(ins, ins, pw - 2 * ins, ph - 2 * ins, 12 * s, stroke=soft_3, lw=1.0)
        # Illustrierter Baumstamm + ausladende Äste + weiche Blätterkrone im Hintergrund
        cx = pw / 2.0
        canopy_y = ph * 0.56
        pdf.ellipse(cx, canopy_y + 18 * s, pw * 0.34, ph * 0.20, fill=soft_2)
        pdf.ellipse(cx - pw * 0.18, canopy_y - 10 * s, pw * 0.20, ph * 0.14, fill=soft_1)
        pdf.ellipse(cx + pw * 0.18, canopy_y - 10 * s, pw * 0.20, ph * 0.14, fill=soft_1)
        pdf.ellipse(cx, canopy_y + ph * 0.12, pw * 0.24, ph * 0.11, fill=soft_1)
        bark = _blend_hex(page_bg, line_col, 0.24)
        base_y = ins + 24 * s
        mid_y = ph * 0.42
        # Stamm
        pdf.cubic_curve(cx - 10 * s, base_y, cx - 5 * s, base_y + ph * 0.14, cx - 3 * s, mid_y - 12 * s, cx, mid_y, bark, lw=6.5 * s)
        pdf.cubic_curve(cx + 10 * s, base_y, cx + 5 * s, base_y + ph * 0.14, cx + 3 * s, mid_y - 12 * s, cx, mid_y, bark, lw=6.5 * s)
        # Wurzeln
        pdf.cubic_curve(cx - 6 * s, base_y + 6 * s, cx - 28 * s, base_y + 4 * s, cx - 44 * s, base_y - 2 * s, cx - 64 * s, base_y, bark, lw=2.2 * s)
        pdf.cubic_curve(cx + 6 * s, base_y + 6 * s, cx + 28 * s, base_y + 4 * s, cx + 44 * s, base_y - 2 * s, cx + 64 * s, base_y, bark, lw=2.2 * s)
        # Ausladende Äste
        pdf.cubic_curve(cx, mid_y, cx - pw * 0.08, mid_y + ph * 0.10, cx - pw * 0.18, canopy_y, cx - pw * 0.28, canopy_y + 20 * s, bark, lw=2.4 * s)
        pdf.cubic_curve(cx, mid_y, cx + pw * 0.08, mid_y + ph * 0.10, cx + pw * 0.18, canopy_y, cx + pw * 0.28, canopy_y + 20 * s, bark, lw=2.4 * s)
        pdf.cubic_curve(cx, mid_y + 10 * s, cx - pw * 0.04, canopy_y + 10 * s, cx - pw * 0.08, canopy_y + ph * 0.10, cx - pw * 0.12, canopy_y + ph * 0.15, bark, lw=1.8 * s)
        pdf.cubic_curve(cx, mid_y + 10 * s, cx + pw * 0.04, canopy_y + 10 * s, cx + pw * 0.08, canopy_y + ph * 0.10, cx + pw * 0.12, canopy_y + ph * 0.15, bark, lw=1.8 * s)
        # Eck-Blattpaare
        leaf1 = _blend_hex(page_bg, ornament, 0.34)
        leaf2 = _blend_hex(page_bg, theme["accent"], 0.26)
        _draw_leaf_pair_pdf(pdf, ins + 22 * s, ph - ins - 22 * s, s, leaf1, leaf2, bark, -45)
        _draw_leaf_pair_pdf(pdf, pw - ins - 22 * s, ph - ins - 22 * s, s, leaf1, leaf2, bark, -135)
        _draw_leaf_pair_pdf(pdf, ins + 22 * s, ins + 22 * s, s, leaf1, leaf2, bark, 45)
        _draw_leaf_pair_pdf(pdf, pw - ins - 22 * s, ins + 22 * s, s, leaf1, leaf2, bark, 135)
        return

    if art == "watercolor":
        # Weiche Aquarell-Farbwolken in Ecken & an Rändern
        pdf.ellipse(ins + 32 * s, ph - ins - 24 * s, 96 * s, 68 * s, fill=tint_f, angle=-18)
        pdf.ellipse(ins + 82 * s, ph - ins - 12 * s, 62 * s, 44 * s, fill=soft_1, angle=14)
        pdf.ellipse(pw - ins - 38 * s, ph - ins - 28 * s, 88 * s, 62 * s, fill=tint_m, angle=22)
        pdf.ellipse(pw - ins - 78 * s, ph - ins - 14 * s, 54 * s, 40 * s, fill=soft_2, angle=-15)
        pdf.ellipse(ins + 40 * s, ins + 30 * s, 86 * s, 56 * s, fill=tint_m, angle=16)
        pdf.ellipse(pw - ins - 36 * s, ins + 28 * s, 94 * s, 60 * s, fill=tint_f, angle=-20)
        pdf.ellipse(ins + 12 * s, ph * 0.5, 36 * s, 84 * s, fill=soft_2)
        pdf.ellipse(pw - ins - 12 * s, ph * 0.5, 36 * s, 84 * s, fill=soft_2)
        # Zarte gepunktete Aquarell-Ringe
        ring_col = _blend_hex(page_bg, ornament, 0.35)
        pdf.circle(ins + 48 * s, ph - ins - 38 * s, 32 * s, stroke=ring_col, lw=0.7)
        pdf.circle(pw - ins - 48 * s, ins + 38 * s, 30 * s, stroke=ring_col, lw=0.7)
        # Verspielte botanische Zweige in zwei gegenüberliegenden Ecken
        sprig_col = _blend_hex(page_bg, theme["accent"], 0.38)
        _draw_leaf_pair_pdf(pdf, ins + 28 * s, ph - ins - 28 * s, s * 0.95, soft_1, tint_m, sprig_col, -42)
        _draw_leaf_pair_pdf(pdf, pw - ins - 28 * s, ins + 28 * s, s * 0.95, soft_1, tint_f, sprig_col, 138)
        return

    if art == "floral":
        # Zarter floraler Innenrahmen
        pdf.rounded_rect(ins + 4, ins + 4, pw - 2 * (ins + 4), ph - 2 * (ins + 4), 14 * s, stroke=soft_3, lw=0.9)
        petal = _blend_hex(page_bg, theme.get("female_bar", ornament), 0.34)
        center = _blend_hex(page_bg, theme["accent"], 0.55)
        leaf = _blend_hex(page_bg, theme.get("couple_unmarried", line_col), 0.30)
        # 5-Blüten-Cluster in allen vier Ecken
        for (bx, by) in (
            (ins + 24 * s, ph - ins - 24 * s),
            (pw - ins - 24 * s, ph - ins - 24 * s),
            (ins + 24 * s, ins + 24 * s),
            (pw - ins - 24 * s, ins + 24 * s),
        ):
            _draw_blossom_pdf(pdf, bx, by, 13 * s, petal, center, leaf)
            dx = 20 * s if bx < pw / 2 else -20 * s
            dy = -12 * s if by > ph / 2 else 12 * s
            _draw_blossom_pdf(pdf, bx + dx, by + dy, 8.5 * s, soft_1, center, leaf)
        # Verstreute zarte Blütenblätter an den Seitenrändern
        for frac, ang in ((0.30, 28), (0.52, -22), (0.72, 35)):
            pdf.ellipse(ins + 12 * s, ph * frac, 5.5 * s, 2.5 * s, fill=petal, angle=ang)
            pdf.ellipse(pw - ins - 12 * s, ph * (1.0 - frac), 5.5 * s, 2.5 * s, fill=petal, angle=-ang)
        return

    if art == "celestial":
        gold = ornament
        soft_gold = _blend_hex(page_bg, gold, 0.38)
        halo = _blend_hex(page_bg, gold, 0.16)
        pdf.rect(ins, ins, pw - 2 * ins, ph - 2 * ins, stroke=soft_gold, lw=1.0)
        pdf.rect(ins + 4, ins + 4, pw - 2 * (ins + 4), ph - 2 * (ins + 4), stroke=halo, lw=0.5)
        # Eck-Sterne
        for (sx, sy) in (
            (ins + 18 * s, ph - ins - 18 * s),
            (pw - ins - 18 * s, ph - ins - 18 * s),
            (ins + 18 * s, ins + 18 * s),
            (pw - ins - 18 * s, ins + 18 * s),
        ):
            _draw_starburst_pdf(pdf, sx, sy, 9.5 * s, gold, halo)
        # Sternbild-Punkte & feine goldene Verbindungslinien entlang der Ränder
        constellations = [
            [(ins + 34 * s, ph - ins - 14 * s), (ins + 66 * s, ph - ins - 22 * s), (ins + 96 * s, ph - ins - 12 * s)],
            [(pw - ins - 34 * s, ph - ins - 14 * s), (pw - ins - 66 * s, ph - ins - 22 * s), (pw - ins - 96 * s, ph - ins - 12 * s)],
            [(ins + 12 * s, ph * 0.34), (ins + 18 * s, ph * 0.48), (ins + 11 * s, ph * 0.64)],
            [(pw - ins - 12 * s, ph * 0.36), (pw - ins - 18 * s, ph * 0.52), (pw - ins - 11 * s, ph * 0.66)],
        ]
        for pts in constellations:
            for i in range(len(pts) - 1):
                pdf.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], soft_gold, lw=0.45)
            for px, py in pts:
                pdf.circle(px, py, 2.0 * s, fill=gold)
        return

    if art == "festlich":
        # Festliches Konfetti- & Funkeln-Dekor (deterministisch aus dem Monogramm geseeded)
        rnd = random.Random(zlib.crc32(monogram.encode("utf-8")) if monogram else 7)
        pdf.rounded_rect(ins, ins, pw - 2 * ins, ph - 2 * ins, 12 * s, stroke=soft_3, lw=1.0)
        pdf.rounded_rect(ins + 4, ins + 4, pw - 2 * (ins + 4), ph - 2 * (ins + 4), 14 * s, stroke=soft_1, lw=0.6)
        confetti_cols = [
            soft_2,
            tint_m,
            tint_f,
            _blend_hex(page_bg, ornament, 0.42),
            _blend_hex(page_bg, theme["accent"], 0.32),
        ]
        edge_zone = min(pw, ph) * 0.16
        n = int(30 + min(pw, ph) / 34.0)
        for _i in range(n):
            fx = rnd.uniform(ins + 8 * s, pw - ins - 8 * s)
            fy = rnd.uniform(ins + 8 * s, ph - ins - 8 * s)
            edge_dist = min(fx - ins, pw - ins - fx, fy - ins, ph - ins - fy)
            if edge_dist > edge_zone and rnd.random() < 0.78:
                continue
            cw = rnd.uniform(3.4, 7.5) * s
            ch = rnd.uniform(1.6, 3.4) * s
            col = confetti_cols[rnd.randrange(len(confetti_cols))]
            pdf.ellipse(fx, fy, cw, ch, fill=col, angle=rnd.uniform(0.0, 180.0))
        for (sx, sy) in (
            (ins + 22 * s, ins + 22 * s),
            (pw - ins - 22 * s, ins + 22 * s),
            (ins + 22 * s, ph - ins - 22 * s),
            (pw - ins - 22 * s, ph - ins - 22 * s),
        ):
            _draw_starburst_pdf(pdf, sx, sy, 8.5 * s, theme["accent"], soft_2)
        for fx in (pw * 0.25, pw * 0.75):
            pdf.circle(fx, ins + 7 * s, 2.0 * s, fill=soft_2)
            pdf.circle(fx, ph - ins - 7 * s, 2.0 * s, fill=soft_2)
        return

    if art == "minimal":
        pdf.rect(ins, ins, pw - 2 * ins, ph - 2 * ins, stroke=soft_3, lw=0.8)
        pdf.rect(ins, ph - ins - 4.0, pw - 2 * ins, 4.0, fill=ornament)
        pdf.rect(ins, ins, pw - 2 * ins, 2.2, fill=ornament)
        return

    # "vintage" (Standard)
    border_outer = _blend_hex(page_bg, line_col, 0.55)
    border_inner = _blend_hex(page_bg, ornament, 0.50)
    pdf.rect(ins, ins, pw - 2 * ins, ph - 2 * ins, stroke=border_outer, lw=1.4)
    pdf.rect(ins + 4.5, ins + 4.5, pw - 2 * (ins + 4.5), ph - 2 * (ins + 4.5), stroke=border_inner, lw=0.6)
    # Ornate Eck-Medaillons
    mr = 7.0 * s
    for (mx, my) in (
        (ins + 4.5, ph - ins - 4.5),
        (pw - ins - 4.5, ph - ins - 4.5),
        (ins + 4.5, ins + 4.5),
        (pw - ins - 4.5, ins + 4.5),
    ):
        pdf.circle(mx, my, mr, fill=page_bg, stroke=border_outer, lw=0.9)
        pdf.circle(mx, my, mr * 0.55, fill=soft_1, stroke=border_inner, lw=0.6)
        pdf.circle(mx, my, mr * 0.22, fill=ornament)
    # Dezentes heraldisches Wappen-Medaillon unten rechts
    if monogram:
        cx_c = pw - ins - 28 * s
        cy_c = ins + 26 * s
        pdf.circle(cx_c, cy_c, 13 * s, fill=soft_1, stroke=border_inner, lw=0.8)
        pdf.circle(cx_c, cy_c, 10 * s, stroke=border_outer, lw=0.45)
        pdf.text_centered(cx_c, cy_c - 3.5 * s, monogram, 9.5 * s, border_outer, bold=True, max_width=18 * s)


def _draw_page_artwork_svg(
    w: float,
    h: float,
    theme: dict,
    fill_bg: str,
    artwork: str | None = None,
    monogram: str = "",
) -> list[str]:
    """Erzeugt SVG-Elemente für das künstlerische Poster-Artwork im Hintergrund."""
    art = _effective_artwork(theme, artwork)
    ornament = theme.get("ornament_color", theme["accent"])
    line_col = theme["line"]
    soft_1 = _blend_hex(fill_bg, ornament, 0.16)
    soft_2 = _blend_hex(fill_bg, theme["accent"], 0.11)
    soft_3 = _blend_hex(fill_bg, line_col, 0.22)
    tint_m = _blend_hex(fill_bg, theme.get("male_bar", ornament), 0.14)
    tint_f = _blend_hex(fill_bg, theme.get("female_bar", theme["accent"]), 0.14)
    s = max(0.75, min(w, h) / 680.0)
    ins = 12.0
    out: list[str] = ['  <g class="poster-artwork">']

    if art == "botanical":
        out.append(
            f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="{h - 2 * ins:.1f}" '
            f'rx="{12 * s:.1f}" fill="none" stroke="{soft_3}" stroke-width="1.2" />'
        )
        cx = w / 2.0
        canopy_y = h * 0.44
        out.append(f'    <ellipse cx="{cx:.1f}" cy="{canopy_y - 16 * s:.1f}" rx="{w * 0.34:.1f}" ry="{h * 0.20:.1f}" fill="{soft_2}" />')
        out.append(f'    <ellipse cx="{cx - w * 0.18:.1f}" cy="{canopy_y + 10 * s:.1f}" rx="{w * 0.20:.1f}" ry="{h * 0.14:.1f}" fill="{soft_1}" />')
        out.append(f'    <ellipse cx="{cx + w * 0.18:.1f}" cy="{canopy_y + 10 * s:.1f}" rx="{w * 0.20:.1f}" ry="{h * 0.14:.1f}" fill="{soft_1}" />')
        bark = _blend_hex(fill_bg, line_col, 0.24)
        base_y = h - ins - 24 * s
        mid_y = h * 0.58
        out.append(
            f'    <path d="M {cx - 9 * s:.1f} {base_y:.1f} C {cx - 5 * s:.1f} {base_y - h * 0.14:.1f}, '
            f'{cx - 3 * s:.1f} {mid_y + 12 * s:.1f}, {cx:.1f} {mid_y:.1f}" fill="none" stroke="{bark}" stroke-width="{6 * s:.1f}" stroke-linecap="round" />'
        )
        out.append(
            f'    <path d="M {cx + 9 * s:.1f} {base_y:.1f} C {cx + 5 * s:.1f} {base_y - h * 0.14:.1f}, '
            f'{cx + 3 * s:.1f} {mid_y + 12 * s:.1f}, {cx:.1f} {mid_y:.1f}" fill="none" stroke="{bark}" stroke-width="{6 * s:.1f}" stroke-linecap="round" />'
        )
        out.append(
            f'    <path d="M {cx:.1f} {mid_y:.1f} C {cx - w * 0.08:.1f} {mid_y - h * 0.10:.1f}, '
            f'{cx - w * 0.18:.1f} {canopy_y:.1f}, {cx - w * 0.28:.1f} {canopy_y - 18 * s:.1f}" fill="none" stroke="{bark}" stroke-width="{2.5 * s:.1f}" stroke-linecap="round" />'
        )
        out.append(
            f'    <path d="M {cx:.1f} {mid_y:.1f} C {cx + w * 0.08:.1f} {mid_y - h * 0.10:.1f}, '
            f'{cx + w * 0.18:.1f} {canopy_y:.1f}, {cx + w * 0.28:.1f} {canopy_y - 18 * s:.1f}" fill="none" stroke="{bark}" stroke-width="{2.5 * s:.1f}" stroke-linecap="round" />'
        )
        leaf1 = _blend_hex(fill_bg, ornament, 0.34)
        for (lx, ly, rot) in (
            (ins + 24 * s, ins + 24 * s, 35),
            (w - ins - 24 * s, ins + 24 * s, -35),
            (ins + 24 * s, h - ins - 24 * s, -35),
            (w - ins - 24 * s, h - ins - 24 * s, 35),
        ):
            out.append(f'    <ellipse cx="{lx:.1f}" cy="{ly:.1f}" rx="{11 * s:.1f}" ry="{4.5 * s:.1f}" fill="{leaf1}" transform="rotate({rot} {lx:.1f} {ly:.1f})" />')
    elif art == "watercolor":
        out.append(f'    <ellipse cx="{ins + 36 * s:.1f}" cy="{ins + 26 * s:.1f}" rx="{96 * s:.1f}" ry="{66 * s:.1f}" fill="{tint_f}" />')
        out.append(f'    <ellipse cx="{w - ins - 38 * s:.1f}" cy="{ins + 28 * s:.1f}" rx="{88 * s:.1f}" ry="{62 * s:.1f}" fill="{tint_m}" />')
        out.append(f'    <ellipse cx="{ins + 40 * s:.1f}" cy="{h - ins - 30 * s:.1f}" rx="{86 * s:.1f}" ry="{56 * s:.1f}" fill="{tint_m}" />')
        out.append(f'    <ellipse cx="{w - ins - 38 * s:.1f}" cy="{h - ins - 28 * s:.1f}" rx="{94 * s:.1f}" ry="{60 * s:.1f}" fill="{tint_f}" />')
        ring_col = _blend_hex(fill_bg, ornament, 0.36)
        out.append(f'    <circle cx="{ins + 52 * s:.1f}" cy="{ins + 42 * s:.1f}" r="{30 * s:.1f}" fill="none" stroke="{ring_col}" stroke-width="0.9" stroke-dasharray="2,4" />')
        out.append(f'    <circle cx="{w - ins - 52 * s:.1f}" cy="{h - ins - 42 * s:.1f}" r="{28 * s:.1f}" fill="none" stroke="{ring_col}" stroke-width="0.9" stroke-dasharray="2,4" />')
    elif art == "floral":
        out.append(
            f'    <rect x="{ins + 4:.1f}" y="{ins + 4:.1f}" width="{w - 2 * (ins + 4):.1f}" height="{h - 2 * (ins + 4):.1f}" '
            f'rx="{14 * s:.1f}" fill="none" stroke="{soft_3}" stroke-width="1.0" />'
        )
        petal = _blend_hex(fill_bg, theme.get("female_bar", ornament), 0.34)
        center = _blend_hex(fill_bg, theme["accent"], 0.55)
        for (bx, by) in (
            (ins + 26 * s, ins + 26 * s),
            (w - ins - 26 * s, ins + 26 * s),
            (ins + 26 * s, h - ins - 26 * s),
            (w - ins - 26 * s, h - ins - 26 * s),
        ):
            r = 12 * s
            for i in range(5):
                ang = i * 72.0 + 18.0
                rad = math.radians(ang)
                px = bx + math.cos(rad) * r * 0.72
                py = by + math.sin(rad) * r * 0.72
                out.append(f'    <ellipse cx="{px:.1f}" cy="{py:.1f}" rx="{r * 0.62:.1f}" ry="{r * 0.38:.1f}" fill="{petal}" transform="rotate({ang:.0f} {px:.1f} {py:.1f})" />')
            out.append(f'    <circle cx="{bx:.1f}" cy="{by:.1f}" r="{r * 0.28:.1f}" fill="{center}" />')
    elif art == "celestial":
        gold = ornament
        soft_gold = _blend_hex(fill_bg, gold, 0.38)
        halo = _blend_hex(fill_bg, gold, 0.16)
        out.append(f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="{h - 2 * ins:.1f}" fill="none" stroke="{soft_gold}" stroke-width="1.1" />')
        for (sx, sy) in (
            (ins + 18 * s, ins + 18 * s),
            (w - ins - 18 * s, ins + 18 * s),
            (ins + 18 * s, h - ins - 18 * s),
            (w - ins - 18 * s, h - ins - 18 * s),
        ):
            r = 9 * s
            out.append(f'    <circle cx="{sx:.1f}" cy="{sy:.1f}" r="{r * 0.55:.1f}" fill="{halo}" />')
            out.append(f'    <line x1="{sx - r:.1f}" y1="{sy:.1f}" x2="{sx + r:.1f}" y2="{sy:.1f}" stroke="{gold}" stroke-width="1.0" />')
            out.append(f'    <line x1="{sx:.1f}" y1="{sy - r:.1f}" x2="{sx:.1f}" y2="{sy + r:.1f}" stroke="{gold}" stroke-width="1.0" />')
            out.append(f'    <circle cx="{sx:.1f}" cy="{sy:.1f}" r="2.0" fill="{gold}" />')
    elif art == "festlich":
        rnd = random.Random(zlib.crc32(monogram.encode("utf-8")) if monogram else 7)
        out.append(
            f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="{h - 2 * ins:.1f}" '
            f'rx="{12 * s:.1f}" fill="none" stroke="{soft_3}" stroke-width="1.1" />'
        )
        out.append(
            f'    <rect x="{ins + 4:.1f}" y="{ins + 4:.1f}" width="{w - 2 * (ins + 4):.1f}" height="{h - 2 * (ins + 4):.1f}" '
            f'rx="{14 * s:.1f}" fill="none" stroke="{soft_1}" stroke-width="0.7" />'
        )
        confetti_cols = [
            soft_2,
            tint_m,
            tint_f,
            _blend_hex(fill_bg, ornament, 0.42),
            _blend_hex(fill_bg, theme["accent"], 0.32),
        ]
        edge_zone = min(w, h) * 0.16
        n = int(30 + min(w, h) / 34.0)
        for _i in range(n):
            fx = rnd.uniform(ins + 8 * s, w - ins - 8 * s)
            fy = rnd.uniform(ins + 8 * s, h - ins - 8 * s)
            edge_dist = min(fx - ins, w - ins - fx, fy - ins, h - ins - fy)
            if edge_dist > edge_zone and rnd.random() < 0.78:
                continue
            cw = rnd.uniform(3.4, 7.5) * s
            ch = rnd.uniform(1.6, 3.4) * s
            col = confetti_cols[rnd.randrange(len(confetti_cols))]
            ang = rnd.uniform(0.0, 180.0)
            out.append(
                f'    <ellipse cx="{fx:.1f}" cy="{fy:.1f}" rx="{cw:.1f}" ry="{ch:.1f}" fill="{col}" '
                f'transform="rotate({ang:.0f} {fx:.1f} {fy:.1f})" />'
            )
        for (sx, sy) in (
            (ins + 22 * s, ins + 22 * s),
            (w - ins - 22 * s, ins + 22 * s),
            (ins + 22 * s, h - ins - 22 * s),
            (w - ins - 22 * s, h - ins - 22 * s),
        ):
            r = 8.5 * s
            out.append(f'    <circle cx="{sx:.1f}" cy="{sy:.1f}" r="{r * 0.55:.1f}" fill="{soft_2}" />')
            out.append(f'    <line x1="{sx - r:.1f}" y1="{sy:.1f}" x2="{sx + r:.1f}" y2="{sy:.1f}" stroke="{theme["accent"]}" stroke-width="1.1" stroke-linecap="round" />')
            out.append(f'    <line x1="{sx:.1f}" y1="{sy - r:.1f}" x2="{sx:.1f}" y2="{sy + r:.1f}" stroke="{theme["accent"]}" stroke-width="1.1" stroke-linecap="round" />')
            out.append(f'    <circle cx="{sx:.1f}" cy="{sy:.1f}" r="2.0" fill="{theme["accent"]}" />')
        for fx in (w * 0.25, w * 0.75):
            out.append(f'    <circle cx="{fx:.1f}" cy="{ins + 7 * s:.1f}" r="{2.0 * s:.1f}" fill="{soft_2}" />')
            out.append(f'    <circle cx="{fx:.1f}" cy="{h - ins - 7 * s:.1f}" r="{2.0 * s:.1f}" fill="{soft_2}" />')
    elif art == "minimal":
        out.append(f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="{h - 2 * ins:.1f}" fill="none" stroke="{soft_3}" stroke-width="0.9" />')
        out.append(f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="4" fill="{ornament}" />')
    else:
        # vintage
        border_outer = _blend_hex(fill_bg, line_col, 0.55)
        border_inner = _blend_hex(fill_bg, ornament, 0.50)
        out.append(f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="{h - 2 * ins:.1f}" fill="none" stroke="{border_outer}" stroke-width="1.5" />')
        out.append(f'    <rect x="{ins + 5:.1f}" y="{ins + 5:.1f}" width="{w - 2 * (ins + 5):.1f}" height="{h - 2 * (ins + 5):.1f}" fill="none" stroke="{border_inner}" stroke-width="0.7" />')
        for (mx, my) in (
            (ins + 5, ins + 5),
            (w - ins - 5, ins + 5),
            (ins + 5, h - ins - 5),
            (w - ins - 5, h - ins - 5),
        ):
            out.append(f'    <circle cx="{mx:.1f}" cy="{my:.1f}" r="{6.5 * s:.1f}" fill="{fill_bg}" stroke="{border_outer}" stroke-width="1.0" />')
            out.append(f'    <circle cx="{mx:.1f}" cy="{my:.1f}" r="{2.4 * s:.1f}" fill="{ornament}" />')
        if monogram:
            cx_c = w - ins - 28 * s
            cy_c = h - ins - 28 * s
            out.append(f'    <circle cx="{cx_c:.1f}" cy="{cy_c:.1f}" r="{13 * s:.1f}" fill="{soft_1}" stroke="{border_inner}" stroke-width="0.9" />')
            out.append(
                f'    <text x="{cx_c:.1f}" y="{cy_c + 4 * s:.1f}" text-anchor="middle" '
                f'font-family="Georgia, serif" font-size="{11 * s:.1f}" font-weight="bold" fill="{border_outer}">{html_escape(monogram)}</text>'
            )

    out.append("  </g>")
    return out


# ---------------------------------------------------------------------------
# Header, Legende & Schnittmarken (PDF)
# ---------------------------------------------------------------------------

def _draw_header(
    pdf: PDF,
    pw: float,
    ph: float,
    margin: float,
    title: str,
    theme: dict,
    page_no: int,
    total: int,
    motto: str | None = None,
    subtitle: str | None = None,
    artwork: str | None = None,
    monogram: str = "",
) -> float:
    """Zeichnet den zentrierten künstlerischen Titel-Banner und gibt die verbrauchte Höhe zurück."""
    eff_motto = motto if motto is not None else (theme.get("motto") or "")
    ornament = theme.get("ornament_color", theme["accent"])
    header_bg = theme.get("header_bg")
    banner_h = 46.0 if eff_motto else 36.0
    top_y = ph - margin
    bottom_y = top_y - banner_h
    cx = pw / 2.0

    if header_bg:
        pdf.rounded_rect(margin, bottom_y, pw - 2 * margin, banner_h, 8.0, fill=header_bg, stroke=theme["line"], lw=0.55)

    # Titel zentriert
    title_fs = 15.0 if pw >= 500 else 12.5
    title_y = top_y - (18.0 if eff_motto else 21.0)
    safe_title = _pdf_safe_label(title)
    max_title_w = max(pw - 2 * margin - 90.0, 120.0)
    clipped_title = _truncate_text(safe_title, max_title_w, title_fs)
    title_approx_w = min(len(clipped_title) * title_fs * 0.52, max_title_w)

    # Dekorative linke & rechte Schnörkel-Linien neben dem Titel
    flourish_gap = 12.0
    left_end = cx - title_approx_w / 2.0 - flourish_gap
    right_start = cx + title_approx_w / 2.0 + flourish_gap
    left_start = margin + 18.0
    right_end = pw - margin - 18.0
    line_y = title_y + title_fs * 0.30

    if left_end - left_start > 16.0:
        pdf.line(left_start, line_y, left_end, line_y, ornament, lw=0.9)
        pdf.circle(left_end + 3.0, line_y, 1.8, fill=ornament)
    if right_end - right_start > 16.0:
        pdf.line(right_start, line_y, right_end, line_y, ornament, lw=0.9)
        pdf.circle(right_start - 3.0, line_y, 1.8, fill=ornament)

    # Optionales Monogramm-Emblem links im Banner
    if monogram and (pw - 2 * margin) >= 240.0:
        emb_r = 10.5
        emb_cx = margin + 18.0
        emb_cy = bottom_y + banner_h / 2.0
        emb_bg = _blend_hex(header_bg or theme["bg"], ornament, 0.22)
        pdf.circle(emb_cx, emb_cy, emb_r, fill=emb_bg, stroke=ornament, lw=0.9)
        pdf.text_centered(emb_cx, emb_cy - 3.2, monogram, 9.0, theme["text"], bold=True, max_width=18.0)

    pdf.text_centered(cx, title_y, clipped_title, title_fs, theme["text"], bold=True, max_width=max_title_w)

    # Motto-Untertitel
    if eff_motto:
        safe_motto = _pdf_safe_label(str(eff_motto))
        pdf.text_centered(cx, bottom_y + 10.0, safe_motto, 8.2, theme["subtext"], max_width=pw - 2 * margin - 110.0)

    # Kompakte Seiten-/Navigationsinfo rechts im Banner
    page_info = subtitle or (f"Seite {page_no}/{total}" if total > 1 else "")
    if page_info:
        safe_info = _pdf_safe_label(page_info)
        info_fs = 7.6
        info_w = min(len(safe_info) * info_fs * 0.54 + 10.0, 130.0)
        pill_x = pw - margin - info_w - 6.0
        pill_y = bottom_y + (banner_h - 14.0) / 2.0
        pdf.rounded_rect(pill_x, pill_y, info_w, 14.0, 7.0, fill=theme["box_fill"], stroke=ornament, lw=0.6)
        pdf.text_centered(pill_x + info_w / 2.0, pill_y + 4.0, safe_info, info_fs, theme["subtext"], bold=True, max_width=info_w - 6.0)

    # Feine florale/dekorative Trennlinie unter dem Banner
    if not header_bg:
        pdf.line(margin, bottom_y, pw - margin, bottom_y, theme["line"], 0.9)

    return banner_h + 10.0


def _draw_legend_pdf(pdf: PDF, margin: float, pw: float, theme: dict, right_note: str = "") -> None:
    """Zeichnet eine kompakte, abgerundete Beziehungs-Legende unten links."""
    items = [
        ("Verheiratet", "solid", theme.get("couple_married", theme["accent"])),
        ("Unverheiratet/Eltern", "dashed", theme.get("couple_unmarried", theme["accent"])),
        ("Geschieden", "dotted", theme.get("couple_divorced", theme["line"])),
        ("Adoptiert", "dashed", theme.get("line", "#666666")),
        ("Zwillinge", "twin", theme.get("accent", theme["line"])),
    ]
    box_h = 18.0
    box_y = margin
    note_reserve = 78.0 if right_note else 0.0
    box_w = min(pw - 2 * margin - note_reserve, 440.0)
    if box_w >= 120.0:
        legend_bg = theme.get("header_bg", theme["box_fill"])
        pdf.rounded_rect(margin, box_y, box_w, box_h, 6.0, fill=legend_bg, stroke=theme["line"], lw=0.6)

        cur_x = margin + 9.0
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

    if right_note:
        safe_note = _pdf_safe_label(right_note)
        pdf.text(pw - margin - 70.0, box_y + 5.5, safe_note, 7.5, theme["subtext"], bold=True)


def _draw_crop_marks_pdf(pdf: PDF, x: float, y: float, w: float, h: float, color: str) -> None:
    """Zeichnet feine Schnitt-/Ausrichtungsmarken (+) an den 4 Ecken des Kachelbereichs."""
    arm = 6.0
    for (cx, cy) in ((x, y), (x + w, y), (x, y + h), (x + w, y + h)):
        pdf.line(cx - arm, cy, cx + arm, cy, color, lw=0.55)
        pdf.line(cx, cy - arm, cx, cy + arm, color, lw=0.55)


# ---------------------------------------------------------------------------
# Personen-Karten & Organische Verbindungen (PDF)
# ---------------------------------------------------------------------------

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
    """Zeichnet den abgerundeten Kartenrahmen gemäß theme['card_style'] & theme['card_radius'].

    Gibt (content_left, content_bottom, content_height) zurück.
    """
    card_style = theme.get("card_style", "classic")
    shadow = theme.get("box_shadow")
    outline = theme["box_outline"]
    accent = theme["accent"]
    base_rad = float(theme.get("card_radius", 8.0))
    rad = min(max(2.0, base_rad * scale), w * 0.22, h * 0.32)

    if card_style == "modern":
        if shadow:
            pdf.rounded_rect(left + 1.8 * scale, bottom - 1.8 * scale, w, h, rad, fill=shadow)
        pdf.rounded_rect(left, bottom, w, h, rad, fill=fill, stroke=outline, lw=max(0.6, 1.0 * scale))
        bar_w = max(3.0, 6.2 * scale)
        pdf.rounded_rect(left + 1.0 * scale, bottom + 2.0 * scale, bar_w, max(2.0, h - 4.0 * scale), min(bar_w / 2.0, rad * 0.6), fill=bar_color)
        return left + bar_w + 1.5 * scale, bottom, h

    if card_style == "banner":
        if shadow:
            pdf.rounded_rect(left + 2.2 * scale, bottom - 2.2 * scale, w, h, rad, fill=shadow)
        pdf.rounded_rect(left, bottom, w, h, rad, fill=fill, stroke=outline, lw=max(0.6, 1.1 * scale))
        banner_h = max(4.5, 9.0 * scale)
        pdf.rounded_rect(left + 0.6 * scale, bottom + h - banner_h, w - 1.2 * scale, banner_h, min(rad * 0.85, banner_h * 0.5), fill=bar_color)
        return left + 2.0 * scale, bottom, h - banner_h

    if card_style in ("double_border", "ornate"):
        if shadow:
            pdf.rounded_rect(left + 2.2 * scale, bottom - 2.2 * scale, w, h, rad, fill=shadow)
        pdf.rounded_rect(left, bottom, w, h, rad, fill=fill, stroke=outline, lw=max(0.7, 1.2 * scale))
        inset = max(1.8, 3.2 * scale)
        if w > inset * 4 and h > inset * 4:
            pdf.rounded_rect(
                left + inset,
                bottom + inset,
                w - 2 * inset,
                h - 2 * inset,
                max(1.0, rad - inset * 0.6),
                stroke=accent,
                lw=max(0.4, 0.7 * scale),
            )
        # Feine runde Eck-Akzente
        dot_r = max(1.1, (2.2 if card_style == "ornate" else 1.5) * scale)
        for (dx, dy) in (
            (left + inset + 1.2 * scale, bottom + h - inset - 1.2 * scale),
            (left + w - inset - 1.2 * scale, bottom + h - inset - 1.2 * scale),
            (left + inset + 1.2 * scale, bottom + inset + 1.2 * scale),
            (left + w - inset - 1.2 * scale, bottom + inset + 1.2 * scale),
        ):
            pdf.circle(dx, dy, dot_r, fill=accent)
        bar_w = max(1.8, 3.2 * scale)
        pdf.rounded_rect(
            left + inset + 0.8 * scale,
            bottom + inset + 1.0 * scale,
            bar_w,
            max(1.0, h - 2 * inset - 2.0 * scale),
            bar_w / 2.0,
            fill=bar_color,
        )
        return left + inset + bar_w + 1.2 * scale, bottom + inset, max(1.0, h - 2 * inset)

    # classic (Standard)
    if shadow:
        pdf.rounded_rect(left + 2.2 * scale, bottom - 2.2 * scale, w, h, rad, fill=shadow)
    pdf.rounded_rect(left, bottom, w, h, rad, fill=fill, stroke=outline, lw=max(0.6, 1.1 * scale))
    bar_w = max(2.2, 4.6 * scale)
    pdf.rounded_rect(left + 1.0 * scale, bottom + 2.5 * scale, bar_w, max(2.0, h - 5.0 * scale), bar_w / 2.0, fill=bar_color)
    return left + bar_w + 1.5 * scale, bottom, h


def _group_curved_bus_edges(edges: list[Edge]) -> tuple[list[tuple[float, float, float, float, Edge]], set[int]]:
    """Erkennt orthogonale Eltern->Bus->Kinder-Gruppen und wandelt sie in direkte S-Kurven um.

    Gibt (curves, consumed_indices) zurück, wobei jede Kurve (x1, y1, x2, y2, source_edge) ist.
    """
    # Horizontale Bus-Kanten finden (kind=="child", y1==y2, |x2-x1|>1)
    bus_indices: list[int] = []
    for idx, e in enumerate(edges):
        if e.kind == "child" and not e.label and abs(e.y1 - e.y2) < 0.8 and abs(e.x2 - e.x1) > 1.0:
            bus_indices.append(idx)

    consumed: set[int] = set()
    curves: list[tuple[float, float, float, float, Edge]] = []

    for b_idx in bus_indices:
        bus = edges[b_idx]
        mid_y = bus.y1
        bx_min = min(bus.x1, bus.x2) - 1.5
        bx_max = max(bus.x1, bus.x2) + 1.5

        stems: list[tuple[int, Edge]] = []
        drops: list[tuple[int, Edge]] = []
        twins: list[tuple[int, Edge]] = []

        for idx, e in enumerate(edges):
            if idx == b_idx or idx in consumed:
                continue
            if e.kind == "child" and abs(e.x1 - e.x2) < 0.8:
                if bx_min <= e.x1 <= bx_max:
                    if abs(e.y2 - mid_y) < 0.8 and abs(e.y1 - mid_y) > 1.0:
                        stems.append((idx, e))
                    elif abs(e.y1 - mid_y) < 0.8 and abs(e.y2 - mid_y) > 1.0:
                        drops.append((idx, e))
            elif e.kind == "twin":
                if bx_min <= e.x1 <= bx_max and abs(e.y1 - mid_y) < 0.8:
                    twins.append((idx, e))

        # Nur umwandeln, wenn genau 1 Stamm vorhanden ist (eindeutige Eltern->Kinder-Gruppe)
        if len(stems) == 1 and (drops or twins):
            stem_idx, stem = stems[0]
            px, py = stem.x1, stem.y1
            consumed.add(b_idx)
            consumed.add(stem_idx)
            for d_idx, d_edge in drops:
                consumed.add(d_idx)
                curves.append((px, py, d_edge.x2, d_edge.y2, d_edge))
            # Zwillings-Verzweigungspunkt sauber anbinden
            if twins:
                seen_apex: set[tuple[int, int]] = set()
                for t_idx, t_edge in twins:
                    key = (round(t_edge.x1), round(t_edge.y1))
                    if key not in seen_apex:
                        seen_apex.add(key)
                        curves.append((px, py, t_edge.x1, t_edge.y1, stem))
                    # Zwillings-Äste selbst bleiben im normalen Loop als sanfte Kurven erhalten
    return curves, consumed


def _draw_edge_badge_pdf(
    pdf: PDF,
    cx: float,
    cy: float,
    label: str,
    edge_col: str,
    theme: dict,
    scale: float,
    bold: bool = True,
) -> None:
    safe_lbl = _pdf_safe_label(label)
    if not safe_lbl:
        return
    fs = max(5.6, 7.6 * scale)
    pad_x = max(5.0, 8.0 * scale)
    pill_w = max(22.0 * scale, len(safe_lbl) * fs * 0.56 + pad_x * 2.0)
    pill_h = max(10.0, fs + 4.8 * scale)
    pdf.rounded_rect(
        cx - pill_w / 2.0,
        cy - pill_h / 2.0,
        pill_w,
        pill_h,
        pill_h / 2.0,
        fill=theme["box_fill"],
        stroke=edge_col,
        lw=max(0.5, 0.85 * scale),
    )
    pdf.text_centered(
        cx,
        cy - fs * 0.34,
        safe_lbl,
        fs,
        edge_col,
        bold=bold,
        max_width=pill_w - 4.0 * scale,
    )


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
    connector_style: str | None = None,
) -> None:
    photo_cache: dict[str, tuple[bytes, int, int] | None] = {}
    eff_conn = _effective_connector_style(theme, connector_style)

    # 1. Verbindungslinien (organische Bézier-Kurven oder orthogonal)
    halo_col = theme["bg"]
    badges: list[tuple[float, float, str, str, bool]] = []
    consumed_edges: set[int] = set()
    if eff_conn == "curved" and layout.edges:
        curved_groups, consumed_edges = _group_curved_bus_edges(layout.edges)
        for sx, sy, ex, ey, src_edge in curved_groups:
            x1, y1 = to_x(sx, off_x), to_y(sy, off_y)
            x2, y2 = to_x(ex, off_x), to_y(ey, off_y)
            my = (y1 + y2) / 2.0
            edge_col = _edge_color(src_edge, theme)
            edge_style = getattr(src_edge, "style", "solid") or "solid"
            lw = max(0.7, 1.3 * scale)
            pdf.cubic_curve(x1, y1, x1, my, x2, my, x2, y2, halo_col, lw + 2.6, style="solid")
            pdf.cubic_curve(x1, y1, x1, my, x2, my, x2, y2, edge_col, lw, style=edge_style)
            if src_edge.label:
                badges.append(((x1 + x2) / 2.0, my, src_edge.label, edge_col, False))

    for idx, e in enumerate(layout.edges):
        if idx in consumed_edges:
            continue
        x1, y1 = to_x(e.x1, off_x), to_y(e.y1, off_y)
        x2, y2 = to_x(e.x2, off_x), to_y(e.y2, off_y)
        if e.kind == "couple":
            lw = 1.9 * scale
        elif e.kind == "twin":
            lw = 1.45 * scale
        else:
            lw = 1.25 * scale
        edge_col = _edge_color(e, theme)
        edge_style = getattr(e, "style", "solid") or "solid"

        is_diagonal = abs(x2 - x1) > 1.0 and abs(y2 - y1) > 1.0
        if eff_conn == "curved" and is_diagonal and e.kind != "couple":
            my = (y1 + y2) / 2.0
            pdf.cubic_curve(x1, y1, x1, my, x2, my, x2, y2, halo_col, max(0.65, lw) + 2.6, style="solid")
            pdf.cubic_curve(x1, y1, x1, my, x2, my, x2, y2, edge_col, max(0.65, lw), style=edge_style)
        else:
            pdf.line(x1, y1, x2, y2, halo_col, max(0.65, lw) + 2.6, style="solid")
            pdf.line(x1, y1, x2, y2, edge_col, max(0.65, lw), style=edge_style)

        if e.label:
            mx = (x1 + x2) / 2.0
            if e.kind == "couple":
                py = (y1 + y2) / 2.0 + max(8.0, 10.5 * scale)
                badges.append((mx, py, e.label, edge_col, True))
            elif e.kind == "twin":
                badges.append((x1, y1, e.label, edge_col, True))
            else:
                my = (y1 + y2) / 2.0
                badges.append((mx, my, e.label, edge_col, False))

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

        # Foto ODER charmanter kreisförmiger Monogramm-Avatar
        text_left = c_left + 4.5 * scale
        has_photo_drawn = False
        if p.photo:
            if p.photo not in photo_cache:
                photo_cache[p.photo] = _load_photo_as_jpeg(p.photo)
            loaded = photo_cache[p.photo]
            if loaded is not None:
                data, jw, jh = loaded
                thumb = min(c_h - 8 * scale, 40 * scale)
                if thumb >= 8:
                    px = c_left + 4.5 * scale
                    py = c_cy - thumb / 2
                    pdf.jpeg_bytes(data, jw, jh, px, py, thumb, thumb)
                    pdf.rect(px, py, thumb, thumb, stroke=theme["box_outline"], lw=max(0.4, 0.6 * scale))
                    text_left = px + thumb + 5 * scale
                    has_photo_drawn = True

        if not has_photo_drawn and w >= 72.0 and c_h >= 22.0:
            av_r = min(c_h * 0.32, 13.0 * scale)
            if av_r >= 5.5:
                av_cx = c_left + 4.5 * scale + av_r
                av_cy = c_cy
                av_fill = _blend_hex(fill, bar_color, 0.22)
                pdf.circle(av_cx, av_cy, av_r, fill=av_fill, stroke=bar_color, lw=max(0.5, 0.85 * scale))
                init_fs = max(5.2, av_r * 0.82)
                init_col = theme["text"] if theme.get("is_dark") else bar_color
                pdf.text_centered(av_cx, av_cy - init_fs * 0.34, _person_initials(p), init_fs, init_col, bold=True, max_width=av_r * 1.9)
                text_left = av_cx + av_r + 4.5 * scale

        text_w = max((left + w - 5 * scale) - text_left, 24 * scale)
        text_cx = text_left + text_w / 2

        name_fs = max(5.8, 9.2 * scale)
        sub_fs = max(4.8, 7.3 * scale)
        birth_sub = _person_name_changes(p)
        life = p.life_span()
        bplace = (getattr(p, "birth_place", "") or "").strip()

        name_lines = _wrap_name_lines(p.full_name(), text_w, name_fs)
        # Bei langem Namensänderungs-Zusatz Schrift leicht anpassen, damit nichts abgeschnitten wird
        sub_eff_fs = sub_fs
        if birth_sub and len(birth_sub) * sub_fs * 0.52 > text_w:
            sub_eff_fs = max(4.4, text_w / max(len(birth_sub) * 0.53, 1.0))

        # Zeilen vertikal harmonisch verteilen
        if len(name_lines) == 2 and birth_sub:
            pdf.text_centered(text_cx, c_cy + c_h * 0.27, name_lines[0], name_fs * 0.94, theme["text"], bold=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy + c_h * 0.08, name_lines[1], name_fs * 0.94, theme["text"], bold=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.13, birth_sub, sub_eff_fs, theme["subtext"], max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.34, life, sub_fs, theme["subtext"], max_width=text_w)
        elif len(name_lines) == 2:
            pdf.text_centered(text_cx, c_cy + c_h * 0.22, name_lines[0], name_fs * 0.96, theme["text"], bold=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy + c_h * 0.01, name_lines[1], name_fs * 0.96, theme["text"], bold=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.27, life, sub_fs, theme["subtext"], max_width=text_w)
        elif birth_sub:
            pdf.text_centered(text_cx, c_cy + c_h * 0.20, name_lines[0], name_fs, theme["text"], bold=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.05, birth_sub, sub_eff_fs, theme["subtext"], max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.31, life, sub_fs, theme["subtext"], max_width=text_w)
        elif bplace and c_h >= 28.0:
            pdf.text_centered(text_cx, c_cy + c_h * 0.20, name_lines[0], name_fs, theme["text"], bold=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.06, life, sub_fs, theme["subtext"], max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.30, bplace, max(4.5, sub_fs * 0.92), theme["subtext"], max_width=text_w)
        else:
            pdf.text_centered(text_cx, c_cy + c_h * 0.14, name_lines[0], name_fs, theme["text"], bold=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.21, life, sub_fs, theme["subtext"], max_width=text_w)

        # Seitenverweis-Badge (z. B. "→ S. 2") unten rechts an der Karte
        page_ref = getattr(n, "page_ref", "") or ""
        if page_ref:
            safe_ref = _pdf_safe_label(str(page_ref))
            ref_fs = max(5.0, 6.4 * scale)
            ref_w = max(24.0 * scale, len(safe_ref) * ref_fs * 0.56 + 7.0 * scale)
            ref_h = max(9.0, ref_fs + 3.4 * scale)
            rx = left + w - ref_w - 2.0 * scale
            ry = bottom - ref_h * 0.35
            badge_bg = theme["accent"]
            badge_fg = _contrast_text_color(badge_bg)
            pdf.rounded_rect(rx, ry, ref_w, ref_h, ref_h / 2.0, fill=badge_bg, stroke=theme["box_fill"], lw=max(0.4, 0.6 * scale))
            pdf.text_centered(rx + ref_w / 2.0, ry + ref_h * 0.24, safe_ref, ref_fs, badge_fg, bold=True, max_width=ref_w - 3.0 * scale)

    # 3. Edge-Badges (Hochzeitsdatum, Zwillinge, Adoption ...) immer obendrauf,
    #    damit sie nie von Karten verdeckt werden
    for bx, by, lbl, col, bold in badges:
        _draw_edge_badge_pdf(pdf, bx, by, lbl, col, theme, scale, bold=bold)


# ---------------------------------------------------------------------------
# Seiten-Rendering & Intelligente Mehrseiten-Modi
# ---------------------------------------------------------------------------

def _should_use_landscape(layout: Layout, landscape: bool, auto_orient: bool) -> bool:
    if landscape:
        return True
    if not auto_orient:
        return False
    rec_fn = getattr(_layout_mod, "recommend_orientation", None)
    if callable(rec_fn):
        try:
            res = rec_fn(layout)
            if isinstance(res, str):
                return res.lower() == "landscape"
            if isinstance(res, bool):
                return res
        except Exception:
            pass
    return layout.width > layout.height * 1.25


def _render_single_fit_page(
    pdf: PDF,
    tree: FamilyTree,
    layout: Layout,
    page_size: tuple[float, float],
    theme: dict,
    page_bg: str,
    margin: float,
    title: str,
    page_no: int,
    total_pages: int,
    landscape: bool = False,
    auto_orient: bool = False,
    artwork: str | None = None,
    connector_style: str | None = None,
    motto: str | None = None,
    subtitle: str | None = None,
) -> None:
    use_land = _should_use_landscape(layout, landscape, auto_orient)
    pw, ph = (max(page_size), min(page_size)) if use_land else page_size
    monogram = _title_monogram(title, theme)

    pdf.add_page(pw, ph)
    pdf.rect(0, 0, pw, ph, fill=page_bg)
    _draw_page_artwork_pdf(pdf, pw, ph, margin, theme, page_bg, artwork=artwork, monogram=monogram)
    header_h = _draw_header(
        pdf, pw, ph, margin, title, theme, page_no, total_pages,
        motto=motto, subtitle=subtitle, artwork=artwork, monogram=monogram,
    )
    legend_h = 24.0
    avail_w = max(pw - 2 * margin, 50.0)
    avail_h = max(ph - 2 * margin - header_h - legend_h, 50.0)

    if not layout.nodes:
        pdf.text(margin + 6, ph - margin - header_h - 18, "Keine Personen vorhanden.", 11, theme["subtext"])
        _draw_legend_pdf(pdf, margin, pw, theme)
        return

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

    scale = min(avail_w / content_w, avail_h / content_h, 1.65)
    extra_x = (avail_w - content_w * scale) / 2.0
    extra_y = (avail_h - content_h * scale) / 2.0

    pdf.push_clip(margin - 2, margin + legend_h - 2, avail_w + 4, avail_h + 4)

    def to_x(x: float, _ox: float) -> float:
        return margin + extra_x + (x - layout_min_x) * scale

    def to_y(y: float, _oy: float) -> float:
        return ph - margin - header_h - extra_y - (y - layout_min_y) * scale

    _draw_layout(pdf, tree, layout, theme, scale, to_x, to_y, 0.0, 0.0, connector_style=connector_style)
    pdf.pop_state()
    _draw_legend_pdf(pdf, margin, pw, theme)


def render_tree_to_pdf(
    tree: FamilyTree,
    layout: Layout,
    path: str | Path,
    page_size: tuple[float, float] = (595.0, 842.0),
    mode: str = "fit",
    theme_name: str = "Klassisch",
    margin: float = 30.0,
    title: str = "Familienstammbaum",
    bg_color: str | None = None,
    landscape: bool = False,
    artwork: str | None = None,
    connector_style: str | None = None,
    auto_orient: bool = False,
    motto: str | None = None,
    subtitle: str | None = None,
) -> int:
    """Rendert das Layout in ein PDF.

    mode "fit": kompletter Baum auf eine Seite skaliert (Poster).
    mode "tile": Baum in Seiten-Kacheln fester Skalierung mit Schnittmarken.
    Gibt die Seitenzahl zurück.
    """
    theme = get_theme(theme_name)
    page_bg = bg_color or theme["bg"]
    pdf = PDF()

    if mode == "fit" or not layout.nodes:
        _render_single_fit_page(
            pdf, tree, layout, page_size, theme, page_bg, margin, title,
            page_no=1, total_pages=1, landscape=landscape, auto_orient=auto_orient,
            artwork=artwork, connector_style=connector_style, motto=motto, subtitle=subtitle,
        )
        pdf.save(path)
        return len(pdf.pages)

    # Kachelmodus (Buch / mehrseitiges Poster) mit Schnittmarken (+) & Kachel-Fußzeile
    pw, ph = (max(page_size), min(page_size)) if landscape else page_size
    monogram = _title_monogram(title, theme)
    eff_motto = motto if motto is not None else (theme.get("motto") or "")
    header_h = (46.0 if eff_motto else 36.0) + 10.0
    legend_h = 24.0
    avail_w = max(pw - 2 * margin, 50.0)
    avail_h = max(ph - 2 * margin - header_h - legend_h, 50.0)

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
            _draw_page_artwork_pdf(pdf, pw, ph, margin, theme, page_bg, artwork=artwork, monogram=monogram)
            page_no = row * cols + col + 1
            _draw_header(
                pdf, pw, ph, margin, title, theme, page_no, total_pages,
                motto=motto, subtitle=subtitle, artwork=artwork, monogram=monogram,
            )
            _draw_crop_marks_pdf(pdf, margin - 2, margin + legend_h - 2, avail_w + 4, avail_h + 4, theme["line"])
            pdf.push_clip(margin - 2, margin + legend_h - 2, avail_w + 4, avail_h + 4)
            _draw_layout(pdf, tree, layout, theme, scale, to_x, to_y, off_x, off_y, connector_style=connector_style)
            pdf.pop_state()
            tile_note = f"Kachel R{row + 1}/S{col + 1}"
            _draw_legend_pdf(pdf, margin, pw, theme, right_note=tile_note)

    pdf.save(path)
    return len(pdf.pages)


def _call_layout_for_view(
    tree: FamilyTree,
    root_ids: list[str],
    view: str,
    focus_id: str | None = None,
    layout_style: str = "classic",
) -> Layout:
    """Ruft layout_for_view kompatibel mit/ohne layout_style-Parameter auf."""
    try:
        sig = inspect.signature(layout_for_view)
        if "layout_style" in sig.parameters:
            return layout_for_view(tree, root_ids, view, focus_id, layout_style=layout_style)
    except (TypeError, ValueError):
        pass
    return layout_for_view(tree, root_ids, view, focus_id)


def _resolve_view_and_tree(
    tree: FamilyTree, view: str, focus_id: str | None, layout_style: str = "classic"
) -> tuple[FamilyTree, Layout]:
    if view == "hourglass" and focus_id and focus_id in tree.persons:
        return tree, _call_layout_for_view(tree, tree.root_ids, "hourglass", focus_id, layout_style=layout_style)
    sub = tree.subtree(focus_id, view)
    layout_mode = "ancestors" if view == "ancestors" else "descendants"
    return sub, _call_layout_for_view(sub, sub.root_ids, layout_mode, focus_id, layout_style=layout_style)


def _normalize_page_slices(
    raw_slices,
    fallback_tree: FamilyTree,
    base_title: str,
    layout_style: str = "classic",
) -> list[tuple[str, str, FamilyTree, Layout]]:
    """Normalisiert Rückgaben von split_tree_into_branches / split_tree_by_generations."""
    if not raw_slices:
        return []
    result: list[tuple[str, str, FamilyTree, Layout]] = []
    total = len(raw_slices)
    for idx, item in enumerate(raw_slices, start=1):
        s_title = base_title
        s_sub = ""
        s_tree = fallback_tree
        s_root_ids: list[str] | None = None
        s_page_refs: dict[str, str] = {}
        s_layout: Layout | None = None

        if isinstance(item, dict):
            s_title = item.get("title") or base_title
            s_sub = item.get("subtitle") or item.get("back_ref") or ""
            s_tree = item.get("tree") or fallback_tree
            s_root_ids = item.get("root_ids")
            s_page_refs = item.get("page_refs") or {}
            s_layout = item.get("layout")
        elif isinstance(item, (tuple, list)):
            if len(item) >= 3 and isinstance(item[2], Layout):
                s_title = str(item[0] or base_title)
                if isinstance(item[1], FamilyTree):
                    s_tree = item[1]
                s_layout = item[2]
                if len(item) >= 4:
                    s_sub = str(item[3] or "")
            elif len(item) == 2 and isinstance(item[1], Layout):
                s_title = str(item[0] or base_title)
                s_layout = item[1]
        else:
            s_title = getattr(item, "title", None) or base_title
            s_sub = getattr(item, "subtitle", None) or getattr(item, "back_ref", None) or ""
            s_tree = getattr(item, "tree", None) or fallback_tree
            s_root_ids = getattr(item, "root_ids", None)
            s_page_refs = getattr(item, "page_refs", None) or {}
            s_layout = getattr(item, "layout", None)

        if s_layout is None and isinstance(s_tree, FamilyTree):
            rids = s_root_ids if s_root_ids is not None else s_tree.root_ids
            s_layout = _call_layout_for_view(s_tree, rids, "descendants", None, layout_style=layout_style)

        if s_layout is not None:
            if s_page_refs:
                for node in s_layout.nodes:
                    ref = s_page_refs.get(node.person_id)
                    if ref:
                        node.page_ref = ref
            if not s_sub:
                if idx == 1 and total > 1:
                    s_sub = f"Übersicht – Seite {idx}/{total}"
                elif total > 1:
                    s_sub = f"← Übersicht S. 1 ({idx}/{total})"
            elif total > 1 and f"/{total}" not in s_sub:
                s_sub = f"{s_sub} ({idx}/{total})"
            result.append((s_title, s_sub, s_tree, s_layout))
    return result


def _call_splitter(fn, tree: FamilyTree, root_ids: list[str], layout_style: str = "classic"):
    try:
        sig = inspect.signature(fn)
        kwargs = {}
        if "layout_style" in sig.parameters:
            kwargs["layout_style"] = layout_style
        return fn(tree, root_ids, **kwargs)
    except TypeError:
        return fn(tree, root_ids)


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
    layout_style: str = "classic",
    artwork: str | None = None,
    connector_style: str | None = None,
    auto_orient: bool = False,
    custom_title: str | None = None,
    motto: str | None = None,
) -> int:
    """Exportiert eine Ansicht als PDF in 4 Modi: fit, smart_branches, generations, tile."""
    sub, layout = _resolve_view_and_tree(tree, view, focus_id, layout_style=layout_style)
    size = custom_size if custom_size else PAGE_SIZES.get(page_label, (595.0, 842.0))
    title = custom_title or "Familienstammbaum"
    if not custom_title and focus_id and view != "all":
        p = tree.get_person(focus_id)
        if p:
            title += f" – {p.full_name()}"

    if mode in ("smart_branches", "generations"):
        splitter_name = "split_tree_into_branches" if mode == "smart_branches" else "split_tree_by_generations"
        splitter = getattr(_layout_mod, splitter_name, None)
        slices: list[tuple[str, str, FamilyTree, Layout]] = []
        if callable(splitter):
            try:
                raw = _call_splitter(splitter, sub, sub.root_ids, layout_style=layout_style)
                slices = _normalize_page_slices(raw, sub, title, layout_style=layout_style)
            except Exception:
                slices = []

        if slices:
            theme = get_theme(theme_name)
            page_bg = bg_color or theme["bg"]
            pdf = PDF()
            total = len(slices)
            for idx, (s_title, s_sub, s_tree, s_layout) in enumerate(slices, start=1):
                page_title = s_title if s_title else title
                _render_single_fit_page(
                    pdf, s_tree, s_layout, size, theme, page_bg, margin=30.0,
                    title=page_title, page_no=idx, total_pages=total,
                    landscape=landscape, auto_orient=auto_orient,
                    artwork=artwork, connector_style=connector_style,
                    motto=motto if idx == 1 else None, subtitle=s_sub,
                )
            pdf.save(path)
            return len(pdf.pages)
        # Fallback auf saubere Einzel-Übersichtsseite
        return render_tree_to_pdf(
            sub, layout, path, size, mode="fit", theme_name=theme_name,
            title=title, bg_color=bg_color, landscape=landscape,
            artwork=artwork, connector_style=connector_style,
            auto_orient=auto_orient, motto=motto,
        )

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
        artwork=artwork,
        connector_style=connector_style,
        auto_orient=auto_orient,
        motto=motto,
    )


# ---------------------------------------------------------------------------
# SVG-Export
# ---------------------------------------------------------------------------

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


def _svg_cubic_elements(
    x1: float,
    y1: float,
    cx1: float,
    cy1: float,
    cx2: float,
    cy2: float,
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
                f'{indent}<path d="M {x1 + nx:.1f} {y1 + ny:.1f} C {cx1 + nx:.1f} {cy1 + ny:.1f}, {cx2 + nx:.1f} {cy2 + ny:.1f}, {x2 + nx:.1f} {y2 + ny:.1f}" '
                f'fill="none" stroke="{color}" stroke-width="{sub_sw:.1f}" stroke-linecap="round" />',
                f'{indent}<path d="M {x1 - nx:.1f} {y1 - ny:.1f} C {cx1 - nx:.1f} {cy1 - ny:.1f}, {cx2 - nx:.1f} {cy2 - ny:.1f}, {x2 - nx:.1f} {y2 - ny:.1f}" '
                f'fill="none" stroke="{color}" stroke-width="{sub_sw:.1f}" stroke-linecap="round" />',
            ]
    dash = ""
    if style == "dashed":
        dash = ' stroke-dasharray="6,4"'
    elif style == "dotted":
        dash = ' stroke-dasharray="2,3"'
    return [
        f'{indent}<path d="M {x1:.1f} {y1:.1f} C {cx1:.1f} {cy1:.1f}, {cx2:.1f} {cy2:.1f}, {x2:.1f} {y2:.1f}" '
        f'fill="none" stroke="{color}" stroke-width="{sw:.1f}" stroke-linecap="round"{dash} />'
    ]


def _svg_edge_badge(cx: float, cy: float, label: str, edge_col: str, theme: dict, bold: bool = True) -> list[str]:
    pill_w = max(30.0, len(label) * 6.4 + 14.0)
    pill_h = 18.0
    fw = ' font-weight="bold"' if bold else ""
    return [
        f'    <rect x="{cx - pill_w / 2:.1f}" y="{cy - pill_h / 2:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="{pill_h / 2:.1f}" '
        f'fill="{theme["box_fill"]}" stroke="{edge_col}" stroke-width="1.1" />',
        f'    <text x="{cx:.1f}" y="{cy + 3.6:.1f}" text-anchor="middle" '
        f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="10.5"{fw} fill="{edge_col}">{html_escape(label)}</text>',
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
        f'  <rect x="24" y="{y_top:.1f}" width="{box_w:.1f}" height="{box_h:.1f}" rx="8" '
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
    layout_style: str = "classic",
    artwork: str | None = None,
    connector_style: str | None = None,
    custom_title: str | None = None,
    motto: str | None = None,
) -> Path:
    """Exportiert den Stammbaum (oder Teilbaum / Sanduhr) als verlustfreie SVG-Vektorgrafik."""
    theme = get_theme(theme_name)
    fill_bg = bg_color or theme["bg"]
    card_style = theme.get("card_style", "classic")
    card_rad = float(theme.get("card_radius", 8.0))
    ornament = theme.get("ornament_color", theme["accent"])
    eff_conn = _effective_connector_style(theme, connector_style)
    eff_motto = motto if motto is not None else (theme.get("motto") or "")
    sub, layout = _resolve_view_and_tree(tree, view, focus_id, layout_style=layout_style)

    header_h = 68.0 if eff_motto else 54.0
    legend_h = 38.0
    w = max(layout.width, 520.0)
    h = max(layout.height + header_h + legend_h, 300.0)
    title = custom_title or "Familienstammbaum"
    if not custom_title and focus_id and view != "all":
        p = tree.get_person(focus_id)
        if p:
            title += f" – {p.full_name()}"
    monogram = _title_monogram(title, theme)

    header_bg = theme.get("header_bg")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" viewBox="0 0 {w:.0f} {h:.0f}">',
        f'  <rect width="100%" height="100%" fill="{fill_bg}" />',
    ]
    lines.extend(_draw_page_artwork_svg(w, h, theme, fill_bg, artwork=artwork, monogram=monogram))

    # Künstlerischer zentrierter Header-Banner
    banner_h = 52.0 if eff_motto else 38.0
    if header_bg:
        lines.append(
            f'  <rect x="24" y="10" width="{w - 48:.0f}" height="{banner_h:.0f}" rx="10" fill="{header_bg}" stroke="{theme["line"]}" stroke-width="0.8" />'
        )
    cx = w / 2.0
    title_y = 32.0 if eff_motto else 35.0
    approx_tw = len(title) * 9.5
    if cx - approx_tw / 2 - 46 > 44:
        lines.append(f'  <line x1="44" y1="{title_y - 5:.1f}" x2="{cx - approx_tw / 2 - 14:.1f}" y2="{title_y - 5:.1f}" stroke="{ornament}" stroke-width="1.2" />')
        lines.append(f'  <circle cx="{cx - approx_tw / 2 - 10:.1f}" cy="{title_y - 5:.1f}" r="2.2" fill="{ornament}" />')
        lines.append(f'  <line x1="{cx + approx_tw / 2 + 14:.1f}" y1="{title_y - 5:.1f}" x2="{w - 44:.1f}" y2="{title_y - 5:.1f}" stroke="{ornament}" stroke-width="1.2" />')
        lines.append(f'  <circle cx="{cx + approx_tw / 2 + 10:.1f}" cy="{title_y - 5:.1f}" r="2.2" fill="{ornament}" />')
    lines.append(
        f'  <text x="{cx:.1f}" y="{title_y:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" '
        f'font-size="18" font-weight="bold" fill="{theme["text"]}">{html_escape(title)}</text>'
    )
    if eff_motto:
        lines.append(
            f'  <text x="{cx:.1f}" y="{title_y + 18:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" '
            f'font-size="11" font-style="italic" fill="{theme["subtext"]}">{html_escape(str(eff_motto))}</text>'
        )
    lines.append(f'  <g transform="translate(0, {header_h:.0f})">')

    # Verbindungslinien (Kurven oder orthogonal) mit hellem Halo, damit sie klar erkennbar sind
    badge_lines: list[str] = []
    consumed_edges: set[int] = set()
    if eff_conn == "curved" and layout.edges:
        curved_groups, consumed_edges = _group_curved_bus_edges(layout.edges)
        for sx, sy, ex, ey, src_edge in curved_groups:
            my = (sy + ey) / 2.0
            edge_col = _edge_color(src_edge, theme)
            edge_style = getattr(src_edge, "style", "solid") or "solid"
            lines.extend(_svg_cubic_elements(sx, sy, sx, my, ex, my, ex, ey, fill_bg, 1.6 + 3.0, style="solid"))
            lines.extend(_svg_cubic_elements(sx, sy, sx, my, ex, my, ex, ey, edge_col, 1.6, style=edge_style))
            if src_edge.label:
                badge_lines.extend(_svg_edge_badge((sx + ex) / 2.0, my, src_edge.label, edge_col, theme, bold=False))

    for idx, e in enumerate(layout.edges):
        if idx in consumed_edges:
            continue
        if e.kind == "couple":
            sw = 2.3
        elif e.kind == "twin":
            sw = 1.8
        else:
            sw = 1.6
        edge_col = _edge_color(e, theme)
        edge_style = getattr(e, "style", "solid") or "solid"
        is_diagonal = abs(e.x2 - e.x1) > 1.0 and abs(e.y2 - e.y1) > 1.0
        if eff_conn == "curved" and is_diagonal and e.kind != "couple":
            my = (e.y1 + e.y2) / 2.0
            lines.extend(_svg_cubic_elements(e.x1, e.y1, e.x1, my, e.x2, my, e.x2, e.y2, fill_bg, sw + 3.0, style="solid"))
            lines.extend(_svg_cubic_elements(e.x1, e.y1, e.x1, my, e.x2, my, e.x2, e.y2, edge_col, sw, style=edge_style))
        else:
            lines.extend(_svg_line_elements(e.x1, e.y1, e.x2, e.y2, fill_bg, sw + 3.0, style="solid"))
            lines.extend(_svg_line_elements(e.x1, e.y1, e.x2, e.y2, edge_col, sw, style=edge_style))

        if e.label:
            mx = (e.x1 + e.x2) / 2.0
            if e.kind == "couple":
                my = (e.y1 + e.y2) / 2.0 - 13.0
                badge_lines.extend(_svg_edge_badge(mx, my, e.label, edge_col, theme, bold=True))
            elif e.kind == "twin":
                badge_lines.extend(_svg_edge_badge(e.x1, e.y1, e.label, edge_col, theme, bold=True))
            else:
                my = (e.y1 + e.y2) / 2.0
                badge_lines.extend(_svg_edge_badge(mx, my, e.label, edge_col, theme, bold=False))

    # Personen-Karten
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
        r = min(max(3.0, card_rad), 14.0)

        text_y_offset = 0.0
        content_left = left + 8.0

        if card_style == "modern":
            if shadow:
                lines.append(f'    <rect x="{left + 2.5:.1f}" y="{top + 2.5:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" fill="{shadow}" />')
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.2" />'
            )
            lines.append(
                f'    <rect x="{left + 1.5:.1f}" y="{top + 3.0:.1f}" width="6.5" height="{BOX_H - 6.0:.1f}" rx="3" fill="{bar_color}" />'
            )
            content_left = left + 10.0
        elif card_style == "banner":
            if shadow:
                lines.append(f'    <rect x="{left + 3:.1f}" y="{top + 3:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" fill="{shadow}" />')
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.4" />'
            )
            lines.append(
                f'    <rect x="{left + 0.8:.1f}" y="{top:.1f}" width="{BOX_W - 1.6:.1f}" height="10" rx="{min(r, 5.0):.1f}" fill="{bar_color}" />'
            )
            content_left = left + 6.0
            text_y_offset = 5.0
        elif card_style in ("double_border", "ornate"):
            if shadow:
                lines.append(f'    <rect x="{left + 3:.1f}" y="{top + 3:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" fill="{shadow}" />')
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.5" />'
            )
            lines.append(
                f'    <rect x="{left + 4:.1f}" y="{top + 4:.1f}" width="{BOX_W - 8:.1f}" height="{BOX_H - 8:.1f}" rx="{max(2.0, r - 3.0):.1f}" '
                f'fill="none" stroke="{accent}" stroke-width="0.9" />'
            )
            dr = 2.4 if card_style == "ornate" else 1.8
            for (dx, dy) in ((left + 6, top + 6), (left + BOX_W - 6, top + 6), (left + 6, top + BOX_H - 6), (left + BOX_W - 6, top + BOX_H - 6)):
                lines.append(f'    <circle cx="{dx:.1f}" cy="{dy:.1f}" r="{dr:.1f}" fill="{accent}" />')
            lines.append(
                f'    <rect x="{left + 5:.1f}" y="{top + 5:.1f}" width="3.8" height="{BOX_H - 10:.1f}" rx="1.9" fill="{bar_color}" />'
            )
            content_left = left + 11.0
        else:
            if shadow:
                lines.append(f'    <rect x="{left + 3:.1f}" y="{top + 3:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" fill="{shadow}" />')
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.4" />'
            )
            lines.append(
                f'    <rect x="{left + 1.5:.1f}" y="{top + 3.0:.1f}" width="5.5" height="{BOX_H - 6.0:.1f}" rx="2.5" fill="{bar_color}" />'
            )
            content_left = left + 9.0

        # Kreisförmiger Monogramm-Avatar links in der Karte
        av_r = 14.0
        av_cx = content_left + av_r + 3.0
        av_cy = n.y + text_y_offset
        av_fill = _blend_hex(card_fill, bar_color, 0.22)
        init_col = theme["text"] if theme.get("is_dark") else bar_color
        lines.append(f'    <circle cx="{av_cx:.1f}" cy="{av_cy:.1f}" r="{av_r:.1f}" fill="{av_fill}" stroke="{bar_color}" stroke-width="1.1" />')
        lines.append(
            f'    <text x="{av_cx:.1f}" y="{av_cy + 4.0:.1f}" text-anchor="middle" '
            f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="11" font-weight="bold" fill="{init_col}">{html_escape(_person_initials(p))}</text>'
        )

        text_left = av_cx + av_r + 5.0
        text_w = max((left + BOX_W - 6.0) - text_left, 80.0)
        text_x = text_left + text_w / 2.0

        birth_sub = _person_name_changes(p)
        life = p.life_span()
        bplace = (getattr(p, "birth_place", "") or "").strip()
        name_lines = _wrap_name_lines(p.full_name(), text_w, 11.5)
        ny = n.y + text_y_offset

        if len(name_lines) == 2 and birth_sub:
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 15:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="11" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[0])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 2:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="11" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[1])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 11:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="9" fill="{theme["subtext"]}">{html_escape(birth_sub)}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 23:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="9.5" fill="{theme["subtext"]}">{html_escape(life)}</text>')
        elif len(name_lines) == 2:
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 11:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="11.5" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[0])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 3:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="11.5" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[1])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 19:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="9.5" fill="{theme["subtext"]}">{html_escape(life)}</text>')
        elif birth_sub:
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 12:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="11.5" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[0])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 4:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="9.2" fill="{theme["subtext"]}">{html_escape(birth_sub)}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 19:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="9.5" fill="{theme["subtext"]}">{html_escape(life)}</text>')
        elif bplace:
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 11:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="11.5" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[0])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 5:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="9.5" fill="{theme["subtext"]}">{html_escape(life)}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 19:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="8.8" fill="{theme["subtext"]}">{html_escape(_truncate_text(bplace, text_w, 8.8))}</text>')
        else:
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 5:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="11.5" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[0])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 14:.1f}" text-anchor="middle" font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="9.5" fill="{theme["subtext"]}">{html_escape(life)}</text>')

        # Seitenverweis-Badge unten rechts
        page_ref = getattr(n, "page_ref", "") or ""
        if page_ref:
            ref_w = max(34.0, len(page_ref) * 5.8 + 10.0)
            ref_h = 15.0
            rx = left + BOX_W - ref_w - 3.0
            ry = top + BOX_H - ref_h * 0.65
            badge_bg = theme["accent"]
            badge_fg = _contrast_text_color(badge_bg)
            lines.append(
                f'    <rect x="{rx:.1f}" y="{ry:.1f}" width="{ref_w:.1f}" height="{ref_h:.1f}" rx="{ref_h / 2:.1f}" '
                f'fill="{badge_bg}" stroke="{theme["box_fill"]}" stroke-width="0.9" />'
            )
            lines.append(
                f'    <text x="{rx + ref_w / 2:.1f}" y="{ry + 10.5:.1f}" text-anchor="middle" '
                f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="8.5" font-weight="bold" fill="{badge_fg}">{html_escape(str(page_ref))}</text>'
            )

    # Edge-Badges (Hochzeitsdatum, Zwillinge, ...) erst nach den Karten -> immer sichtbar
    lines.extend(badge_lines)
    lines.append("  </g>")
    lines.extend(_svg_legend(h - legend_h + 6.0, w, theme))
    lines.append("</svg>")
    out = Path(path)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
