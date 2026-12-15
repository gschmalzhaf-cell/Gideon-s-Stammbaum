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

import base64
import hashlib
import inspect
import io
import math
import mimetypes
import os
import random
import re
import sys
import zlib
from html import escape as html_escape
from pathlib import Path

from . import layout as _layout_mod
from .layout import (
    BOX_H,
    BOX_W,
    MIN_READABLE_NAME_FS,
    MIN_READABLE_SCALE,
    MIN_READABLE_SUB_FS,
    Edge,
    Layout,
    layout_dynamic,
    layout_for_view,
    measure_layout_fit,
    split_tree_into_pages,
)
from .model import FamilyTree
from .themes import (
    MM_TO_PT,
    PAGE_SIZES,
    RELATION_VISUALS,
    get_theme,
    get_theme_tokens,
    theme_supports_heritage_art,
)

try:
    from PIL import Image as _PILImage
    from PIL import ImageOps as _PILImageOps
except ImportError:  # pragma: no cover - optional dependency
    _PILImage = None
    _PILImageOps = None

# Kubische Bézier-Konstante für 90°-Kreisbögen: 4 * (sqrt(2) - 1) / 3
_KAPPA = 0.5522847498
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}

# ---------------------------------------------------------------------------
# Buchformate & Dynamische Seitenanpassung (Export 2a / 2b)
# ---------------------------------------------------------------------------

DEFAULT_BOOK_FORMAT = "a4_landscape"

BOOK_FORMATS: dict[str, dict] = {
    "a4_landscape": {
        "key": "a4_landscape",
        "label": "A4 Querformat (297 × 210 mm) – Klassisches Familienbuch",
        "short_label": "A4 Querformat",
        "width_mm": 297.0,
        "height_mm": 210.0,
        "width_pt": round(297.0 * MM_TO_PT, 2),
        "height_pt": round(210.0 * MM_TO_PT, 2),
        "orientation": "landscape",
        "margin_mm": 12.0,
        "margin_pt": 30.0,
        "category": "standard",
    },
    "a4_portrait": {
        "key": "a4_portrait",
        "label": "A4 Hochformat (210 × 297 mm) – Hochkant-Chronik",
        "short_label": "A4 Hochformat",
        "width_mm": 210.0,
        "height_mm": 297.0,
        "width_pt": round(210.0 * MM_TO_PT, 2),
        "height_pt": round(297.0 * MM_TO_PT, 2),
        "orientation": "portrait",
        "margin_mm": 12.0,
        "margin_pt": 30.0,
        "category": "standard",
    },
    "a5_portrait": {
        "key": "a5_portrait",
        "label": "A5 Hochformat (148 × 210 mm) – Kompaktes Taschenbuch",
        "short_label": "A5 Hochformat",
        "width_mm": 148.0,
        "height_mm": 210.0,
        "width_pt": round(148.0 * MM_TO_PT, 2),
        "height_pt": round(210.0 * MM_TO_PT, 2),
        "orientation": "portrait",
        "margin_mm": 10.0,
        "margin_pt": 22.0,
        "category": "compact",
    },
    "a5_landscape": {
        "key": "a5_landscape",
        "label": "A5 Querformat (210 × 148 mm) – Quer-Büchlein",
        "short_label": "A5 Querformat",
        "width_mm": 210.0,
        "height_mm": 148.0,
        "width_pt": round(210.0 * MM_TO_PT, 2),
        "height_pt": round(148.0 * MM_TO_PT, 2),
        "orientation": "landscape",
        "margin_mm": 10.0,
        "margin_pt": 22.0,
        "category": "compact",
    },
    "a3_landscape": {
        "key": "a3_landscape",
        "label": "A3 Querformat (420 × 297 mm) – Großformat-Chronik",
        "short_label": "A3 Querformat",
        "width_mm": 420.0,
        "height_mm": 297.0,
        "width_pt": round(420.0 * MM_TO_PT, 2),
        "height_pt": round(297.0 * MM_TO_PT, 2),
        "orientation": "landscape",
        "margin_mm": 14.0,
        "margin_pt": 34.0,
        "category": "large",
    },
    "square_21": {
        "key": "square_21",
        "label": "Fotobuch Quadratisch (210 × 210 mm)",
        "short_label": "Fotobuch 21×21 cm",
        "width_mm": 210.0,
        "height_mm": 210.0,
        "width_pt": round(210.0 * MM_TO_PT, 2),
        "height_pt": round(210.0 * MM_TO_PT, 2),
        "orientation": "square",
        "margin_mm": 11.0,
        "margin_pt": 26.0,
        "category": "photobook",
    },
    "letter_landscape": {
        "key": "letter_landscape",
        "label": "US Letter Querformat (279 × 216 mm)",
        "short_label": "US Letter Querformat",
        "width_mm": 279.4,
        "height_mm": 215.9,
        "width_pt": 792.0,
        "height_pt": 612.0,
        "orientation": "landscape",
        "margin_mm": 12.0,
        "margin_pt": 30.0,
        "category": "us",
    },
    "letter_portrait": {
        "key": "letter_portrait",
        "label": "US Letter Hochformat (216 × 279 mm)",
        "short_label": "US Letter Hochformat",
        "width_mm": 215.9,
        "height_mm": 279.4,
        "width_pt": 612.0,
        "height_pt": 792.0,
        "orientation": "portrait",
        "margin_mm": 12.0,
        "margin_pt": 30.0,
        "category": "us",
    },
}

BOOK_FIT_MODES: dict[str, str] = {
    "auto": "Dynamisch lesbar auf Seiten aufteilen (empfohlen)",
    "single_page": "Alles optimal auf eine Seite anpassen",
    "generations": "Nach Generationen aufteilen (lesbar)",
    "tile": "Poster-Kacheln mit Schnittmarken",
}


def get_book_format(book_format: str | None = DEFAULT_BOOK_FORMAT) -> dict:
    """Liefert die Buchformat-Spezifikation per Key oder Anzeige-Label (Fallback: a4_landscape)."""
    if not book_format:
        return dict(BOOK_FORMATS[DEFAULT_BOOK_FORMAT])
    key = str(book_format).strip()
    if key in BOOK_FORMATS:
        return dict(BOOK_FORMATS[key])
    low = key.casefold()
    for spec in BOOK_FORMATS.values():
        if spec["key"].casefold() == low or spec["label"].casefold() == low or spec["short_label"].casefold() == low:
            return dict(spec)
    return dict(BOOK_FORMATS[DEFAULT_BOOK_FORMAT])


def compute_printable_tree_area(
    page_size: tuple[float, float],
    margin: float = 30.0,
    has_motto: bool = False,
    has_memories: bool = False,
) -> tuple[float, float]:
    """Berechnet die nutzbare Stammbaum-Fläche (avail_w, avail_h) in PDF-Punkten."""
    pw, ph = float(page_size[0]), float(page_size[1])
    header_h = (48.0 if has_motto else 38.0) + 10.0
    legend_h = 24.0
    avail_w = max(pw - 2.0 * margin, 50.0)
    full_avail_h = max(ph - 2.0 * margin - header_h - legend_h, 50.0)
    if has_memories and full_avail_h >= 150.0:
        memories_h = max(84.0, min(168.0, full_avail_h * 0.25))
        avail_h = max(full_avail_h - memories_h - 8.0, 50.0)
    else:
        avail_h = full_avail_h
    return avail_w, avail_h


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


def _approx_text_width(
    text: str,
    font_size: float,
    bold: bool = False,
    serif: bool = False,
    italic: bool = False,
) -> float:
    if not text:
        return 0.0
    if serif:
        factor = 0.50 if bold else (0.44 if italic else 0.46)
    else:
        factor = 0.51 if bold else 0.48
    return len(text) * font_size * factor


def _truncate_text(text: str, max_width: float, font_size: float) -> str:
    if not text or max_width <= 0:
        return ""
    avg_char = max(font_size * 0.52, 1.0)
    max_chars = max(3, int(max_width / avg_char))
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def _wrap_paragraph_lines(
    text: str,
    max_width: float,
    font_size: float,
    max_lines: int = 3,
) -> list[str]:
    """Bricht einen Absatz/Spruch sauber wortweise auf bis zu max_lines Zeilen um."""
    if not text or not text.strip() or max_width <= 0 or max_lines <= 0:
        return []
    avg_char = max(font_size * 0.47, 1.0)
    max_chars = max(8, int(max_width / avg_char))
    lines: list[str] = []

    raw_paragraphs = [p.strip() for p in text.strip().splitlines() if p.strip()]
    if not raw_paragraphs:
        return []

    truncated = False
    for p_idx, para in enumerate(raw_paragraphs):
        words = para.split()
        cur = ""
        for w_idx, word in enumerate(words):
            if len(word) > max_chars:
                if cur:
                    lines.append(cur)
                    cur = ""
                    if len(lines) >= max_lines:
                        truncated = True
                        break
                # Überlanges Einzelwort sauber abkürzen
                lines.append(word[: max_chars - 1] + "…")
                if len(lines) >= max_lines:
                    truncated = (w_idx < len(words) - 1) or (p_idx < len(raw_paragraphs) - 1)
                    break
                continue
            cand = f"{cur} {word}".strip() if cur else word
            if len(cand) <= max_chars:
                cur = cand
            else:
                lines.append(cur)
                cur = word
                if len(lines) >= max_lines:
                    truncated = True
                    break
        if truncated:
            break
        if cur:
            lines.append(cur)
            if len(lines) >= max_lines and p_idx < len(raw_paragraphs) - 1:
                truncated = True
                break

    if len(lines) > max_lines:
        lines = lines[:max_lines]
        truncated = True

    if truncated and lines:
        last = lines[-1].rstrip(".… ")
        if len(last) >= max_chars:
            last = last[: max(1, max_chars - 1)].rstrip()
        lines[-1] = last + "…"
    return lines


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


def _extract_year(date_text: str) -> str:
    s = (date_text or "").strip()
    if not s:
        return ""
    m = re.search(r"\b(\d{4})\b", s)
    return m.group(1) if m else s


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
    return "F"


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


def _flatten_pil_to_rgb(img):
    """Normalisiert EXIF-Ausrichtung und legt Alpha-Kanäle sauber auf warmweißem Papier ab."""
    if _PILImageOps is not None:
        try:
            img = _PILImageOps.exif_transpose(img)
        except Exception:
            pass
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in getattr(img, "info", {})):
        rgba = img.convert("RGBA")
        bg = _PILImage.new("RGB", rgba.size, (255, 253, 249))
        bg.paste(rgba, mask=rgba.split()[-1])
        return bg
    return img.convert("RGB")


def _load_photo_as_jpeg(path: str, max_px: int = 160) -> tuple[bytes, int, int] | None:
    """Lädt ein Foto als RGB-JPEG-Bytes + (Breite, Höhe) für PDF-DCTDecode."""
    if not path or not os.path.isfile(path):
        return None
    if _PILImage is not None:
        try:
            with _PILImage.open(path) as img:
                rgb = _flatten_pil_to_rgb(img)
                rgb.thumbnail((max_px, max_px), _PILImage.Resampling.LANCZOS)
                buf = io.BytesIO()
                rgb.save(buf, format="JPEG", quality=88)
                return buf.getvalue(), rgb.width, rgb.height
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


def _load_photo_cropped_jpeg(
    path: str, target_w: int = 320, target_h: int = 240
) -> tuple[bytes, int, int] | None:
    """Lädt ein Foto im exakten Seitenverhältnis (Center-Crop) für Polaroids & runde Avatare."""
    if not path or not os.path.isfile(path):
        return None
    tw = max(1, int(target_w))
    th = max(1, int(target_h))
    if _PILImage is not None and _PILImageOps is not None:
        try:
            with _PILImage.open(path) as img:
                rgb = _flatten_pil_to_rgb(img)
                fitted = _PILImageOps.fit(
                    rgb,
                    (tw, th),
                    method=_PILImage.Resampling.LANCZOS,
                    centering=(0.5, 0.5),
                )
                buf = io.BytesIO()
                fitted.save(buf, format="JPEG", quality=88)
                return buf.getvalue(), fitted.width, fitted.height
        except Exception:
            pass
    return _load_photo_as_jpeg(path, max_px=max(tw, th))


def _image_to_data_uri(path: str, max_px: int = 160) -> str | None:
    """Erzeugt einen kompakten quadratischen Base64-Data-URI für SVG-Porträts."""
    if not path or not os.path.isfile(path):
        return None
    loaded = _load_photo_cropped_jpeg(path, target_w=max_px, target_h=max_px)
    if loaded is not None:
        data, _w, _h = loaded
        encoded = base64.b64encode(data).decode("ascii")
        return f"data:image/jpeg;base64,{encoded}"
    p = Path(path)
    if p.suffix.lower() not in _IMAGE_EXTS:
        return None
    try:
        raw = p.read_bytes()
    except OSError:
        return None
    if not raw or len(raw) > 4 * 1024 * 1024:
        return None
    mime, _ = mimetypes.guess_type(str(p))
    if not mime or not mime.startswith("image/"):
        mime = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".gif": "image/gif",
            ".webp": "image/webp",
            ".bmp": "image/bmp",
        }.get(p.suffix.lower(), "image/jpeg")
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{encoded}"


# ---------------------------------------------------------------------------
# Heritage-Artwork-Assets (assets/*.png) mit sauberem Fallback & Caching
# ---------------------------------------------------------------------------

_ASSET_JPEG_CACHE: dict[tuple, tuple[bytes, int, int] | None] = {}
_ASSET_URI_CACHE: dict[tuple, str | None] = {}


def clear_heritage_asset_cache() -> None:
    """Leert den In-Memory-Cache für geladene Export-Illustrationen."""
    _ASSET_JPEG_CACHE.clear()
    _ASSET_URI_CACHE.clear()


def _resolve_asset_path(filename: str) -> Path | None:
    """Sucht eine Asset-Datei über stammbaum.asset_path bzw. PyInstaller-_MEIPASS / Repo-assets/."""
    if not filename:
        return None
    try:
        from . import asset_path as _shared_asset_path

        shared = _shared_asset_path(filename)
        if shared is not None and shared.is_file() and shared.stat().st_size > 0:
            return shared
    except Exception:
        pass
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / filename)
    pkg_root = Path(__file__).resolve().parent.parent
    candidates.append(pkg_root / "assets" / filename)
    candidates.append(Path.cwd() / "assets" / filename)
    for cand in candidates:
        try:
            if cand.is_file() and cand.stat().st_size > 0:
                return cand
        except OSError:
            continue
    return None


def _rgb_255(hex_color: str) -> tuple[int, int, int]:
    r, g, b = _hex_to_rgb(hex_color)
    return (
        max(0, min(255, int(round(r * 255)))),
        max(0, min(255, int(round(g * 255)))),
        max(0, min(255, int(round(b * 255)))),
    )


def _prepare_heritage_rgba(
    path: Path,
    max_px: int = 480,
    opacity: float = 1.0,
    flip_x: bool = False,
    flip_y: bool = False,
    tint_hex: str | None = None,
):
    """Lädt ein Heritage-PNG als RGBA, optional gespiegelt, getönt & mit Deckkraft skaliert."""
    if _PILImage is None:
        return None
    try:
        with _PILImage.open(path) as raw_img:
            img = raw_img.convert("RGBA")
    except Exception:
        return None

    if flip_x:
        img = img.transpose(_PILImage.Transpose.FLIP_LEFT_RIGHT)
    if flip_y:
        img = img.transpose(_PILImage.Transpose.FLIP_TOP_BOTTOM)

    if max_px > 0 and (img.width > max_px or img.height > max_px):
        img.thumbnail((max_px, max_px), _PILImage.Resampling.LANCZOS)

    if tint_hex:
        # Auf dunklen Themes dunkle Tusche-/Blattlinien sanft in die Ornamentfarbe einfärben
        tr, tg, tb = _rgb_255(tint_hex)
        r_ch, g_ch, b_ch, a_ch = img.split()
        tinted = _PILImage.new("RGBA", img.size, (tr, tg, tb, 255))
        tinted.putalpha(a_ch)
        img = tinted

    eff_op = max(0.0, min(1.0, float(opacity)))
    if eff_op < 0.999:
        r_ch, g_ch, b_ch, a_ch = img.split()
        a_ch = a_ch.point(lambda a: int(round(a * eff_op)))
        img = _PILImage.merge("RGBA", (r_ch, g_ch, b_ch, a_ch))

    return img


def _load_heritage_asset_jpeg(
    filename: str,
    bg_hex: str,
    max_px: int = 480,
    opacity: float = 1.0,
    flip_x: bool = False,
    flip_y: bool = False,
    tint_hex: str | None = None,
    quality: int = 86,
) -> tuple[bytes, int, int] | None:
    """Kompositiert ein Heritage-PNG nahtlos auf bg_hex und liefert (JPEG-Bytes, w, h) für PDF."""
    asset_path = _resolve_asset_path(filename)
    if asset_path is None:
        return None
    try:
        mtime = asset_path.stat().st_mtime_ns
    except OSError:
        return None

    key = (
        str(asset_path),
        mtime,
        (bg_hex or "").lower(),
        int(max_px),
        round(float(opacity), 3),
        bool(flip_x),
        bool(flip_y),
        (tint_hex or "").lower(),
        int(quality),
    )
    if key in _ASSET_JPEG_CACHE:
        return _ASSET_JPEG_CACHE[key]

    rgba = _prepare_heritage_rgba(
        asset_path,
        max_px=max_px,
        opacity=opacity,
        flip_x=flip_x,
        flip_y=flip_y,
        tint_hex=tint_hex,
    )
    if rgba is None or _PILImage is None:
        _ASSET_JPEG_CACHE[key] = None
        return None

    try:
        bg_rgb = _rgb_255(bg_hex)
        canvas = _PILImage.new("RGB", rgba.size, bg_rgb)
        canvas.paste(rgba, mask=rgba.split()[-1])
        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=quality, optimize=True)
        res = (buf.getvalue(), canvas.width, canvas.height)
    except Exception:
        res = None
    _ASSET_JPEG_CACHE[key] = res
    return res


def _load_heritage_asset_data_uri(
    filename: str,
    max_px: int = 480,
    opacity: float = 1.0,
    flip_x: bool = False,
    flip_y: bool = False,
    tint_hex: str | None = None,
) -> str | None:
    """Lädt ein Heritage-PNG als kompakten Base64-PNG-Data-URI (mit Transparenz) für SVG & HTML."""
    asset_path = _resolve_asset_path(filename)
    if asset_path is None:
        return None
    try:
        mtime = asset_path.stat().st_mtime_ns
    except OSError:
        return None

    key = (
        str(asset_path),
        mtime,
        int(max_px),
        round(float(opacity), 3),
        bool(flip_x),
        bool(flip_y),
        (tint_hex or "").lower(),
    )
    if key in _ASSET_URI_CACHE:
        return _ASSET_URI_CACHE[key]

    uri: str | None = None
    if _PILImage is not None:
        rgba = _prepare_heritage_rgba(
            asset_path,
            max_px=max_px,
            opacity=opacity,
            flip_x=flip_x,
            flip_y=flip_y,
            tint_hex=tint_hex,
        )
        if rgba is not None:
            try:
                buf = io.BytesIO()
                rgba.save(buf, format="PNG", optimize=True)
                encoded = base64.b64encode(buf.getvalue()).decode("ascii")
                uri = f"data:image/png;base64,{encoded}"
            except Exception:
                uri = None
    elif not flip_x and not flip_y and not tint_hex and opacity >= 0.99:
        try:
            raw = asset_path.read_bytes()
            if raw and len(raw) <= 2 * 1024 * 1024:
                encoded = base64.b64encode(raw).decode("ascii")
                uri = f"data:image/png;base64,{encoded}"
        except OSError:
            uri = None

    _ASSET_URI_CACHE[key] = uri
    return uri


def _asset_dimensions(filename: str) -> tuple[int, int] | None:
    """Liefert (width, height) eines Heritage-Assets für korrektes Seitenverhältnis."""
    asset_path = _resolve_asset_path(filename)
    if asset_path is None or _PILImage is None:
        return None
    try:
        with _PILImage.open(asset_path) as img:
            return img.size
    except Exception:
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

    def push_circle_clip(self, cx: float, cy: float, r: float) -> None:
        """Setzt einen kreisförmigen Bézier-Clip-Pfad (mit pop_state() wieder schließen!)."""
        if r <= 0:
            self.pages[-1]["stream"].append("q")
            return
        k = _KAPPA * r
        path = (
            f"{_fmt(cx + r)} {_fmt(cy)} m "
            f"{_fmt(cx + r)} {_fmt(cy + k)} {_fmt(cx + k)} {_fmt(cy + r)} {_fmt(cx)} {_fmt(cy + r)} c "
            f"{_fmt(cx - k)} {_fmt(cy + r)} {_fmt(cx - r)} {_fmt(cy + k)} {_fmt(cx - r)} {_fmt(cy)} c "
            f"{_fmt(cx - r)} {_fmt(cy - k)} {_fmt(cx - k)} {_fmt(cy - r)} {_fmt(cx)} {_fmt(cy - r)} c "
            f"{_fmt(cx + k)} {_fmt(cy - r)} {_fmt(cx + r)} {_fmt(cy - k)} {_fmt(cx + r)} {_fmt(cy)} c h"
        )
        self.pages[-1]["stream"].append(f"q {path} W n")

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

    def _rounded_rect_path(self, x: float, y: float, w: float, h: float, r: float) -> str:
        rad = max(0.0, min(r, w / 2.0, h / 2.0))
        if rad <= 0.05:
            return f"{_fmt(x)} {_fmt(y)} {_fmt(w)} {_fmt(h)} re"
        k = _KAPPA * rad
        x2 = x + w
        y2 = y + h
        return (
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
        path = self._rounded_rect_path(x, y, w, h, rad)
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

    def dashed_rounded_rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        r: float,
        stroke: str,
        lw: float = 0.7,
        dash: tuple[float, float] = (3, 3),
    ) -> None:
        """Zeichnet eine zarte gestrichelte Scrapbook-Innennaht."""
        if not stroke or w <= 0 or h <= 0:
            return
        sr, sg, sb = _hex_to_rgb(stroke)
        path = self._rounded_rect_path(x, y, w, h, r)
        d_on = max(0.5, float(dash[0]))
        d_off = max(0.5, float(dash[1]))
        self.pages[-1]["stream"].append(
            f"q [{_fmt(d_on)} {_fmt(d_off)}] 0 d {sr:.3f} {sg:.3f} {sb:.3f} RG "
            f"{_fmt(lw)} w {path} S Q"
        )

    def polygon(
        self,
        points: list[tuple[float, float]],
        fill: str | None = None,
        stroke: str | None = None,
        lw: float = 0.8,
    ) -> None:
        """Zeichnet ein geschlossenes Polygon (z. B. Wimpel-Fähnchen)."""
        if len(points) < 3 or (not fill and not stroke):
            return
        parts = [f"{_fmt(points[0][0])} {_fmt(points[0][1])} m"]
        for px, py in points[1:]:
            parts.append(f"{_fmt(px)} {_fmt(py)} l")
        parts.append("h")
        path = " ".join(parts)
        s = self.pages[-1]["stream"]
        if fill and stroke:
            fr, fg, fb = _hex_to_rgb(fill)
            sr, sg, sb = _hex_to_rgb(stroke)
            s.append(
                f"q 1 j {fr:.3f} {fg:.3f} {fb:.3f} rg {sr:.3f} {sg:.3f} {sb:.3f} RG "
                f"{_fmt(lw)} w {path} B Q"
            )
        elif fill:
            fr, fg, fb = _hex_to_rgb(fill)
            s.append(f"{fr:.3f} {fg:.3f} {fb:.3f} rg {path} f")
        elif stroke:
            sr, sg, sb = _hex_to_rgb(stroke)
            s.append(f"q 1 j {sr:.3f} {sg:.3f} {sb:.3f} RG {_fmt(lw)} w {path} S Q")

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
        dash: tuple[float, float] | None = None,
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
            prefix = "q " if dash else ""
            suffix = " Q" if dash else ""

        dash_cmd = f"[{_fmt(dash[0])} {_fmt(dash[1])}] 0 d " if dash else ""
        s = self.pages[-1]["stream"]
        if fill and stroke:
            fr, fg, fb = _hex_to_rgb(fill)
            sr, sg, sb = _hex_to_rgb(stroke)
            s.append(
                f"{prefix}{dash_cmd}{fr:.3f} {fg:.3f} {fb:.3f} rg {sr:.3f} {sg:.3f} {sb:.3f} RG "
                f"{_fmt(lw)} w {path} B{suffix}"
            )
        elif fill:
            fr, fg, fb = _hex_to_rgb(fill)
            s.append(f"{prefix}{fr:.3f} {fg:.3f} {fb:.3f} rg {path} f{suffix}")
        elif stroke:
            sr, sg, sb = _hex_to_rgb(stroke)
            s.append(f"{prefix}{dash_cmd}{sr:.3f} {sg:.3f} {sb:.3f} RG {_fmt(lw)} w {path} S{suffix}")

    def circle(
        self,
        cx: float,
        cy: float,
        r: float,
        fill: str | None = None,
        stroke: str | None = None,
        lw: float = 1.0,
        dash: tuple[float, float] | None = None,
    ) -> None:
        """Zeichnet einen Kreis mit 4 kubischen Bézier-Bögen."""
        self.ellipse(cx, cy, r, r, fill=fill, stroke=stroke, lw=lw, dash=dash)

    def heart(
        self,
        cx: float,
        cy: float,
        size: float,
        fill: str | None,
        stroke: str | None = None,
        lw: float = 0.55,
    ) -> None:
        """Zeichnet ein verspieltes Vektor-Herz mit kubischen Bézier-Kurven."""
        if size <= 0 or (not fill and not stroke):
            return
        h = size
        path = (
            f"{_fmt(cx)} {_fmt(cy - 0.46 * h)} m "
            f"{_fmt(cx + 0.18 * h)} {_fmt(cy - 0.34 * h)} {_fmt(cx + 0.52 * h)} {_fmt(cy - 0.10 * h)} {_fmt(cx + 0.52 * h)} {_fmt(cy + 0.14 * h)} c "
            f"{_fmt(cx + 0.52 * h)} {_fmt(cy + 0.46 * h)} {_fmt(cx + 0.14 * h)} {_fmt(cy + 0.50 * h)} {_fmt(cx)} {_fmt(cy + 0.20 * h)} c "
            f"{_fmt(cx - 0.14 * h)} {_fmt(cy + 0.50 * h)} {_fmt(cx - 0.52 * h)} {_fmt(cy + 0.46 * h)} {_fmt(cx - 0.52 * h)} {_fmt(cy + 0.14 * h)} c "
            f"{_fmt(cx - 0.52 * h)} {_fmt(cy - 0.10 * h)} {_fmt(cx - 0.18 * h)} {_fmt(cy - 0.34 * h)} {_fmt(cx)} {_fmt(cy - 0.46 * h)} c h"
        )
        s = self.pages[-1]["stream"]
        if fill and stroke:
            fr, fg, fb = _hex_to_rgb(fill)
            sr, sg, sb = _hex_to_rgb(stroke)
            s.append(f"{fr:.3f} {fg:.3f} {fb:.3f} rg {sr:.3f} {sg:.3f} {sb:.3f} RG {_fmt(lw)} w {path} B")
        elif fill:
            fr, fg, fb = _hex_to_rgb(fill)
            s.append(f"{fr:.3f} {fg:.3f} {fb:.3f} rg {path} f")
        elif stroke:
            sr, sg, sb = _hex_to_rgb(stroke)
            s.append(f"{sr:.3f} {sg:.3f} {sb:.3f} RG {_fmt(lw)} w {path} S")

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

    def _select_font(self, bold: bool = False, serif: bool = False, italic: bool = False) -> str:
        if serif:
            if bold:
                return "/F4"
            if italic:
                return "/F5"
            return "/F3"
        return "/F2" if bold else "/F1"

    def text(
        self,
        x: float,
        y: float,
        content: str,
        size: float = 10,
        color: str = "#000000",
        bold: bool = False,
        serif: bool = False,
        italic: bool = False,
    ) -> None:
        if not content:
            return
        r, g, b = _hex_to_rgb(color)
        font = self._select_font(bold=bold, serif=serif, italic=italic)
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
        serif: bool = False,
        italic: bool = False,
    ) -> None:
        clipped = _truncate_text(content, max_width, size)
        approx_w = _approx_text_width(clipped, size, bold=bold, serif=serif, italic=italic)
        self.text(
            cx - min(approx_w, max_width) / 2,
            y,
            clipped,
            size,
            color,
            bold=bold,
            serif=serif,
            italic=italic,
        )

    def text_right(
        self,
        rx: float,
        y: float,
        content: str,
        size: float = 10,
        color: str = "#000000",
        bold: bool = False,
        max_width: float = 200.0,
        serif: bool = False,
        italic: bool = False,
    ) -> None:
        clipped = _truncate_text(content, max_width, size)
        approx_w = _approx_text_width(clipped, size, bold=bold, serif=serif, italic=italic)
        self.text(
            rx - min(approx_w, max_width),
            y,
            clipped,
            size,
            color,
            bold=bold,
            serif=serif,
            italic=italic,
        )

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
        font3 = add(
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Times-Roman /Encoding /WinAnsiEncoding >>"
        )
        font4 = add(
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Times-Bold /Encoding /WinAnsiEncoding >>"
        )
        font5 = add(
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Times-Italic /Encoding /WinAnsiEncoding >>"
        )
        page_ids: list[int] = []
        pages_obj_index = add(b"<< /Type /Pages /Kids [] /Count 0 >>")  # Platzhalter
        image_obj_cache: dict[tuple[int, int, bytes], int] = {}
        for page in self.pages:
            xobjects = ""
            res_entries = []
            for img in page["images"]:
                img_key = (img["jw"], img["jh"], hashlib.sha1(img["data"]).digest())
                img_id = image_obj_cache.get(img_key)
                if img_id is None:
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
                    image_obj_cache[img_key] = img_id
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
                    + " 0 R /F3 "
                    + str(font3)
                    + " 0 R /F4 "
                    + str(font4)
                    + " 0 R /F5 "
                    + str(font5)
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

def _svg_heart(
    cx: float,
    cy: float,
    size: float,
    fill: str,
    stroke: str | None = None,
    sw: float = 0.7,
    indent: str = "    ",
) -> str:
    h = size
    d = (
        f"M {cx:.1f} {cy + 0.46 * h:.1f} "
        f"C {cx + 0.18 * h:.1f} {cy + 0.34 * h:.1f}, {cx + 0.52 * h:.1f} {cy + 0.10 * h:.1f}, {cx + 0.52 * h:.1f} {cy - 0.14 * h:.1f} "
        f"C {cx + 0.52 * h:.1f} {cy - 0.46 * h:.1f}, {cx + 0.14 * h:.1f} {cy - 0.50 * h:.1f}, {cx:.1f} {cy - 0.20 * h:.1f} "
        f"C {cx - 0.14 * h:.1f} {cy - 0.50 * h:.1f}, {cx - 0.52 * h:.1f} {cy - 0.46 * h:.1f}, {cx - 0.52 * h:.1f} {cy - 0.14 * h:.1f} "
        f"C {cx - 0.52 * h:.1f} {cy + 0.10 * h:.1f}, {cx - 0.18 * h:.1f} {cy + 0.34 * h:.1f}, {cx:.1f} {cy + 0.46 * h:.1f} Z"
    )
    st = f' stroke="{stroke}" stroke-width="{sw:.1f}"' if stroke else ""
    return f'{indent}<path d="{d}" fill="{fill}"{st} />'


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


def _draw_berry_cluster_pdf(
    pdf: PDF, cx: float, cy: float, scale: float, berry_col: str, highlight_col: str
) -> None:
    for dx, dy, r_f in ((0.0, 0.0, 2.5), (4.6, -2.4, 2.0), (-2.2, 4.4, 2.1)):
        pdf.circle(cx + dx * scale, cy + dy * scale, r_f * scale, fill=berry_col)
        pdf.circle(cx + (dx - 0.6) * scale, cy + (dy + 0.6) * scale, 0.7 * scale, fill=highlight_col)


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
    pdf.circle(cx, cy, r * 0.30, fill=center_col)


def _draw_starburst_pdf(pdf: PDF, cx: float, cy: float, r: float, color: str, halo: str) -> None:
    pdf.circle(cx, cy, r * 0.55, fill=halo)
    pdf.line(cx - r, cy, cx + r, cy, color, lw=0.8)
    pdf.line(cx, cy - r, cx, cy + r, color, lw=0.8)
    d = r * 0.58
    pdf.line(cx - d, cy - d, cx + d, cy + d, color, lw=0.55)
    pdf.line(cx - d, cy + d, cx + d, cy - d, color, lw=0.55)
    pdf.circle(cx, cy, max(1.2, r * 0.18), fill=color)


def _quad_pt(p0: tuple[float, float], p1: tuple[float, float], p2: tuple[float, float], t: float) -> tuple[float, float]:
    u = 1.0 - t
    return (
        u * u * p0[0] + 2.0 * u * t * p1[0] + t * t * p2[0],
        u * u * p0[1] + 2.0 * u * t * p1[1] + t * t * p2[1],
    )


def _draw_bunting_corner_pdf(
    pdf: PDF,
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    flag_len: float,
    colors: list[str],
    cord_col: str,
    inward_sign_x: float,
) -> None:
    c1 = (p0[0] + (p1[0] - p0[0]) * 0.66, p0[1] + (p1[1] - p0[1]) * 0.66)
    c2 = (p2[0] + (p1[0] - p2[0]) * 0.66, p2[1] + (p1[1] - p2[1]) * 0.66)
    pdf.cubic_curve(p0[0], p0[1], c1[0], c1[1], c2[0], c2[1], p2[0], p2[1], cord_col, lw=0.9)
    n_flags = 5
    for idx in range(n_flags):
        t0 = 0.08 + idx * 0.175
        t1 = t0 + 0.14
        a = _quad_pt(p0, p1, p2, t0)
        b = _quad_pt(p0, p1, p2, t1)
        mx = (a[0] + b[0]) * 0.5
        my = (a[1] + b[1]) * 0.5
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        seg_len = max(0.01, math.hypot(dx, dy))
        nx = -dy / seg_len
        ny = dx / seg_len
        # Nach innen/unten zeigen lassen
        if ny > 0:
            nx, ny = -nx, -ny
        nx = nx * 0.65 + inward_sign_x * 0.25
        ny = ny * 0.65 - 0.55
        n_norm = max(0.01, math.hypot(nx, ny))
        tip = (mx + (nx / n_norm) * flag_len, my + (ny / n_norm) * flag_len)
        col = colors[idx % len(colors)]
        pdf.polygon([a, b, tip], fill=col, stroke=cord_col, lw=0.45)


def _draw_rosette_pdf(
    pdf: PDF, cx: float, cy: float, r: float, bg: str, outer_col: str, inner_col: str, center_col: str
) -> None:
    for i in range(8):
        ang = math.radians(i * 45.0)
        px = cx + math.cos(ang) * r * 0.72
        py = cy + math.sin(ang) * r * 0.72
        pdf.circle(px, py, r * 0.36, fill=inner_col, stroke=outer_col, lw=0.45)
    pdf.circle(cx, cy, r * 0.68, fill=bg, stroke=outer_col, lw=0.8)
    pdf.circle(cx, cy, r * 0.32, fill=center_col)


def _draw_heritage_overlay_pdf(
    pdf: PDF,
    pw: float,
    ph: float,
    margin: float,
    theme: dict,
    page_bg: str,
    art: str,
) -> tuple[bool, bool]:
    """Zeichnet optionale Heritage-PNG-Illustrationen (Wasserzeichen & 4 Eck-Ornamente) ins PDF.

    Gibt (has_watermark, has_corners) zurück; bei fehlenden Assets oder art == 'minimal'
    wird (False, False) zurückgegeben und der Vektor-Fallback übernimmt nahtlos.
    """
    if art == "minimal":
        return False, False

    tokens = get_theme_tokens(theme)
    is_dark = bool(theme.get("is_dark", False))
    ornament = str(theme.get("ornament_color") or theme["accent"])
    ins = max(10.0, margin * 0.45)

    has_wm = False
    wm_op = max(0.08, min(0.18, float(tokens.get("watermark_opacity", 0.14))))
    wm_tint = ornament if is_dark else None
    wm = _load_heritage_asset_jpeg(
        "tree_watermark.png",
        page_bg,
        max_px=560,
        opacity=wm_op,
        tint_hex=wm_tint,
        quality=84,
    )
    if wm is not None:
        wm_data, wm_jw, wm_jh = wm
        wm_box = min(pw - 2 * margin, ph - 2 * margin) * 0.62
        if wm_box >= 90.0 and wm_jw > 0 and wm_jh > 0:
            aspect = wm_jw / float(wm_jh)
            if aspect >= 1.0:
                wm_w = wm_box
                wm_h = wm_box / aspect
            else:
                wm_h = wm_box
                wm_w = wm_box * aspect
            wm_x = (pw - wm_w) / 2.0
            wm_y = ph * 0.47 - wm_h / 2.0
            pdf.jpeg_bytes(wm_data, wm_jw, wm_jh, wm_x, wm_y, wm_w, wm_h)
            has_wm = True

    has_corners = False
    orn_op = max(0.32, min(0.75, float(tokens.get("ornament_opacity", 0.62))))
    orn_tint = ornament if is_dark else None
    c_size = max(34.0, min(86.0, min(pw, ph) * 0.105))
    c_pad = ins + 2.5
    corners = (
        (c_pad, ph - c_pad - c_size, False, False),                 # oben links
        (pw - c_pad - c_size, ph - c_pad - c_size, True, False),    # oben rechts
        (c_pad, c_pad, False, True),                                # unten links
        (pw - c_pad - c_size, c_pad, True, True),                   # unten rechts
    )
    for cx, cy, fx, fy in corners:
        loaded = _load_heritage_asset_jpeg(
            "corner_ornament.png",
            page_bg,
            max_px=260,
            opacity=orn_op,
            flip_x=fx,
            flip_y=fy,
            tint_hex=orn_tint,
            quality=86,
        )
        if loaded is None:
            break
        c_data, c_jw, c_jh = loaded
        pdf.jpeg_bytes(c_data, c_jw, c_jh, cx, cy, c_size, c_size)
        has_corners = True

    return has_wm, has_corners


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
    card_rad = float(theme.get("card_radius", 8.0))
    use_stitch = (art != "minimal") and (card_rad > 0.0)
    soft_1 = _blend_hex(page_bg, ornament, 0.16)
    soft_2 = _blend_hex(page_bg, theme["accent"], 0.11)
    soft_3 = _blend_hex(page_bg, line_col, 0.22)
    stitch_col = _blend_hex(page_bg, ornament, 0.38)
    tint_m = _blend_hex(page_bg, theme.get("male_bar", ornament), 0.14)
    tint_f = _blend_hex(page_bg, theme.get("female_bar", theme["accent"]), 0.14)
    s = max(0.7, min(pw, ph) / 620.0)
    ins = max(10.0, margin * 0.45)
    frame_rad = 0.0 if card_rad <= 0.0 else 12.0 * s

    has_wm, has_corners = _draw_heritage_overlay_pdf(pdf, pw, ph, margin, theme, page_bg, art)

    if art == "botanical":
        pdf.rounded_rect(ins, ins, pw - 2 * ins, ph - 2 * ins, frame_rad, stroke=soft_3, lw=1.05)
        if use_stitch:
            pdf.dashed_rounded_rect(
                ins + 4.5 * s, ins + 4.5 * s, pw - 2 * (ins + 4.5 * s), ph - 2 * (ins + 4.5 * s),
                max(0.0, frame_rad - 3.0 * s), stroke=stitch_col, lw=0.65, dash=(3.0, 3.0),
            )
        if has_wm:
            # Feine treibende Seitenblättchen ergänzen das Kupferstich-Wasserzeichen harmonisch
            leaf1 = _blend_hex(page_bg, ornament, 0.34)
            leaf2 = _blend_hex(page_bg, theme["accent"], 0.24)
            for frac, ang in ((0.28, 28), (0.50, -24), (0.72, 34)):
                pdf.ellipse(ins + 12 * s, ph * frac, 5.2 * s, 2.2 * s, fill=leaf1, angle=ang)
                pdf.ellipse(pw - ins - 12 * s, ph * (1.0 - frac), 5.2 * s, 2.2 * s, fill=leaf2, angle=-ang)
            return
        # Vektor-Fallback: Mehrschichtige Aquarell-Blätterkrone + organischer Baumstamm
        cx = pw / 2.0
        canopy_y = ph * 0.56
        pdf.ellipse(cx, canopy_y + 18 * s, pw * 0.35, ph * 0.21, fill=soft_2)
        pdf.ellipse(cx - pw * 0.19, canopy_y - 10 * s, pw * 0.21, ph * 0.15, fill=soft_1)
        pdf.ellipse(cx + pw * 0.19, canopy_y - 10 * s, pw * 0.21, ph * 0.15, fill=soft_1)
        pdf.ellipse(cx, canopy_y + ph * 0.12, pw * 0.25, ph * 0.12, fill=tint_m)
        pdf.ellipse(cx - pw * 0.10, canopy_y + ph * 0.06, pw * 0.16, ph * 0.10, fill=_blend_hex(page_bg, ornament, 0.21))
        pdf.ellipse(cx + pw * 0.10, canopy_y + ph * 0.06, pw * 0.16, ph * 0.10, fill=_blend_hex(page_bg, ornament, 0.21))

        bark = _blend_hex(page_bg, line_col, 0.26)
        base_y = ins + 24 * s
        mid_y = ph * 0.42
        pdf.cubic_curve(cx - 10 * s, base_y, cx - 5 * s, base_y + ph * 0.14, cx - 3 * s, mid_y - 12 * s, cx, mid_y, bark, lw=6.5 * s)
        pdf.cubic_curve(cx + 10 * s, base_y, cx + 5 * s, base_y + ph * 0.14, cx + 3 * s, mid_y - 12 * s, cx, mid_y, bark, lw=6.5 * s)
        # Wurzeln
        pdf.cubic_curve(cx - 6 * s, base_y + 6 * s, cx - 28 * s, base_y + 4 * s, cx - 44 * s, base_y - 2 * s, cx - 68 * s, base_y, bark, lw=2.3 * s)
        pdf.cubic_curve(cx + 6 * s, base_y + 6 * s, cx + 28 * s, base_y + 4 * s, cx + 44 * s, base_y - 2 * s, cx + 68 * s, base_y, bark, lw=2.3 * s)
        pdf.cubic_curve(cx - 4 * s, base_y + 3 * s, cx - 18 * s, base_y - 2 * s, cx - 30 * s, base_y - 4 * s, cx - 42 * s, base_y - 3 * s, bark, lw=1.4 * s)
        pdf.cubic_curve(cx + 4 * s, base_y + 3 * s, cx + 18 * s, base_y - 2 * s, cx + 30 * s, base_y - 4 * s, cx + 42 * s, base_y - 3 * s, bark, lw=1.4 * s)
        # Ausladende Äste & Zweige
        pdf.cubic_curve(cx, mid_y, cx - pw * 0.08, mid_y + ph * 0.10, cx - pw * 0.18, canopy_y, cx - pw * 0.28, canopy_y + 20 * s, bark, lw=2.4 * s)
        pdf.cubic_curve(cx, mid_y, cx + pw * 0.08, mid_y + ph * 0.10, cx + pw * 0.18, canopy_y, cx + pw * 0.28, canopy_y + 20 * s, bark, lw=2.4 * s)
        pdf.cubic_curve(cx, mid_y + 10 * s, cx - pw * 0.04, canopy_y + 10 * s, cx - pw * 0.08, canopy_y + ph * 0.10, cx - pw * 0.13, canopy_y + ph * 0.16, bark, lw=1.8 * s)
        pdf.cubic_curve(cx, mid_y + 10 * s, cx + pw * 0.04, canopy_y + 10 * s, cx + pw * 0.08, canopy_y + ph * 0.10, cx + pw * 0.13, canopy_y + ph * 0.16, bark, lw=1.8 * s)

        # Eck-Beeren & -Blätter-Cluster + treibende Blätter am Rand
        leaf1 = _blend_hex(page_bg, ornament, 0.36)
        leaf2 = _blend_hex(page_bg, theme["accent"], 0.26)
        berry = _blend_hex(page_bg, theme["accent"], 0.48)
        berry_hi = _blend_hex(page_bg, "#ffffff", 0.55)
        for bx, by, ang, bdx, bdy in (
            (ins + 24 * s, ph - ins - 24 * s, -45, 11, -11),
            (pw - ins - 24 * s, ph - ins - 24 * s, -135, -11, -11),
            (ins + 24 * s, ins + 24 * s, 45, 11, 11),
            (pw - ins - 24 * s, ins + 24 * s, 135, -11, 11),
        ):
            _draw_leaf_pair_pdf(pdf, bx, by, s * 1.05, leaf1, leaf2, bark, ang)
            _draw_berry_cluster_pdf(pdf, bx + bdx * s, by + bdy * s, s, berry, berry_hi)

        for frac, ang in ((0.28, 28), (0.48, -24), (0.68, 34)):
            pdf.ellipse(ins + 12 * s, ph * frac, 5.8 * s, 2.4 * s, fill=leaf1, angle=ang)
            pdf.ellipse(pw - ins - 12 * s, ph * (1.0 - frac), 5.8 * s, 2.4 * s, fill=leaf2, angle=-ang)
        return

    if art == "watercolor":
        if use_stitch:
            pdf.dashed_rounded_rect(
                ins + 4.0 * s, ins + 4.0 * s, pw - 2 * (ins + 4.0 * s), ph - 2 * (ins + 4.0 * s),
                max(0.0, frame_rad), stroke=stitch_col, lw=0.65, dash=(3.0, 3.0),
            )
        wash_a = _blend_hex(page_bg, theme["accent"], 0.09)
        pdf.ellipse(ins + 32 * s, ph - ins - 24 * s, 102 * s, 72 * s, fill=tint_f, angle=-18)
        pdf.ellipse(ins + 84 * s, ph - ins - 12 * s, 66 * s, 46 * s, fill=soft_1, angle=14)
        pdf.ellipse(ins + 56 * s, ph - ins - 42 * s, 42 * s, 32 * s, fill=wash_a, angle=8)
        pdf.ellipse(pw - ins - 38 * s, ph - ins - 28 * s, 92 * s, 66 * s, fill=tint_m, angle=22)
        pdf.ellipse(pw - ins - 80 * s, ph - ins - 14 * s, 58 * s, 42 * s, fill=soft_2, angle=-15)
        pdf.ellipse(ins + 40 * s, ins + 30 * s, 90 * s, 60 * s, fill=tint_m, angle=16)
        pdf.ellipse(ins + 76 * s, ins + 18 * s, 48 * s, 34 * s, fill=soft_1, angle=-12)
        pdf.ellipse(pw - ins - 36 * s, ins + 28 * s, 98 * s, 64 * s, fill=tint_f, angle=-20)
        pdf.ellipse(pw - ins - 74 * s, ins + 16 * s, 52 * s, 36 * s, fill=wash_a, angle=18)
        pdf.ellipse(ins + 12 * s, ph * 0.5, 38 * s, 88 * s, fill=soft_2)
        pdf.ellipse(pw - ins - 12 * s, ph * 0.5, 38 * s, 88 * s, fill=soft_2)

        ring_col = _blend_hex(page_bg, ornament, 0.38)
        pdf.circle(ins + 48 * s, ph - ins - 38 * s, 34 * s, stroke=ring_col, lw=0.75, dash=(2.0, 3.5))
        pdf.circle(pw - ins - 48 * s, ins + 38 * s, 32 * s, stroke=ring_col, lw=0.75, dash=(2.0, 3.5))
        pdf.circle(pw - ins - 44 * s, ph - ins - 36 * s, 22 * s, stroke=ring_col, lw=0.65, dash=(2.0, 3.5))

        sprig_col = _blend_hex(page_bg, theme["accent"], 0.38)
        _draw_leaf_pair_pdf(pdf, ins + 28 * s, ph - ins - 28 * s, s * 0.95, soft_1, tint_m, sprig_col, -42)
        _draw_leaf_pair_pdf(pdf, pw - ins - 28 * s, ins + 28 * s, s * 0.95, soft_1, tint_f, sprig_col, 138)
        # Zarte Aquarell-Funken
        _draw_starburst_pdf(pdf, ins + 72 * s, ph - ins - 52 * s, 5.2 * s, theme["accent"], soft_2)
        _draw_starburst_pdf(pdf, pw - ins - 72 * s, ins + 52 * s, 5.2 * s, theme["accent"], soft_2)
        _draw_starburst_pdf(pdf, pw - ins - 34 * s, ph - ins - 46 * s, 4.2 * s, ornament, soft_1)
        return

    if art == "floral":
        f_rad = 0.0 if card_rad <= 0.0 else 14.0 * s
        pdf.rounded_rect(ins + 4, ins + 4, pw - 2 * (ins + 4), ph - 2 * (ins + 4), f_rad, stroke=soft_3, lw=0.9)
        if use_stitch:
            pdf.dashed_rounded_rect(
                ins + 8.5, ins + 8.5, pw - 2 * (ins + 8.5), ph - 2 * (ins + 8.5),
                max(0.0, f_rad - 3.5 * s), stroke=stitch_col, lw=0.65, dash=(3.0, 3.0),
            )
        petal = _blend_hex(page_bg, theme.get("female_bar", ornament), 0.36)
        center = _blend_hex(page_bg, theme["accent"], 0.58)
        leaf = _blend_hex(page_bg, theme.get("couple_unmarried", line_col), 0.32)
        tendril_col = _blend_hex(page_bg, line_col, 0.34)
        for (bx, by) in (
            (ins + 24 * s, ph - ins - 24 * s),
            (pw - ins - 24 * s, ph - ins - 24 * s),
            (ins + 24 * s, ins + 24 * s),
            (pw - ins - 24 * s, ins + 24 * s),
        ):
            sx_d = 1.0 if bx < pw / 2 else -1.0
            sy_d = -1.0 if by > ph / 2 else 1.0
            # Rankende Eck-Spiralen mit Knospen
            pdf.cubic_curve(
                bx + sx_d * 8 * s, by,
                bx + sx_d * 28 * s, by + sy_d * 8 * s,
                bx + sx_d * 42 * s, by - sy_d * 4 * s,
                bx + sx_d * 56 * s, by + sy_d * 4 * s,
                tendril_col, lw=0.75 * s,
            )
            pdf.circle(bx + sx_d * 56 * s, by + sy_d * 4 * s, 2.3 * s, fill=petal)
            pdf.cubic_curve(
                bx, by + sy_d * 8 * s,
                bx - sx_d * 6 * s, by + sy_d * 28 * s,
                bx + sx_d * 6 * s, by + sy_d * 42 * s,
                bx + sx_d * 2 * s, by + sy_d * 54 * s,
                tendril_col, lw=0.75 * s,
            )
            pdf.circle(bx + sx_d * 2 * s, by + sy_d * 54 * s, 2.2 * s, fill=soft_1)
            _draw_blossom_pdf(pdf, bx, by, 13.5 * s, petal, center, leaf)
            _draw_blossom_pdf(pdf, bx + sx_d * 20 * s, by + sy_d * 13 * s, 8.8 * s, soft_1, center, leaf)
            _draw_blossom_pdf(pdf, bx + sx_d * 10 * s, by + sy_d * 24 * s, 6.2 * s, tint_f, center, leaf)
        for frac, ang in ((0.28, 28), (0.48, -22), (0.68, 35), (0.82, -30)):
            pdf.ellipse(ins + 13 * s, ph * frac, 5.5 * s, 2.6 * s, fill=petal, angle=ang)
            pdf.ellipse(pw - ins - 13 * s, ph * (1.0 - frac), 5.5 * s, 2.6 * s, fill=petal, angle=-ang)
        return

    if art == "celestial":
        gold = ornament
        soft_gold = _blend_hex(page_bg, gold, 0.38)
        halo = _blend_hex(page_bg, gold, 0.16)
        nebula1 = _blend_hex(page_bg, gold, 0.08)
        nebula2 = _blend_hex(page_bg, theme["accent"], 0.07)
        pdf.ellipse(pw * 0.22, ph * 0.78, 86 * s, 44 * s, fill=nebula1, angle=18)
        pdf.ellipse(pw * 0.78, ph * 0.22, 92 * s, 48 * s, fill=nebula2, angle=-20)
        c_rad = 0.0 if card_rad <= 0.0 else 8.0 * s
        pdf.rounded_rect(ins, ins, pw - 2 * ins, ph - 2 * ins, c_rad, stroke=soft_gold, lw=1.0)
        pdf.rounded_rect(ins + 4, ins + 4, pw - 2 * (ins + 4), ph - 2 * (ins + 4), max(0.0, c_rad - 2.0), stroke=halo, lw=0.5)
        if use_stitch:
            pdf.dashed_rounded_rect(
                ins + 8.5, ins + 8.5, pw - 2 * (ins + 8.5), ph - 2 * (ins + 8.5),
                max(0.0, c_rad - 4.0), stroke=soft_gold, lw=0.55, dash=(2.5, 3.5),
            )
        # Goldener Halbmond (zwei versetzte Kreise) oben links
        moon_cx = ins + 34 * s
        moon_cy = ph - ins - 32 * s
        pdf.circle(moon_cx, moon_cy, 15 * s, fill=nebula1)
        pdf.circle(moon_cx, moon_cy, 10.5 * s, fill=gold)
        pdf.circle(moon_cx + 4.3 * s, moon_cy + 2.5 * s, 8.8 * s, fill=page_bg)

        for (sx, sy, sr) in (
            (pw - ins - 20 * s, ph - ins - 20 * s, 10.0 * s),
            (ins + 18 * s, ins + 18 * s, 9.5 * s),
            (pw - ins - 18 * s, ins + 18 * s, 9.5 * s),
            (ins + 56 * s, ph - ins - 18 * s, 6.0 * s),
        ):
            _draw_starburst_pdf(pdf, sx, sy, sr, gold, halo)
        constellations = [
            [(ins + 74 * s, ph - ins - 16 * s), (ins + 106 * s, ph - ins - 24 * s), (ins + 136 * s, ph - ins - 14 * s)],
            [(pw - ins - 36 * s, ph - ins - 14 * s), (pw - ins - 68 * s, ph - ins - 22 * s), (pw - ins - 102 * s, ph - ins - 12 * s)],
            [(ins + 12 * s, ph * 0.34), (ins + 18 * s, ph * 0.48), (ins + 11 * s, ph * 0.64)],
            [(pw - ins - 12 * s, ph * 0.36), (pw - ins - 18 * s, ph * 0.52), (pw - ins - 11 * s, ph * 0.66)],
        ]
        for pts in constellations:
            for i in range(len(pts) - 1):
                pdf.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], soft_gold, lw=0.45)
            for px, py in pts:
                pdf.circle(px, py, 3.4 * s, fill=halo)
                pdf.circle(px, py, 1.9 * s, fill=gold)
        return

    if art == "festlich":
        rnd = random.Random(zlib.crc32(monogram.encode("utf-8")) if monogram else 7)
        pdf.rounded_rect(ins, ins, pw - 2 * ins, ph - 2 * ins, frame_rad, stroke=soft_3, lw=1.0)
        pdf.rounded_rect(ins + 4, ins + 4, pw - 2 * (ins + 4), ph - 2 * (ins + 4), max(0.0, frame_rad + 2 * s if frame_rad else 0.0), stroke=soft_1, lw=0.6)
        if use_stitch:
            pdf.dashed_rounded_rect(
                ins + 8, ins + 8, pw - 2 * (ins + 8), ph - 2 * (ins + 8),
                max(0.0, frame_rad), stroke=stitch_col, lw=0.6, dash=(3.0, 3.0),
            )
        bunting_cols = [
            tint_f,
            tint_m,
            _blend_hex(page_bg, theme["accent"], 0.40),
            _blend_hex(page_bg, ornament, 0.46),
            soft_2,
        ]
        cord_col = _blend_hex(page_bg, line_col, 0.45)
        # Verspielte Wimpelkette in den oberen Ecken
        _draw_bunting_corner_pdf(
            pdf,
            (ins + 3 * s, ph - ins - 50 * s),
            (ins + 30 * s, ph - ins - 18 * s),
            (ins + 94 * s, ph - ins - 3 * s),
            9.5 * s,
            bunting_cols,
            cord_col,
            inward_sign_x=1.0,
        )
        _draw_bunting_corner_pdf(
            pdf,
            (pw - ins - 3 * s, ph - ins - 50 * s),
            (pw - ins - 30 * s, ph - ins - 18 * s),
            (pw - ins - 94 * s, ph - ins - 3 * s),
            9.5 * s,
            bunting_cols[::-1],
            cord_col,
            inward_sign_x=-1.0,
        )
        confetti_cols = [
            soft_2,
            tint_m,
            tint_f,
            _blend_hex(page_bg, ornament, 0.42),
            _blend_hex(page_bg, theme["accent"], 0.32),
        ]
        edge_zone = min(pw, ph) * 0.16
        n = int(34 + min(pw, ph) / 32.0)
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
            _draw_starburst_pdf(pdf, sx, sy, 8.8 * s, theme["accent"], soft_2)
        for fx in (pw * 0.25, pw * 0.75):
            pdf.circle(fx, ins + 7 * s, 2.2 * s, fill=soft_2)
            pdf.circle(fx, ph - ins - 7 * s, 2.2 * s, fill=soft_2)
        return

    if art == "minimal":
        pdf.rect(ins, ins, pw - 2 * ins, ph - 2 * ins, stroke=soft_3, lw=0.8)
        pdf.rect(ins, ph - ins - 4.0, pw - 2 * ins, 4.0, fill=ornament)
        pdf.rect(ins, ins, pw - 2 * ins, 2.2, fill=ornament)
        dot_col = _blend_hex(page_bg, theme["accent"], 0.45)
        for (dx, dy) in (
            (ins + 7.0, ph - ins - 10.0),
            (pw - ins - 7.0, ph - ins - 10.0),
            (ins + 7.0, ins + 8.0),
            (pw - ins - 7.0, ins + 8.0),
        ):
            pdf.circle(dx, dy, 1.5, fill=dot_col)
        return

    # "vintage" (Standard)
    border_outer = _blend_hex(page_bg, line_col, 0.55)
    border_inner = _blend_hex(page_bg, ornament, 0.50)
    pdf.rect(ins, ins, pw - 2 * ins, ph - 2 * ins, stroke=border_outer, lw=1.4)
    pdf.rect(ins + 4.5, ins + 4.5, pw - 2 * (ins + 4.5), ph - 2 * (ins + 4.5), stroke=border_inner, lw=0.6)
    if use_stitch:
        pdf.dashed_rounded_rect(
            ins + 8.5, ins + 8.5, pw - 2 * (ins + 8.5), ph - 2 * (ins + 8.5),
            0.0, stroke=stitch_col, lw=0.55, dash=(3.0, 3.0),
        )
    # Muschel-Eckrosetten & Zierschnörkel
    mr = 7.5 * s
    for (mx, my) in (
        (ins + 4.5, ph - ins - 4.5),
        (pw - ins - 4.5, ph - ins - 4.5),
        (ins + 4.5, ins + 4.5),
        (pw - ins - 4.5, ins + 4.5),
    ):
        sx_d = 1.0 if mx < pw / 2 else -1.0
        sy_d = -1.0 if my > ph / 2 else 1.0
        pdf.cubic_curve(
            mx + sx_d * mr, my,
            mx + sx_d * (mr + 14 * s), my + sy_d * 7 * s,
            mx + sx_d * (mr + 20 * s), my - sy_d * 4 * s,
            mx + sx_d * (mr + 28 * s), my + sy_d * 2 * s,
            border_inner, lw=0.75 * s,
        )
        pdf.cubic_curve(
            mx, my + sy_d * mr,
            mx + sx_d * 7 * s, my + sy_d * (mr + 14 * s),
            mx - sx_d * 4 * s, my + sy_d * (mr + 20 * s),
            mx + sx_d * 2 * s, my + sy_d * (mr + 28 * s),
            border_inner, lw=0.75 * s,
        )
        _draw_rosette_pdf(pdf, mx, my, mr, page_bg, border_outer, soft_1, ornament)
    # Wachssiegel-Monogramm-Medaillon unten rechts
    if monogram:
        cx_c = pw - ins - 28 * s
        cy_c = ins + 26 * s
        seal_bg = _blend_hex(page_bg, theme["accent"], 0.22)
        for i in range(10):
            ang = math.radians(i * 36.0)
            pdf.circle(cx_c + math.cos(ang) * 12.2 * s, cy_c + math.sin(ang) * 12.2 * s, 2.8 * s, fill=seal_bg)
        pdf.circle(cx_c, cy_c, 12.2 * s, fill=seal_bg, stroke=border_inner, lw=0.8)
        pdf.circle(cx_c, cy_c, 9.5 * s, stroke=border_outer, lw=0.5)
        pdf.text_centered(cx_c, cy_c - 3.5 * s, monogram, 9.5 * s, border_outer, bold=True, serif=True, max_width=18 * s)


def _heritage_overlay_svg(
    w: float,
    h: float,
    ins: float,
    theme: dict,
    art: str,
) -> tuple[list[str], bool, bool]:
    """Erzeugt optionale eingebettete Heritage-PNG-Akzente (Wasserzeichen & 4 Eck-Ornamente) für SVG."""
    if art == "minimal":
        return [], False, False

    tokens = get_theme_tokens(theme)
    is_dark = bool(theme.get("is_dark", False))
    ornament = str(theme.get("ornament_color") or theme["accent"])
    elems: list[str] = []
    has_wm = False
    has_corners = False

    wm_op = max(0.08, min(0.18, float(tokens.get("watermark_opacity", 0.14))))
    wm_tint = ornament if is_dark else None
    wm_uri = _load_heritage_asset_data_uri("tree_watermark.png", max_px=520, opacity=1.0, tint_hex=wm_tint)
    if wm_uri:
        wm_box = min(w - 2 * ins, h - 2 * ins) * 0.58
        if wm_box >= 100.0:
            wm_x = (w - wm_box) / 2.0
            wm_y = h * 0.53 - wm_box / 2.0
            elems.append(
                f'    <image x="{wm_x:.1f}" y="{wm_y:.1f}" width="{wm_box:.1f}" height="{wm_box:.1f}" '
                f'href="{wm_uri}" preserveAspectRatio="xMidYMid meet" opacity="{wm_op:.2f}" />'
            )
            has_wm = True

    orn_op = max(0.32, min(0.75, float(tokens.get("ornament_opacity", 0.62))))
    orn_tint = ornament if is_dark else None
    corner_uri = _load_heritage_asset_data_uri("corner_ornament.png", max_px=240, opacity=1.0, tint_hex=orn_tint)
    if corner_uri:
        c = max(42.0, min(108.0, min(w, h) * 0.115))
        pad = ins + 3.0
        elems.append("    <defs>")
        elems.append(
            f'      <image id="heritage-corner-ornament" width="{c:.1f}" height="{c:.1f}" '
            f'href="{corner_uri}" preserveAspectRatio="xMidYMid meet" />'
        )
        elems.append("    </defs>")
        elems.append(f'    <use href="#heritage-corner-ornament" x="{pad:.1f}" y="{pad:.1f}" opacity="{orn_op:.2f}" />')
        elems.append(
            f'    <use href="#heritage-corner-ornament" transform="translate({w - pad:.1f}, {pad:.1f}) scale(-1, 1)" opacity="{orn_op:.2f}" />'
        )
        elems.append(
            f'    <use href="#heritage-corner-ornament" transform="translate({pad:.1f}, {h - pad:.1f}) scale(1, -1)" opacity="{orn_op:.2f}" />'
        )
        elems.append(
            f'    <use href="#heritage-corner-ornament" transform="translate({w - pad:.1f}, {h - pad:.1f}) scale(-1, -1)" opacity="{orn_op:.2f}" />'
        )
        has_corners = True

    return elems, has_wm, has_corners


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
    card_rad = float(theme.get("card_radius", 8.0))
    use_stitch = (art != "minimal") and (card_rad > 0.0)
    soft_1 = _blend_hex(fill_bg, ornament, 0.16)
    soft_2 = _blend_hex(fill_bg, theme["accent"], 0.11)
    soft_3 = _blend_hex(fill_bg, line_col, 0.22)
    stitch_col = _blend_hex(fill_bg, ornament, 0.38)
    tint_m = _blend_hex(fill_bg, theme.get("male_bar", ornament), 0.14)
    tint_f = _blend_hex(fill_bg, theme.get("female_bar", theme["accent"]), 0.14)
    s = max(0.75, min(w, h) / 680.0)
    ins = 12.0
    frame_rad = 0.0 if card_rad <= 0.0 else 12.0 * s
    out: list[str] = ['  <g class="poster-artwork">']

    heritage_elems, has_wm, has_corners = _heritage_overlay_svg(w, h, ins, theme, art)
    out.extend(heritage_elems)

    def _svg_starburst(cx_s: float, cy_s: float, r_s: float, col: str, halo_c: str) -> None:
        d_s = r_s * 0.58
        out.append(f'    <circle cx="{cx_s:.1f}" cy="{cy_s:.1f}" r="{r_s * 0.55:.1f}" fill="{halo_c}" />')
        out.append(f'    <line x1="{cx_s - r_s:.1f}" y1="{cy_s:.1f}" x2="{cx_s + r_s:.1f}" y2="{cy_s:.1f}" stroke="{col}" stroke-width="1.0" stroke-linecap="round" />')
        out.append(f'    <line x1="{cx_s:.1f}" y1="{cy_s - r_s:.1f}" x2="{cx_s:.1f}" y2="{cy_s + r_s:.1f}" stroke="{col}" stroke-width="1.0" stroke-linecap="round" />')
        out.append(f'    <line x1="{cx_s - d_s:.1f}" y1="{cy_s - d_s:.1f}" x2="{cx_s + d_s:.1f}" y2="{cy_s + d_s:.1f}" stroke="{col}" stroke-width="0.65" stroke-linecap="round" />')
        out.append(f'    <line x1="{cx_s - d_s:.1f}" y1="{cy_s + d_s:.1f}" x2="{cx_s + d_s:.1f}" y2="{cy_s - d_s:.1f}" stroke="{col}" stroke-width="0.65" stroke-linecap="round" />')
        out.append(f'    <circle cx="{cx_s:.1f}" cy="{cy_s:.1f}" r="{max(1.4, r_s * 0.19):.1f}" fill="{col}" />')

    if art == "botanical":
        out.append(
            f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="{h - 2 * ins:.1f}" '
            f'rx="{frame_rad:.1f}" fill="none" stroke="{soft_3}" stroke-width="1.2" />'
        )
        if use_stitch:
            out.append(
                f'    <rect x="{ins + 5 * s:.1f}" y="{ins + 5 * s:.1f}" width="{w - 2 * (ins + 5 * s):.1f}" height="{h - 2 * (ins + 5 * s):.1f}" '
                f'rx="{max(0.0, frame_rad - 3 * s):.1f}" fill="none" stroke="{stitch_col}" stroke-width="0.8" stroke-dasharray="3.5,3.5" />'
            )
        if has_wm:
            leaf1 = _blend_hex(fill_bg, ornament, 0.34)
            leaf2 = _blend_hex(fill_bg, theme["accent"], 0.24)
            for frac, ang in ((0.28, 28), (0.50, -24), (0.72, 34)):
                out.append(f'    <ellipse cx="{ins + 12 * s:.1f}" cy="{h * frac:.1f}" rx="{5.2 * s:.1f}" ry="{2.2 * s:.1f}" fill="{leaf1}" transform="rotate({ang} {ins + 12 * s:.1f} {h * frac:.1f})" />')
                out.append(f'    <ellipse cx="{w - ins - 12 * s:.1f}" cy="{h * (1.0 - frac):.1f}" rx="{5.2 * s:.1f}" ry="{2.2 * s:.1f}" fill="{leaf2}" transform="rotate({-ang} {w - ins - 12 * s:.1f} {h * (1.0 - frac):.1f})" />')
            out.append("  </g>")
            return out
        cx = w / 2.0
        canopy_y = h * 0.44
        out.append(f'    <ellipse cx="{cx:.1f}" cy="{canopy_y - 16 * s:.1f}" rx="{w * 0.35:.1f}" ry="{h * 0.21:.1f}" fill="{soft_2}" />')
        out.append(f'    <ellipse cx="{cx - w * 0.19:.1f}" cy="{canopy_y + 10 * s:.1f}" rx="{w * 0.21:.1f}" ry="{h * 0.15:.1f}" fill="{soft_1}" />')
        out.append(f'    <ellipse cx="{cx + w * 0.19:.1f}" cy="{canopy_y + 10 * s:.1f}" rx="{w * 0.21:.1f}" ry="{h * 0.15:.1f}" fill="{soft_1}" />')
        out.append(f'    <ellipse cx="{cx:.1f}" cy="{canopy_y - h * 0.12:.1f}" rx="{w * 0.24:.1f}" ry="{h * 0.11:.1f}" fill="{tint_m}" />')
        bark = _blend_hex(fill_bg, line_col, 0.26)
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
            f'    <path d="M {cx - 6 * s:.1f} {base_y - 6 * s:.1f} C {cx - 28 * s:.1f} {base_y - 4 * s:.1f}, '
            f'{cx - 44 * s:.1f} {base_y + 2 * s:.1f}, {cx - 66 * s:.1f} {base_y:.1f}" fill="none" stroke="{bark}" stroke-width="{2.2 * s:.1f}" stroke-linecap="round" />'
        )
        out.append(
            f'    <path d="M {cx + 6 * s:.1f} {base_y - 6 * s:.1f} C {cx + 28 * s:.1f} {base_y - 4 * s:.1f}, '
            f'{cx + 44 * s:.1f} {base_y + 2 * s:.1f}, {cx + 66 * s:.1f} {base_y:.1f}" fill="none" stroke="{bark}" stroke-width="{2.2 * s:.1f}" stroke-linecap="round" />'
        )
        out.append(
            f'    <path d="M {cx:.1f} {mid_y:.1f} C {cx - w * 0.08:.1f} {mid_y - h * 0.10:.1f}, '
            f'{cx - w * 0.18:.1f} {canopy_y:.1f}, {cx - w * 0.28:.1f} {canopy_y - 18 * s:.1f}" fill="none" stroke="{bark}" stroke-width="{2.5 * s:.1f}" stroke-linecap="round" />'
        )
        out.append(
            f'    <path d="M {cx:.1f} {mid_y:.1f} C {cx + w * 0.08:.1f} {mid_y - h * 0.10:.1f}, '
            f'{cx + w * 0.18:.1f} {canopy_y:.1f}, {cx + w * 0.28:.1f} {canopy_y - 18 * s:.1f}" fill="none" stroke="{bark}" stroke-width="{2.5 * s:.1f}" stroke-linecap="round" />'
        )
        leaf1 = _blend_hex(fill_bg, ornament, 0.36)
        leaf2 = _blend_hex(fill_bg, theme["accent"], 0.26)
        berry = _blend_hex(fill_bg, theme["accent"], 0.48)
        for (lx, ly, rot, bdx, bdy) in (
            (ins + 24 * s, ins + 24 * s, 35, 11, 11),
            (w - ins - 24 * s, ins + 24 * s, -35, -11, 11),
            (ins + 24 * s, h - ins - 24 * s, -35, 11, -11),
            (w - ins - 24 * s, h - ins - 24 * s, 35, -11, -11),
        ):
            out.append(f'    <ellipse cx="{lx:.1f}" cy="{ly:.1f}" rx="{11 * s:.1f}" ry="{4.5 * s:.1f}" fill="{leaf1}" transform="rotate({rot} {lx:.1f} {ly:.1f})" />')
            out.append(f'    <ellipse cx="{lx + bdx * 0.4:.1f}" cy="{ly - bdy * 0.3:.1f}" rx="{9 * s:.1f}" ry="{3.8 * s:.1f}" fill="{leaf2}" transform="rotate({-rot} {lx:.1f} {ly:.1f})" />')
            out.append(f'    <circle cx="{lx + bdx * s:.1f}" cy="{ly + bdy * s:.1f}" r="{2.5 * s:.1f}" fill="{berry}" />')
            out.append(f'    <circle cx="{lx + (bdx + 4.5) * s:.1f}" cy="{ly + (bdy - 2.0) * s:.1f}" r="{2.0 * s:.1f}" fill="{berry}" />')
        for frac, ang in ((0.28, 28), (0.50, -24), (0.72, 34)):
            out.append(f'    <ellipse cx="{ins + 12 * s:.1f}" cy="{h * frac:.1f}" rx="{5.8 * s:.1f}" ry="{2.4 * s:.1f}" fill="{leaf1}" transform="rotate({ang} {ins + 12 * s:.1f} {h * frac:.1f})" />')
            out.append(f'    <ellipse cx="{w - ins - 12 * s:.1f}" cy="{h * (1.0 - frac):.1f}" rx="{5.8 * s:.1f}" ry="{2.4 * s:.1f}" fill="{leaf2}" transform="rotate({-ang} {w - ins - 12 * s:.1f} {h * (1.0 - frac):.1f})" />')
    elif art == "watercolor":
        if use_stitch:
            out.append(
                f'    <rect x="{ins + 4 * s:.1f}" y="{ins + 4 * s:.1f}" width="{w - 2 * (ins + 4 * s):.1f}" height="{h - 2 * (ins + 4 * s):.1f}" '
                f'rx="{frame_rad:.1f}" fill="none" stroke="{stitch_col}" stroke-width="0.8" stroke-dasharray="3.5,3.5" />'
            )
        wash_a = _blend_hex(fill_bg, theme["accent"], 0.09)
        out.append(f'    <ellipse cx="{ins + 36 * s:.1f}" cy="{ins + 26 * s:.1f}" rx="{102 * s:.1f}" ry="{70 * s:.1f}" fill="{tint_f}" />')
        out.append(f'    <ellipse cx="{ins + 82 * s:.1f}" cy="{ins + 16 * s:.1f}" rx="{62 * s:.1f}" ry="{44 * s:.1f}" fill="{soft_1}" />')
        out.append(f'    <ellipse cx="{w - ins - 38 * s:.1f}" cy="{ins + 28 * s:.1f}" rx="{92 * s:.1f}" ry="{66 * s:.1f}" fill="{tint_m}" />')
        out.append(f'    <ellipse cx="{ins + 40 * s:.1f}" cy="{h - ins - 30 * s:.1f}" rx="{90 * s:.1f}" ry="{60 * s:.1f}" fill="{tint_m}" />')
        out.append(f'    <ellipse cx="{w - ins - 38 * s:.1f}" cy="{h - ins - 28 * s:.1f}" rx="{98 * s:.1f}" ry="{64 * s:.1f}" fill="{tint_f}" />')
        out.append(f'    <ellipse cx="{w - ins - 74 * s:.1f}" cy="{h - ins - 18 * s:.1f}" rx="{54 * s:.1f}" ry="{36 * s:.1f}" fill="{wash_a}" />')
        ring_col = _blend_hex(fill_bg, ornament, 0.38)
        out.append(f'    <circle cx="{ins + 52 * s:.1f}" cy="{ins + 42 * s:.1f}" r="{32 * s:.1f}" fill="none" stroke="{ring_col}" stroke-width="0.9" stroke-dasharray="2,4" />')
        out.append(f'    <circle cx="{w - ins - 52 * s:.1f}" cy="{h - ins - 42 * s:.1f}" r="{30 * s:.1f}" fill="none" stroke="{ring_col}" stroke-width="0.9" stroke-dasharray="2,4" />')
        _svg_starburst(ins + 72 * s, ins + 52 * s, 5.2 * s, theme["accent"], soft_2)
        _svg_starburst(w - ins - 72 * s, h - ins - 52 * s, 5.2 * s, theme["accent"], soft_2)
    elif art == "floral":
        f_rad = 0.0 if card_rad <= 0.0 else 14.0 * s
        out.append(
            f'    <rect x="{ins + 4:.1f}" y="{ins + 4:.1f}" width="{w - 2 * (ins + 4):.1f}" height="{h - 2 * (ins + 4):.1f}" '
            f'rx="{f_rad:.1f}" fill="none" stroke="{soft_3}" stroke-width="1.0" />'
        )
        if use_stitch:
            out.append(
                f'    <rect x="{ins + 8.5:.1f}" y="{ins + 8.5:.1f}" width="{w - 2 * (ins + 8.5):.1f}" height="{h - 2 * (ins + 8.5):.1f}" '
                f'rx="{max(0.0, f_rad - 3.5 * s):.1f}" fill="none" stroke="{stitch_col}" stroke-width="0.8" stroke-dasharray="3.5,3.5" />'
            )
        petal = _blend_hex(fill_bg, theme.get("female_bar", ornament), 0.36)
        center = _blend_hex(fill_bg, theme["accent"], 0.58)
        leaf = _blend_hex(fill_bg, theme.get("couple_unmarried", line_col), 0.32)
        tendril_col = _blend_hex(fill_bg, line_col, 0.34)
        for (bx, by) in (
            (ins + 26 * s, ins + 26 * s),
            (w - ins - 26 * s, ins + 26 * s),
            (ins + 26 * s, h - ins - 26 * s),
            (w - ins - 26 * s, h - ins - 26 * s),
        ):
            sx_d = 1.0 if bx < w / 2 else -1.0
            sy_d = 1.0 if by < h / 2 else -1.0
            out.append(
                f'    <path d="M {bx + sx_d * 8 * s:.1f} {by:.1f} C {bx + sx_d * 28 * s:.1f} {by + sy_d * 8 * s:.1f}, '
                f'{bx + sx_d * 42 * s:.1f} {by - sy_d * 4 * s:.1f}, {bx + sx_d * 56 * s:.1f} {by + sy_d * 4 * s:.1f}" '
                f'fill="none" stroke="{tendril_col}" stroke-width="0.9" stroke-linecap="round" />'
            )
            out.append(f'    <circle cx="{bx + sx_d * 56 * s:.1f}" cy="{by + sy_d * 4 * s:.1f}" r="{2.4 * s:.1f}" fill="{petal}" />')
            for sub_x, sub_y, r in ((bx, by, 13.0 * s), (bx + sx_d * 20 * s, by + sy_d * 13 * s, 8.5 * s)):
                out.append(f'    <ellipse cx="{sub_x - r * 1.1:.1f}" cy="{sub_y + r * 0.3:.1f}" rx="{r * 0.8:.1f}" ry="{r * 0.34:.1f}" fill="{leaf}" />')
                for i in range(5):
                    ang = i * 72.0 + 18.0
                    rad = math.radians(ang)
                    px = sub_x + math.cos(rad) * r * 0.72
                    py = sub_y + math.sin(rad) * r * 0.72
                    out.append(f'    <ellipse cx="{px:.1f}" cy="{py:.1f}" rx="{r * 0.62:.1f}" ry="{r * 0.38:.1f}" fill="{petal}" transform="rotate({ang:.0f} {px:.1f} {py:.1f})" />')
                out.append(f'    <circle cx="{sub_x:.1f}" cy="{sub_y:.1f}" r="{r * 0.28:.1f}" fill="{center}" />')
        for frac, ang in ((0.30, 28), (0.52, -22), (0.72, 35)):
            out.append(f'    <ellipse cx="{ins + 13 * s:.1f}" cy="{h * frac:.1f}" rx="{5.5 * s:.1f}" ry="{2.6 * s:.1f}" fill="{petal}" transform="rotate({ang} {ins + 13 * s:.1f} {h * frac:.1f})" />')
            out.append(f'    <ellipse cx="{w - ins - 13 * s:.1f}" cy="{h * (1.0 - frac):.1f}" rx="{5.5 * s:.1f}" ry="{2.6 * s:.1f}" fill="{petal}" transform="rotate({-ang} {w - ins - 13 * s:.1f} {h * (1.0 - frac):.1f})" />')
    elif art == "celestial":
        gold = ornament
        soft_gold = _blend_hex(fill_bg, gold, 0.38)
        halo = _blend_hex(fill_bg, gold, 0.16)
        nebula1 = _blend_hex(fill_bg, gold, 0.08)
        nebula2 = _blend_hex(fill_bg, theme["accent"], 0.07)
        c_rad = 0.0 if card_rad <= 0.0 else 8.0 * s
        out.append(f'    <ellipse cx="{w * 0.22:.1f}" cy="{h * 0.22:.1f}" rx="{86 * s:.1f}" ry="{44 * s:.1f}" fill="{nebula1}" />')
        out.append(f'    <ellipse cx="{w * 0.78:.1f}" cy="{h * 0.78:.1f}" rx="{92 * s:.1f}" ry="{48 * s:.1f}" fill="{nebula2}" />')
        out.append(f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="{h - 2 * ins:.1f}" rx="{c_rad:.1f}" fill="none" stroke="{soft_gold}" stroke-width="1.1" />')
        if use_stitch:
            out.append(
                f'    <rect x="{ins + 8.5:.1f}" y="{ins + 8.5:.1f}" width="{w - 2 * (ins + 8.5):.1f}" height="{h - 2 * (ins + 8.5):.1f}" '
                f'rx="{max(0.0, c_rad - 4):.1f}" fill="none" stroke="{soft_gold}" stroke-width="0.7" stroke-dasharray="2.5,3.5" />'
            )
        # Goldener Halbmond oben links
        moon_cx = ins + 34 * s
        moon_cy = ins + 32 * s
        out.append(f'    <circle cx="{moon_cx:.1f}" cy="{moon_cy:.1f}" r="{15 * s:.1f}" fill="{nebula1}" />')
        out.append(f'    <circle cx="{moon_cx:.1f}" cy="{moon_cy:.1f}" r="{10.5 * s:.1f}" fill="{gold}" />')
        out.append(f'    <circle cx="{moon_cx + 4.3 * s:.1f}" cy="{moon_cy - 2.5 * s:.1f}" r="{8.8 * s:.1f}" fill="{fill_bg}" />')
        for (sx, sy, sr) in (
            (w - ins - 20 * s, ins + 20 * s, 9.5 * s),
            (ins + 18 * s, h - ins - 18 * s, 9.0 * s),
            (w - ins - 18 * s, h - ins - 18 * s, 9.0 * s),
            (ins + 56 * s, ins + 18 * s, 5.8 * s),
        ):
            _svg_starburst(sx, sy, sr, gold, halo)
        constellations = [
            [(ins + 74 * s, ins + 16 * s), (ins + 106 * s, ins + 24 * s), (ins + 136 * s, ins + 14 * s)],
            [(w - ins - 36 * s, ins + 14 * s), (w - ins - 68 * s, ins + 22 * s), (w - ins - 102 * s, ins + 12 * s)],
            [(ins + 12 * s, h * 0.36), (ins + 18 * s, h * 0.50), (ins + 11 * s, h * 0.64)],
            [(w - ins - 12 * s, h * 0.36), (w - ins - 18 * s, h * 0.52), (w - ins - 11 * s, h * 0.66)],
        ]
        for pts in constellations:
            for i in range(len(pts) - 1):
                out.append(f'    <line x1="{pts[i][0]:.1f}" y1="{pts[i][1]:.1f}" x2="{pts[i + 1][0]:.1f}" y2="{pts[i + 1][1]:.1f}" stroke="{soft_gold}" stroke-width="0.6" />')
            for px, py in pts:
                out.append(f'    <circle cx="{px:.1f}" cy="{py:.1f}" r="{3.4 * s:.1f}" fill="{halo}" />')
                out.append(f'    <circle cx="{px:.1f}" cy="{py:.1f}" r="{1.9 * s:.1f}" fill="{gold}" />')
    elif art == "festlich":
        rnd = random.Random(zlib.crc32(monogram.encode("utf-8")) if monogram else 7)
        out.append(
            f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="{h - 2 * ins:.1f}" '
            f'rx="{frame_rad:.1f}" fill="none" stroke="{soft_3}" stroke-width="1.1" />'
        )
        out.append(
            f'    <rect x="{ins + 4:.1f}" y="{ins + 4:.1f}" width="{w - 2 * (ins + 4):.1f}" height="{h - 2 * (ins + 4):.1f}" '
            f'rx="{(frame_rad + 2 * s) if frame_rad else 0.0:.1f}" fill="none" stroke="{soft_1}" stroke-width="0.7" />'
        )
        if use_stitch:
            out.append(
                f'    <rect x="{ins + 8:.1f}" y="{ins + 8:.1f}" width="{w - 2 * (ins + 8):.1f}" height="{h - 2 * (ins + 8):.1f}" '
                f'rx="{frame_rad:.1f}" fill="none" stroke="{stitch_col}" stroke-width="0.75" stroke-dasharray="3.5,3.5" />'
            )
        bunting_cols = [
            tint_f,
            tint_m,
            _blend_hex(fill_bg, theme["accent"], 0.40),
            _blend_hex(fill_bg, ornament, 0.46),
            soft_2,
        ]
        cord_col = _blend_hex(fill_bg, line_col, 0.45)
        for p0, p1, p2, cols, in_x in (
            ((ins + 3 * s, ins + 50 * s), (ins + 30 * s, ins + 18 * s), (ins + 94 * s, ins + 3 * s), bunting_cols, 1.0),
            ((w - ins - 3 * s, ins + 50 * s), (w - ins - 30 * s, ins + 18 * s), (w - ins - 94 * s, ins + 3 * s), bunting_cols[::-1], -1.0),
        ):
            out.append(
                f'    <path d="M {p0[0]:.1f} {p0[1]:.1f} Q {p1[0]:.1f} {p1[1]:.1f} {p2[0]:.1f} {p2[1]:.1f}" '
                f'fill="none" stroke="{cord_col}" stroke-width="1.0" />'
            )
            for idx in range(5):
                t0 = 0.08 + idx * 0.175
                t1 = t0 + 0.14
                a = _quad_pt(p0, p1, p2, t0)
                b = _quad_pt(p0, p1, p2, t1)
                mx = (a[0] + b[0]) * 0.5
                my = (a[1] + b[1]) * 0.5
                dx = b[0] - a[0]
                dy = b[1] - a[1]
                seg_len = max(0.01, math.hypot(dx, dy))
                nx = -dy / seg_len
                ny = dx / seg_len
                if ny < 0:
                    nx, ny = -nx, -ny
                nx = nx * 0.65 + in_x * 0.25
                ny = ny * 0.65 + 0.55
                n_norm = max(0.01, math.hypot(nx, ny))
                tip = (mx + (nx / n_norm) * 9.5 * s, my + (ny / n_norm) * 9.5 * s)
                col = cols[idx % len(cols)]
                out.append(
                    f'    <polygon points="{a[0]:.1f},{a[1]:.1f} {b[0]:.1f},{b[1]:.1f} {tip[0]:.1f},{tip[1]:.1f}" '
                    f'fill="{col}" stroke="{cord_col}" stroke-width="0.6" stroke-linejoin="round" />'
                )
        confetti_cols = [
            soft_2,
            tint_m,
            tint_f,
            _blend_hex(fill_bg, ornament, 0.42),
            _blend_hex(fill_bg, theme["accent"], 0.32),
        ]
        edge_zone = min(w, h) * 0.16
        n = int(34 + min(w, h) / 32.0)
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
            _svg_starburst(sx, sy, 8.8 * s, theme["accent"], soft_2)
        for fx in (w * 0.25, w * 0.75):
            out.append(f'    <circle cx="{fx:.1f}" cy="{ins + 7 * s:.1f}" r="{2.2 * s:.1f}" fill="{soft_2}" />')
            out.append(f'    <circle cx="{fx:.1f}" cy="{h - ins - 7 * s:.1f}" r="{2.2 * s:.1f}" fill="{soft_2}" />')
    elif art == "minimal":
        out.append(f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="{h - 2 * ins:.1f}" fill="none" stroke="{soft_3}" stroke-width="0.9" />')
        out.append(f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="4" fill="{ornament}" />')
        out.append(f'    <rect x="{ins:.1f}" y="{h - ins - 2.4:.1f}" width="{w - 2 * ins:.1f}" height="2.4" fill="{ornament}" />')
        dot_col = _blend_hex(fill_bg, theme["accent"], 0.45)
        for (dx, dy) in ((ins + 7, ins + 10), (w - ins - 7, ins + 10), (ins + 7, h - ins - 8), (w - ins - 7, h - ins - 8)):
            out.append(f'    <circle cx="{dx:.1f}" cy="{dy:.1f}" r="1.6" fill="{dot_col}" />')
    else:
        # vintage
        border_outer = _blend_hex(fill_bg, line_col, 0.55)
        border_inner = _blend_hex(fill_bg, ornament, 0.50)
        out.append(f'    <rect x="{ins:.1f}" y="{ins:.1f}" width="{w - 2 * ins:.1f}" height="{h - 2 * ins:.1f}" fill="none" stroke="{border_outer}" stroke-width="1.5" />')
        out.append(f'    <rect x="{ins + 5:.1f}" y="{ins + 5:.1f}" width="{w - 2 * (ins + 5):.1f}" height="{h - 2 * (ins + 5):.1f}" fill="none" stroke="{border_inner}" stroke-width="0.7" />')
        if use_stitch:
            out.append(
                f'    <rect x="{ins + 9:.1f}" y="{ins + 9:.1f}" width="{w - 2 * (ins + 9):.1f}" height="{h - 2 * (ins + 9):.1f}" '
                f'fill="none" stroke="{stitch_col}" stroke-width="0.65" stroke-dasharray="3.5,3.5" />'
            )
        mr = 7.2 * s
        for (mx, my) in (
            (ins + 5, ins + 5),
            (w - ins - 5, ins + 5),
            (ins + 5, h - ins - 5),
            (w - ins - 5, h - ins - 5),
        ):
            sx_d = 1.0 if mx < w / 2 else -1.0
            sy_d = 1.0 if my < h / 2 else -1.0
            out.append(
                f'    <path d="M {mx + sx_d * mr:.1f} {my:.1f} C {mx + sx_d * (mr + 14 * s):.1f} {my + sy_d * 7 * s:.1f}, '
                f'{mx + sx_d * (mr + 20 * s):.1f} {my - sy_d * 4 * s:.1f}, {mx + sx_d * (mr + 28 * s):.1f} {my + sy_d * 2 * s:.1f}" '
                f'fill="none" stroke="{border_inner}" stroke-width="0.85" stroke-linecap="round" />'
            )
            out.append(
                f'    <path d="M {mx:.1f} {my + sy_d * mr:.1f} C {mx + sx_d * 7 * s:.1f} {my + sy_d * (mr + 14 * s):.1f}, '
                f'{mx - sx_d * 4 * s:.1f} {my + sy_d * (mr + 20 * s):.1f}, {mx + sx_d * 2 * s:.1f} {my + sy_d * (mr + 28 * s):.1f}" '
                f'fill="none" stroke="{border_inner}" stroke-width="0.85" stroke-linecap="round" />'
            )
            for i in range(8):
                ang = math.radians(i * 45.0)
                px = mx + math.cos(ang) * mr * 0.72
                py = my + math.sin(ang) * mr * 0.72
                out.append(f'    <circle cx="{px:.1f}" cy="{py:.1f}" r="{mr * 0.34:.1f}" fill="{soft_1}" stroke="{border_outer}" stroke-width="0.5" />')
            out.append(f'    <circle cx="{mx:.1f}" cy="{my:.1f}" r="{mr * 0.66:.1f}" fill="{fill_bg}" stroke="{border_outer}" stroke-width="1.0" />')
            out.append(f'    <circle cx="{mx:.1f}" cy="{my:.1f}" r="{mr * 0.30:.1f}" fill="{ornament}" />')
        if monogram:
            cx_c = w - ins - 28 * s
            cy_c = h - ins - 28 * s
            seal_bg = _blend_hex(fill_bg, theme["accent"], 0.22)
            for i in range(10):
                ang = math.radians(i * 36.0)
                out.append(f'    <circle cx="{cx_c + math.cos(ang) * 12.2 * s:.1f}" cy="{cy_c + math.sin(ang) * 12.2 * s:.1f}" r="{2.8 * s:.1f}" fill="{seal_bg}" />')
            out.append(f'    <circle cx="{cx_c:.1f}" cy="{cy_c:.1f}" r="{12.2 * s:.1f}" fill="{seal_bg}" stroke="{border_inner}" stroke-width="0.9" />')
            out.append(f'    <circle cx="{cx_c:.1f}" cy="{cy_c:.1f}" r="{9.5 * s:.1f}" fill="none" stroke="{border_outer}" stroke-width="0.6" />')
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
    accent = theme["accent"]
    header_bg = theme.get("header_bg")
    art = _effective_artwork(theme, artwork)
    card_rad = float(theme.get("card_radius", 8.0))
    hdr_rad = 0.0 if card_rad <= 0.0 else min(10.0, card_rad * 0.85)
    banner_h = 48.0 if eff_motto else 38.0
    top_y = ph - margin
    bottom_y = top_y - banner_h
    cx = pw / 2.0

    if header_bg:
        shadow_col = _blend_hex(theme["bg"], theme.get("box_shadow") or theme["line"], 0.70)
        pdf.rounded_rect(margin + 2.0, bottom_y - 2.0, pw - 2 * margin, banner_h, hdr_rad, fill=shadow_col)
        pdf.rounded_rect(margin, bottom_y, pw - 2 * margin, banner_h, hdr_rad, fill=header_bg, stroke=theme["line"], lw=0.6)
        if not theme.get("is_dark"):
            hi_col = _blend_hex(header_bg, "#fffef9", 0.65)
            pdf.rounded_rect(
                margin + 1.3, bottom_y + 1.3, pw - 2 * margin - 2.6, banner_h - 2.6,
                max(0.0, hdr_rad - 1.2), stroke=hi_col, lw=0.45,
            )
        if card_rad > 0.0 and art != "minimal":
            stitch_col = _blend_hex(header_bg, ornament, 0.50)
            pdf.dashed_rounded_rect(
                margin + 3.2, bottom_y + 3.2, pw - 2 * margin - 6.4, banner_h - 6.4,
                max(0.0, hdr_rad - 2.5), stroke=stitch_col, lw=0.45, dash=(2.5, 2.5),
            )

    # Titel zentriert in warmer Buch-Serife (/F4 Times-Bold)
    title_fs = 15.5 if pw >= 500 else 12.8
    title_y = top_y - (18.5 if eff_motto else 22.0)
    safe_title = _pdf_safe_label(title)
    max_title_w = max(pw - 2 * margin - 115.0, 120.0)
    clipped_title = _truncate_text(safe_title, max_title_w, title_fs)
    title_approx_w = min(_approx_text_width(clipped_title, title_fs, bold=True, serif=True), max_title_w)

    # Geschwungene linke & rechte Schnörkel-Linien mit Blättchen & Pünktchen
    page_info = subtitle or (f"Seite {page_no}/{total}" if total > 1 else "")
    flourish_col = _blend_hex(theme["line"], ornament, 0.45)
    leaf_col = _blend_hex(header_bg or theme["bg"], accent, 0.35)
    flourish_gap = 12.0
    left_end = cx - title_approx_w / 2.0 - flourish_gap
    right_start = cx + title_approx_w / 2.0 + flourish_gap
    left_start = margin + (36.0 if monogram and (pw - 2 * margin) >= 240.0 else 18.0)
    right_end = pw - margin - (145.0 if page_info else 20.0)
    line_y = title_y + title_fs * 0.28

    if left_end - left_start > 18.0:
        mid_lx = (left_start + left_end) / 2.0
        pdf.cubic_curve(left_start, line_y, mid_lx - 8.0, line_y + 4.5, mid_lx + 8.0, line_y - 3.5, left_end, line_y, flourish_col, lw=0.8)
        pdf.ellipse(left_end - 8.0, line_y + 2.4, 4.0, 1.8, fill=leaf_col, angle=24)
        pdf.circle(left_end + 3.0, line_y, 1.7, fill=accent)
    if right_end - right_start > 18.0:
        mid_rx = (right_start + right_end) / 2.0
        pdf.cubic_curve(right_start, line_y, mid_rx - 8.0, line_y - 3.5, mid_rx + 8.0, line_y + 4.5, right_end, line_y, flourish_col, lw=0.8)
        pdf.ellipse(right_start + 8.0, line_y + 2.4, 4.0, 1.8, fill=leaf_col, angle=-24)
        pdf.circle(right_start - 3.0, line_y, 1.7, fill=accent)

    # Doppelring-Wappen-Medaillon (crest.png / book_cover_art.png) oder Monogramm-Siegel links im Banner
    if (pw - 2 * margin) >= 240.0 and (monogram or art != "minimal"):
        emb_r = 12.2 if art != "minimal" else 11.2
        emb_cx = margin + 20.0
        emb_cy = bottom_y + banner_h / 2.0
        emb_bg = _blend_hex(header_bg or theme["bg"], ornament, 0.24)
        crest_img = None
        if art != "minimal":
            crest_img = _load_heritage_asset_jpeg("crest.png", emb_bg, max_px=144, opacity=0.96)
            if crest_img is None:
                crest_img = _load_heritage_asset_jpeg("book_cover_art.png", emb_bg, max_px=144, opacity=0.96)
        pdf.circle(emb_cx, emb_cy, emb_r, fill=emb_bg, stroke=accent, lw=0.95)
        if crest_img is not None:
            c_data, c_jw, c_jh = crest_img
            clip_r = emb_r - 1.4
            pdf.push_circle_clip(emb_cx, emb_cy, clip_r)
            pdf.jpeg_bytes(c_data, c_jw, c_jh, emb_cx - clip_r, emb_cy - clip_r, clip_r * 2.0, clip_r * 2.0)
            pdf.pop_state()
            pdf.circle(emb_cx, emb_cy, emb_r, stroke=accent, lw=0.95)
            pdf.circle(emb_cx, emb_cy, emb_r - 1.5, stroke=ornament, lw=0.45)
        elif monogram:
            pdf.circle(emb_cx, emb_cy, emb_r - 2.3, stroke=ornament, lw=0.5)
            pdf.text_centered(emb_cx, emb_cy - 3.2, monogram, 9.2, theme["text"], bold=True, serif=True, max_width=18.0)

    pdf.text_centered(cx, title_y, clipped_title, title_fs, theme["text"], bold=True, serif=True, max_width=max_title_w)

    # Motto-Untertitel in kursiver Serife (/F5 Times-Italic)
    if eff_motto:
        safe_motto = _pdf_safe_label(str(eff_motto))
        pdf.text_centered(cx, bottom_y + 9.5, safe_motto, 8.6, theme["subtext"], serif=True, italic=True, max_width=pw - 2 * margin - 130.0)

    # Kompakte Seiten-/Navigationsinfo rechts im Banner
    if page_info:
        safe_info = _pdf_safe_label(page_info)
        info_fs = 7.5
        info_w = min(len(safe_info) * info_fs * 0.54 + 12.0, 134.0)
        pill_x = pw - margin - info_w - 7.0
        pill_y = bottom_y + (banner_h - 14.5) / 2.0
        pill_rad = 0.0 if card_rad <= 0.0 else 7.25
        pdf.rounded_rect(pill_x, pill_y, info_w, 14.5, pill_rad, fill=theme["box_fill"], stroke=accent, lw=0.6)
        pdf.text_centered(pill_x + info_w / 2.0, pill_y + 4.2, safe_info, info_fs, theme["subtext"], bold=True, max_width=info_w - 6.0)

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
    note_reserve = 82.0 if right_note else 0.0
    box_w = min(pw - 2 * margin - note_reserve, 452.0)
    card_rad = float(theme.get("card_radius", 8.0))
    leg_rad = 0.0 if card_rad <= 0.0 else box_h / 2.0
    if box_w >= 120.0:
        legend_bg = theme.get("header_bg", theme["box_fill"])
        shadow_col = _blend_hex(theme["bg"], theme.get("box_shadow") or theme["line"], 0.65)
        sep_col = _blend_hex(legend_bg, theme["line"], 0.45)
        pdf.rounded_rect(margin + 1.5, box_y - 1.5, box_w, box_h, leg_rad, fill=shadow_col)
        pdf.rounded_rect(margin, box_y, box_w, box_h, leg_rad, fill=legend_bg, stroke=theme["line"], lw=0.6)

        cur_x = margin + 10.0
        mid_y = box_y + box_h / 2.0
        line_len = 14.0
        font_size = 6.8
        for idx, (label, style, col) in enumerate(items):
            item_w = line_len + 4.0 + len(label) * font_size * 0.52 + 10.0
            if cur_x + item_w > margin + box_w - 6.0:
                break
            if idx > 0:
                pdf.circle(cur_x - 5.0, mid_y, 1.0, fill=sep_col)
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
        pdf.text_right(pw - margin - 4.0, box_y + 5.5, safe_note, 7.5, theme["subtext"], bold=True, max_width=76.0)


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
    """Zeichnet den abgerundeten (oder scharfkantigen) Kartenrahmen gemäß theme['card_style'] & theme['card_radius'].

    Gibt (content_left, content_bottom, content_height) zurück.
    """
    card_style = theme.get("card_style", "classic")
    shadow = theme.get("box_shadow")
    outline = theme["box_outline"]
    accent = theme["accent"]
    base_rad = float(theme.get("card_radius", 8.0))
    rad = 0.0 if base_rad <= 0.0 else min(max(2.0, base_rad * scale), w * 0.22, h * 0.32)
    is_dark = bool(theme.get("is_dark"))
    hi_col = _blend_hex(fill, "#fffef9", 0.72)

    if shadow:
        outer_shadow = _blend_hex(theme["bg"], shadow, 0.52)
        off_far = (2.8 if card_style != "modern" else 2.4) * scale
        off_near = (1.5 if card_style != "modern" else 1.3) * scale
        pdf.rounded_rect(left + off_far, bottom - off_far, w, h, rad, fill=outer_shadow)
        pdf.rounded_rect(left + off_near, bottom - off_near, w, h, rad, fill=shadow)

    if card_style == "modern":
        pdf.rounded_rect(left, bottom, w, h, rad, fill=fill, stroke=outline, lw=max(0.6, 1.0 * scale))
        if not is_dark and w > 8.0 * scale and h > 8.0 * scale:
            pdf.rounded_rect(
                left + 1.0 * scale, bottom + 1.0 * scale, w - 2.0 * scale, h - 2.0 * scale,
                max(0.0, rad - 1.0 * scale), stroke=hi_col, lw=max(0.35, 0.48 * scale),
            )
        bar_w = max(3.0, 6.2 * scale)
        bar_r = 0.0 if rad <= 0.0 else min(bar_w / 2.0, rad * 0.6)
        pdf.rounded_rect(left + 1.0 * scale, bottom + 2.0 * scale, bar_w, max(2.0, h - 4.0 * scale), bar_r, fill=bar_color)
        return left + bar_w + 1.5 * scale, bottom, h

    if card_style == "banner":
        pdf.rounded_rect(left, bottom, w, h, rad, fill=fill, stroke=outline, lw=max(0.6, 1.1 * scale))
        if not is_dark and w > 8.0 * scale and h > 8.0 * scale:
            pdf.rounded_rect(
                left + 1.0 * scale, bottom + 1.0 * scale, w - 2.0 * scale, h - 2.0 * scale,
                max(0.0, rad - 1.0 * scale), stroke=hi_col, lw=max(0.35, 0.5 * scale),
            )
        banner_h = max(4.5, 9.0 * scale)
        banner_r = 0.0 if rad <= 0.0 else min(rad * 0.85, banner_h * 0.5)
        pdf.rounded_rect(left + 0.6 * scale, bottom + h - banner_h, w - 1.2 * scale, banner_h, banner_r, fill=bar_color)
        dot_col = _blend_hex(fill, accent, 0.55)
        dot_r = max(0.9, 1.3 * scale)
        pdf.circle(left + w - 4.5 * scale, bottom + 4.5 * scale, dot_r, fill=dot_col)
        pdf.circle(left + 4.5 * scale, bottom + 4.5 * scale, dot_r, fill=dot_col)
        return left + 2.0 * scale, bottom, h - banner_h

    if card_style in ("double_border", "ornate"):
        pdf.rounded_rect(left, bottom, w, h, rad, fill=fill, stroke=outline, lw=max(0.7, 1.2 * scale))
        if not is_dark and w > 8.0 * scale and h > 8.0 * scale:
            pdf.rounded_rect(
                left + 1.0 * scale, bottom + 1.0 * scale, w - 2.0 * scale, h - 2.0 * scale,
                max(0.0, rad - 1.0 * scale), stroke=hi_col, lw=max(0.35, 0.48 * scale),
            )
        inset = max(1.8, 3.2 * scale)
        if w > inset * 4 and h > inset * 4:
            in_rad = 0.0 if rad <= 0.0 else max(1.0, rad - inset * 0.6)
            pdf.rounded_rect(
                left + inset,
                bottom + inset,
                w - 2 * inset,
                h - 2 * inset,
                in_rad,
                stroke=accent,
                lw=max(0.4, 0.7 * scale),
            )
        dot_r = max(1.1, (2.2 if card_style == "ornate" else 1.5) * scale)
        for (dx, dy) in (
            (left + inset + 1.2 * scale, bottom + h - inset - 1.2 * scale),
            (left + w - inset - 1.2 * scale, bottom + h - inset - 1.2 * scale),
            (left + inset + 1.2 * scale, bottom + inset + 1.2 * scale),
            (left + w - inset - 1.2 * scale, bottom + inset + 1.2 * scale),
        ):
            pdf.circle(dx, dy, dot_r, fill=accent)
        bar_w = max(1.8, 3.2 * scale)
        bar_r = 0.0 if rad <= 0.0 else bar_w / 2.0
        pdf.rounded_rect(
            left + inset + 0.8 * scale,
            bottom + inset + 1.0 * scale,
            bar_w,
            max(1.0, h - 2 * inset - 2.0 * scale),
            bar_r,
            fill=bar_color,
        )
        return left + inset + bar_w + 1.2 * scale, bottom + inset, max(1.0, h - 2 * inset)

    # classic (Standard)
    pdf.rounded_rect(left, bottom, w, h, rad, fill=fill, stroke=outline, lw=max(0.6, 1.1 * scale))
    if not is_dark and w > 8.0 * scale and h > 8.0 * scale:
        pdf.rounded_rect(
            left + 1.0 * scale, bottom + 1.0 * scale, w - 2.0 * scale, h - 2.0 * scale,
            max(0.0, rad - 1.0 * scale), stroke=hi_col, lw=max(0.35, 0.5 * scale),
        )
    bar_w = max(2.2, 4.6 * scale)
    bar_r = 0.0 if rad <= 0.0 else bar_w / 2.0
    pdf.rounded_rect(left + 1.0 * scale, bottom + 2.5 * scale, bar_w, max(2.0, h - 5.0 * scale), bar_r, fill=bar_color)
    dot_col = _blend_hex(fill, accent, 0.50)
    dot_r = max(0.9, 1.25 * scale)
    pdf.circle(left + w - 4.2 * scale, bottom + h - 4.2 * scale, dot_r, fill=dot_col)
    pdf.circle(left + w - 4.2 * scale, bottom + 4.2 * scale, dot_r, fill=dot_col)
    return left + bar_w + 1.5 * scale, bottom, h


def _group_curved_bus_edges(edges: list[Edge]) -> tuple[list[tuple[float, float, float, float, Edge]], set[int]]:
    """Erkennt orthogonale Eltern->Bus->Kinder-Gruppen und wandelt sie in direkte S-Kurven um.

    Gibt (curves, consumed_indices) zurück, wobei jede Kurve (x1, y1, x2, y2, source_edge) ist.
    """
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

        if len(stems) == 1 and (drops or twins):
            stem_idx, stem = stems[0]
            px, py = stem.x1, stem.y1
            consumed.add(b_idx)
            consumed.add(stem_idx)
            for d_idx, d_edge in drops:
                consumed.add(d_idx)
                curves.append((px, py, d_edge.x2, d_edge.y2, d_edge))
            if twins:
                seen_apex: set[tuple[int, int]] = set()
                for t_idx, t_edge in twins:
                    key = (round(t_edge.x1), round(t_edge.y1))
                    if key not in seen_apex:
                        seen_apex.add(key)
                        curves.append((px, py, t_edge.x1, t_edge.y1, stem))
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
    is_couple: bool = False,
) -> None:
    safe_lbl = _pdf_safe_label(label)
    if not safe_lbl:
        return
    fs = max(5.6, 7.6 * scale)
    pad_x = max(5.0, 8.0 * scale)
    heart_sz = max(4.6, fs * 0.80) if is_couple else 0.0
    heart_space = (heart_sz + 3.5 * scale) if is_couple else 0.0
    pill_w = max(24.0 * scale, len(safe_lbl) * fs * 0.56 + pad_x * 2.0 + heart_space)
    pill_h = max(10.0, fs + 4.8 * scale)
    shadow_col = _blend_hex(theme["bg"], theme.get("box_shadow") or edge_col, 0.58)
    pdf.rounded_rect(
        cx - pill_w / 2.0 + 1.0 * scale,
        cy - pill_h / 2.0 - 1.0 * scale,
        pill_w,
        pill_h,
        pill_h / 2.0,
        fill=shadow_col,
    )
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
    if is_couple:
        hx = cx - pill_w / 2.0 + pad_x * 0.65 + heart_sz * 0.45
        pdf.heart(hx, cy + 0.3 * scale, heart_sz, fill=edge_col)
    text_cx = cx + heart_space * 0.42
    pdf.text_centered(
        text_cx,
        cy - fs * 0.34,
        safe_lbl,
        fs,
        edge_col,
        bold=bold,
        max_width=pill_w - heart_space - 4.0 * scale,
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
    badges: list[tuple[float, float, str, str, bool, bool]] = []
    fork_buds: dict[tuple[int, int], tuple[float, float, str]] = {}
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
            fork_buds.setdefault((round(x1 * 2), round(y1 * 2)), (x1, y1, edge_col))
            if src_edge.label:
                badges.append(((x1 + x2) / 2.0, my, src_edge.label, edge_col, False, False))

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
            if e.kind == "twin":
                fork_buds.setdefault((round(x1 * 2), round(y1 * 2)), (x1, y1, edge_col))
        else:
            pdf.line(x1, y1, x2, y2, halo_col, max(0.65, lw) + 2.6, style="solid")
            pdf.line(x1, y1, x2, y2, edge_col, max(0.65, lw), style=edge_style)

        if e.label:
            mx = (x1 + x2) / 2.0
            if e.kind == "couple":
                py = (y1 + y2) / 2.0 + max(8.0, 10.5 * scale)
                badges.append((mx, py, e.label, edge_col, True, True))
            elif e.kind == "twin":
                badges.append((x1, y1, e.label, edge_col, True, False))
            else:
                my = (y1 + y2) / 2.0
                badges.append((mx, my, e.label, edge_col, False, False))

    # Organische Knospenpunkte an geschwungenen Verzweigungs-Knoten
    for bx, by, bcol in fork_buds.values():
        bud_r = max(1.5, 2.3 * scale)
        pdf.circle(bx, by, bud_r + 1.0 * scale, fill=halo_col)
        pdf.circle(bx, by, bud_r, fill=bcol)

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

        # Kreisförmiges Porträt-Medaillon (mit Bézier-Clip) ODER Doppelring-Monogramm-Medaillon
        text_left = c_left + 4.5 * scale
        has_photo_drawn = False
        if p.photo:
            if p.photo not in photo_cache:
                photo_cache[p.photo] = _load_photo_cropped_jpeg(p.photo, target_w=200, target_h=200)
            loaded = photo_cache[p.photo]
            if loaded is not None:
                data, jw, jh = loaded
                thumb = min(c_h - 7 * scale, 40 * scale)
                if thumb >= 8:
                    pr = thumb / 2.0
                    px_cx = c_left + 4.5 * scale + pr
                    px_cy = c_cy
                    halo_r = pr + 1.4 * scale
                    pdf.circle(px_cx, px_cy, halo_r, fill=_blend_hex(fill, bar_color, 0.18))
                    pdf.push_circle_clip(px_cx, px_cy, pr)
                    pdf.jpeg_bytes(data, jw, jh, px_cx - pr, px_cy - pr, thumb, thumb)
                    pdf.pop_state()
                    pdf.circle(px_cx, px_cy, pr, stroke=bar_color, lw=max(0.65, 1.0 * scale))
                    text_left = px_cx + pr + 5 * scale
                    has_photo_drawn = True

        if not has_photo_drawn and w >= 112.0 and c_h >= 34.0:
            av_r = min(c_h * 0.32, 13.0 * scale)
            if av_r >= 5.5:
                av_cx = c_left + 4.5 * scale + av_r
                av_cy = c_cy
                av_fill = _blend_hex(fill, bar_color, 0.22)
                inner_ring = _blend_hex(fill, bar_color, 0.45)
                pdf.circle(av_cx, av_cy, av_r, fill=av_fill, stroke=bar_color, lw=max(0.55, 0.9 * scale))
                if av_r >= 8.0:
                    pdf.circle(av_cx, av_cy, av_r - 1.8 * scale, stroke=inner_ring, lw=max(0.35, 0.45 * scale))
                init_fs = max(6.5, av_r * 0.85)
                init_col = theme["text"] if theme.get("is_dark") else bar_color
                pdf.text_centered(av_cx, av_cy - init_fs * 0.34, _person_initials(p), init_fs, init_col, bold=True, serif=True, max_width=av_r * 1.9)
                text_left = av_cx + av_r + 4.5 * scale

        text_w = max((left + w - 4.5 * scale) - text_left, 24 * scale)
        text_cx = text_left + text_w / 2

        # Strikte Lesbarkeits-Untergrenze: Namen mindestens MIN_READABLE_NAME_FS (6.8 pt)
        name_fs = max(MIN_READABLE_NAME_FS, min(12.5, 10.0 * scale))
        sub_fs = max(MIN_READABLE_SUB_FS, min(9.8, 7.6 * scale))
        birth_sub = _person_name_changes(p)
        life = p.life_span()
        bplace = (getattr(p, "birth_place", "") or "").strip()

        name_lines = _wrap_name_lines(p.full_name(), text_w, name_fs)
        sub_eff_fs = sub_fs
        if birth_sub and len(birth_sub) * sub_fs * 0.48 > text_w:
            sub_eff_fs = max(5.2, text_w / max(len(birth_sub) * 0.50, 1.0))

        # Bei sehr kompakten Karten (< 36 pt Höhe) optional Geburtsort/4. Zeile ausblenden,
        # damit Name & Lebensdaten stets klar und überlappungsfrei lesbar bleiben.
        name_two_fs = max(MIN_READABLE_NAME_FS, name_fs * 0.94)
        if len(name_lines) == 2 and birth_sub and c_h >= 38.0:
            pdf.text_centered(text_cx, c_cy + c_h * 0.27, name_lines[0], name_two_fs, theme["text"], bold=True, serif=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy + c_h * 0.08, name_lines[1], name_two_fs, theme["text"], bold=True, serif=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.13, birth_sub, sub_eff_fs, theme["subtext"], serif=True, italic=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.34, life, sub_fs, theme["subtext"], max_width=text_w)
        elif len(name_lines) == 2:
            pdf.text_centered(text_cx, c_cy + c_h * 0.22, name_lines[0], max(MIN_READABLE_NAME_FS, name_fs * 0.96), theme["text"], bold=True, serif=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy + c_h * 0.01, name_lines[1], max(MIN_READABLE_NAME_FS, name_fs * 0.96), theme["text"], bold=True, serif=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.27, life, sub_fs, theme["subtext"], max_width=text_w)
        elif birth_sub and c_h >= 32.0:
            pdf.text_centered(text_cx, c_cy + c_h * 0.20, name_lines[0], name_fs, theme["text"], bold=True, serif=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.05, birth_sub, sub_eff_fs, theme["subtext"], serif=True, italic=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.31, life, sub_fs, theme["subtext"], max_width=text_w)
        elif bplace and c_h >= 36.0:
            pdf.text_centered(text_cx, c_cy + c_h * 0.20, name_lines[0], name_fs, theme["text"], bold=True, serif=True, max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.06, life, sub_fs, theme["subtext"], max_width=text_w)
            pdf.text_centered(text_cx, c_cy - c_h * 0.30, bplace, max(5.2, sub_fs * 0.92), theme["subtext"], max_width=text_w)
        else:
            pdf.text_centered(text_cx, c_cy + c_h * 0.14, name_lines[0], name_fs, theme["text"], bold=True, serif=True, max_width=text_w)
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

    # 3. Edge-Badges (Hochzeitsdatum, Zwillinge, Adoption ...) immer obendrauf
    for bx, by, lbl, col, bold, is_couple in badges:
        _draw_edge_badge_pdf(pdf, bx, by, lbl, col, theme, scale, bold=bold, is_couple=is_couple)


# ---------------------------------------------------------------------------
# Erinnerungen, Verse & Polaroid-Bilder auf Familienseiten (PDF-Buch)
# ---------------------------------------------------------------------------

def _sync_family_verses(target_tree: FamilyTree, source_tree: FamilyTree) -> None:
    """Überträgt fehlende marriage_verse-Felder auf Teilbäume aus subtree() / Splitter."""
    if target_tree is source_tree:
        return
    for fid, fam in target_tree.families.items():
        if not getattr(fam, "marriage_verse", ""):
            src_fam = source_tree.families.get(fid)
            if src_fam is not None and getattr(src_fam, "marriage_verse", ""):
                fam.marriage_verse = src_fam.marriage_verse


def _collect_page_verses_and_images(page_tree: FamilyTree) -> tuple[list[dict], list[dict]]:
    """Sammelt deduplizierte Trau-/Ereignissprüche und Erinnerungsbilder einer Familienseite."""
    verses: list[dict] = []
    seen_verses: set[str] = set()

    def _add_verse(quote_raw: str, attribution: str, kind: str) -> None:
        q = (quote_raw or "").strip()
        if not q:
            return
        key = " ".join(q.split()).casefold()
        if key in seen_verses:
            return
        seen_verses.add(key)
        verses.append({"quote": q, "attribution": attribution, "kind": kind})

    def _fam_partner_names(fam) -> str:
        partners = [page_tree.get_person(pid) for pid in getattr(fam, "partner_ids", [])]
        partners = [p for p in partners if p is not None]
        if len(partners) >= 2:
            return " & ".join((p.given_names.strip() or p.full_name()) for p in partners)
        if partners:
            return partners[0].full_name()
        return "Familie"

    # 1. Trauverse aus Familien
    for fam in page_tree.families.values():
        mv = (getattr(fam, "marriage_verse", "") or "").strip()
        if mv:
            p_names = _fam_partner_names(fam)
            year = _extract_year(getattr(fam, "marriage_date", ""))
            attr = f"Trauvers · {p_names}" + (f" ({year})" if year else "")
            _add_verse(mv, attr, "Trauvers")

    # 2. Ereignisverse von Personen & Familien
    for p in page_tree.persons.values():
        for ev in getattr(p, "events", []) or []:
            ev_v = (getattr(ev, "verse", "") or "").strip()
            if ev_v:
                ev_dt = (getattr(ev, "date", "") or "").strip()
                attr = f"{ev.kind} · {p.full_name()}" + (f" ({ev_dt})" if ev_dt else "")
                _add_verse(ev_v, attr, ev.kind)

    for fam in page_tree.families.values():
        p_names = _fam_partner_names(fam)
        for ev in getattr(fam, "events", []) or []:
            ev_v = (getattr(ev, "verse", "") or "").strip()
            if ev_v:
                ev_dt = (getattr(ev, "date", "") or "").strip()
                attr = f"{ev.kind} · {p_names}" + (f" ({ev_dt})" if ev_dt else "")
                _add_verse(ev_v, attr, ev.kind)

    # Bilder (dedupliziert & lesbar)
    images: list[dict] = []
    seen_paths: set[str] = set()

    def _try_add_image(img_path: str, caption: str, kind: str) -> bool:
        if not img_path or not os.path.isfile(img_path):
            return False
        norm = os.path.normcase(os.path.abspath(img_path))
        if norm in seen_paths:
            return False
        if _load_photo_cropped_jpeg(img_path, target_w=240, target_h=180) is None:
            return False
        seen_paths.add(norm)
        images.append({"path": img_path, "caption": caption, "kind": kind})
        return True

    # Priorität 1: Ereignisbilder (ev.images) von Personen & Familien
    for p in page_tree.persons.values():
        who = (p.given_names or "").strip() or p.full_name()
        for ev in getattr(p, "events", []) or []:
            ev_dt = (getattr(ev, "date", "") or "").strip()
            cap = f"{ev.kind} · {who}" + (f" ({ev_dt})" if ev_dt else "")
            for img_path in getattr(ev, "images", []) or []:
                _try_add_image(img_path, cap, ev.kind)

    for fam in page_tree.families.values():
        p_names = _fam_partner_names(fam)
        for ev in getattr(fam, "events", []) or []:
            ev_dt = (getattr(ev, "date", "") or "").strip()
            cap = f"{ev.kind} · {p_names}" + (f" ({ev_dt})" if ev_dt else "")
            for img_path in getattr(ev, "images", []) or []:
                _try_add_image(img_path, cap, ev.kind)

    # Priorität 2: Bilddateien aus Person.documents
    for p in page_tree.persons.values():
        for doc_path in getattr(p, "documents", []) or []:
            if doc_path and Path(doc_path).suffix.lower() in _IMAGE_EXTS:
                _try_add_image(doc_path, p.full_name(), "Dokument")

    # Priorität 3 (nur falls Priorität 1 & 2 keine Bilder ergaben): bis zu 3 kuratierte Porträts
    if not images:
        root_set = set(page_tree.root_ids or [])
        candidates = sorted(
            page_tree.persons.values(),
            key=lambda p: (
                0 if p.id in root_set else 1,
                0 if page_tree.partner_families(p.id) else 1,
                _extract_year(p.birth_date) or "9999",
            ),
        )
        for p in candidates:
            if not p.photo:
                continue
            by = _extract_year(p.birth_date)
            dy = _extract_year(p.death_date)
            if by and dy:
                cap = f"{p.full_name()} ({by}–{dy})"
            elif by:
                cap = f"{p.full_name()} (* {by})"
            elif dy:
                cap = f"{p.full_name()} († {dy})"
            else:
                cap = p.full_name()
            _try_add_image(p.photo, cap, "Porträt")
            if len(images) >= 3:
                break

    return verses, images


def _draw_polaroid_pdf(
    pdf: PDF,
    px: float,
    py: float,
    pw_c: float,
    ph_c: float,
    img_item: dict,
    tape_col: str,
    shadow_col: str,
    outline_col: str,
    rad: float,
    sub_note: str = "",
) -> None:
    """Zeichnet eine charmante Polaroid-Fotokarte mit Pastell-Washi-Tape & Bildunterschrift."""
    pdf.rounded_rect(px + 2.0, py - 2.0, pw_c, ph_c, rad, fill=shadow_col)
    mat_bg = "#fffdf9"
    mat_stroke = _blend_hex(mat_bg, outline_col, 0.35)
    pdf.rounded_rect(px, py, pw_c, ph_c, rad, fill=mat_bg, stroke=mat_stroke, lw=0.55)

    # Pastell-Washi-Tape mittig auf der Oberkante
    tape_w = min(26.0, pw_c * 0.36)
    tape_h = 5.2
    tape_x = px + (pw_c - tape_w) / 2.0
    tape_y = py + ph_c - tape_h * 0.58
    pdf.rect(tape_x, tape_y, tape_w, tape_h, fill=tape_col, stroke=_blend_hex(tape_col, outline_col, 0.35), lw=0.35)

    pad = 4.2
    cap_h = 19.0 if sub_note else 13.0
    img_w = max(12.0, pw_c - 2 * pad)
    img_h = max(12.0, ph_c - pad - cap_h - 2.0)
    img_x = px + pad
    img_y = py + cap_h + 1.5
    loaded = _load_photo_cropped_jpeg(img_item["path"], target_w=max(180, int(img_w * 3)), target_h=max(140, int(img_h * 3)))
    if loaded is not None:
        data, jw, jh = loaded
        pdf.jpeg_bytes(data, jw, jh, img_x, img_y, img_w, img_h)
    else:
        pdf.rect(img_x, img_y, img_w, img_h, fill="#eee6da")
    pdf.rect(img_x, img_y, img_w, img_h, stroke="#dcd2c4", lw=0.4)

    cap_txt = _pdf_safe_label(img_item.get("caption", "") or "")
    cap_fs = 6.2 if pw_c >= 78.0 else 5.5
    if sub_note:
        pdf.text_centered(px + pw_c / 2.0, py + 10.0, cap_txt, cap_fs, "#3c3128", serif=True, italic=True, max_width=pw_c - 6.0)
        pdf.text_centered(px + pw_c / 2.0, py + 3.4, _pdf_safe_label(sub_note), 5.1, "#7b6d61", max_width=pw_c - 6.0)
    else:
        pdf.text_centered(px + pw_c / 2.0, py + 4.3, cap_txt, cap_fs, "#3c3128", serif=True, italic=True, max_width=pw_c - 6.0)


def _draw_quote_card_pdf(
    pdf: PDF,
    qx: float,
    qy: float,
    qw: float,
    qh: float,
    verse: dict,
    card_bg: str,
    border_col: str,
    accent: str,
    text_col: str,
    sub_col: str,
    rad: float,
    shadow_col: str | None = None,
    sub_note: str = "",
) -> None:
    """Zeichnet eine verzierte Spruch-/Andenken-Karte mit Zier-Anführungszeichen."""
    if shadow_col:
        pdf.rounded_rect(qx + 1.5, qy - 1.5, qw, qh, rad, fill=shadow_col)
    pdf.rounded_rect(qx, qy, qw, qh, rad, fill=card_bg, stroke=border_col, lw=0.55)
    stripe_r = 0.0 if rad <= 0.0 else 1.5
    pdf.rounded_rect(qx + 2.2, qy + 3.0, 2.8, max(4.0, qh - 6.0), stripe_r, fill=accent)

    q_mark_col = _blend_hex(card_bg, accent, 0.55)
    pdf.text(qx + 7.5, qy + qh - 14.5, "„", 14.0, q_mark_col, bold=True, serif=True)

    q_fs = 7.8 if qh >= 54.0 else 7.2
    lead = q_fs * 1.24
    reserve_bot = 19.0 if sub_note else 13.0
    max_lines = max(1, min(4, int((qh - reserve_bot - 6.0) // lead)))
    safe_quote = _pdf_safe_label(verse.get("quote", ""))
    wrapped = _wrap_paragraph_lines(safe_quote, qw - 24.0, q_fs, max_lines=max_lines)

    text_top = qy + qh - 11.5
    for i, line in enumerate(wrapped):
        pdf.text(qx + 17.5, text_top - i * lead, line, q_fs, text_col, serif=True, italic=True)

    attr_txt = _pdf_safe_label(verse.get("attribution", ""))
    if sub_note:
        sub_txt = _truncate_text(_pdf_safe_label(sub_note), qw * 0.44, 5.4)
        pdf.text(qx + 9.0, qy + 4.2, sub_txt, 5.4, sub_col)
        pdf.text_right(qx + qw - 6.0, qy + 4.2, attr_txt, 6.2, sub_col, serif=True, max_width=qw * 0.52)
    else:
        pdf.text_right(qx + qw - 6.0, qy + 4.2, attr_txt, 6.3, sub_col, serif=True, max_width=qw - 14.0)


def _draw_memories_band_pdf(
    pdf: PDF,
    x: float,
    y: float,
    w: float,
    h: float,
    verses: list[dict],
    images: list[dict],
    theme: dict,
    page_bg: str,
) -> tuple[int, int]:
    """Zeichnet das gemütliche Erinnerungen-&-Verse-Scrapbook-Band am Fuß einer Familienseite."""
    if (not verses and not images) or w < 120.0 or h < 52.0:
        return (0, 0)

    card_rad = float(theme.get("card_radius", 8.0))
    rad = 0.0 if card_rad <= 0.0 else min(10.0, card_rad * 0.72)
    art = _effective_artwork(theme, None)
    ornament = theme.get("ornament_color", theme["accent"])
    accent = theme["accent"]
    band_bg = _blend_hex(page_bg, theme.get("header_bg", theme["box_fill"]), 0.78)
    band_border = _blend_hex(page_bg, theme["line"], 0.58)
    shadow_col = theme.get("box_shadow") or _blend_hex(page_bg, "#000000", 0.12)

    pdf.rounded_rect(x + 2.0, y - 2.0, w, h, rad, fill=_blend_hex(page_bg, shadow_col, 0.75))
    pdf.rounded_rect(x, y, w, h, rad, fill=band_bg, stroke=band_border, lw=0.7)
    if card_rad > 0.0 and art != "minimal":
        pdf.dashed_rounded_rect(
            x + 3.5, y + 3.5, w - 7.0, h - 7.0,
            max(0.0, rad - 2.5), stroke=_blend_hex(band_bg, ornament, 0.55), lw=0.55, dash=(3.0, 3.0),
        )

    # Verspielter Top-Left Pill Header
    if verses and images:
        hdr_label = "Erinnerungen & Verse"
    elif verses:
        hdr_label = "Verse & Sprüche"
    else:
        hdr_label = "Familienbilder"
    pill_fs = 7.4
    pill_w = min(w - 20.0, len(hdr_label) * pill_fs * 0.56 + 18.0)
    pill_h = 13.5
    pill_x = x + 10.0
    pill_y = y + h - pill_h - 3.5
    pill_r = 0.0 if card_rad <= 0.0 else pill_h / 2.0
    pdf.rounded_rect(pill_x, pill_y, pill_w, pill_h, pill_r, fill=accent)
    pdf.text_centered(
        pill_x + pill_w / 2.0, pill_y + 3.8, _pdf_safe_label(hdr_label),
        pill_fs, _contrast_text_color(accent), bold=True, max_width=pill_w - 8.0,
    )

    inner_x = x + 10.0
    inner_w = w - 20.0
    inner_y = y + 7.0
    inner_h = max(24.0, h - 25.5)

    used_v = 0
    used_i = 0

    if verses and images:
        q_w = inner_w * (0.43 if inner_w >= 360.0 else 0.47)
        gap = 10.0
        p_x = inner_x + q_w + gap
        p_w = inner_w - q_w - gap
    elif verses:
        q_w = inner_w
        p_x = inner_x
        p_w = 0.0
    else:
        q_w = 0.0
        p_x = inner_x
        p_w = inner_w

    quote_bg = _blend_hex(theme["box_fill"], band_bg, 0.22)
    quote_border = _blend_hex(band_border, accent, 0.35)
    q_rad = 0.0 if card_rad <= 0.0 else min(5.0, card_rad * 0.5)

    if q_w > 60.0 and verses:
        if not images and len(verses) >= 2 and q_w >= 260.0:
            # Nebeneinander anordnen bei reinen Versen
            cols = min(len(verses), 3 if q_w >= 440.0 else 2)
            col_gap = 8.0
            cw = (q_w - col_gap * (cols - 1)) / cols
            ch = min(inner_h, 76.0)
            cy = inner_y + (inner_h - ch) / 2.0
            for idx in range(cols):
                _draw_quote_card_pdf(
                    pdf, inner_x + idx * (cw + col_gap), cy, cw, ch, verses[idx],
                    quote_bg, quote_border, accent, theme["text"], theme["subtext"], q_rad,
                )
            used_v = cols
        else:
            # Gestapelt in der linken Spalte (bis zu 2-3 Sprüche)
            max_q = 3 if inner_h >= 116.0 else (2 if inner_h >= 74.0 else 1)
            n_q = min(len(verses), max_q)
            q_gap = 5.0
            ch = (inner_h - q_gap * (n_q - 1)) / n_q
            for idx in range(n_q):
                cy = inner_y + inner_h - (idx + 1) * ch - idx * q_gap
                _draw_quote_card_pdf(
                    pdf, inner_x, cy, q_w, ch, verses[idx],
                    quote_bg, quote_border, accent, theme["text"], theme["subtext"], q_rad,
                )
            used_v = n_q

    if p_w > 54.0 and images:
        pol_h = min(inner_h - 1.0, 114.0)
        pol_w_ideal = max(56.0, min(96.0, pol_h * 0.88))
        pol_gap = 7.0
        cap_count = max(1, int((p_w + pol_gap) // (pol_w_ideal + pol_gap)))
        max_pols = 4 if verses else 5
        n_pols = min(len(images), cap_count, max_pols)
        pol_w = min(102.0, (p_w - pol_gap * max(0, n_pols - 1)) / max(1, n_pols))
        pol_y = inner_y + (inner_h - pol_h) / 2.0
        tape_cols = [
            _blend_hex(page_bg, theme.get("female_bar", accent), 0.38),
            _blend_hex(page_bg, theme.get("male_bar", ornament), 0.38),
            _blend_hex(page_bg, accent, 0.35),
        ]
        p_rad = 0.0 if card_rad <= 0.0 else 1.8
        for idx in range(n_pols):
            cx_p = p_x + idx * (pol_w + pol_gap)
            _draw_polaroid_pdf(
                pdf, cx_p, pol_y, pol_w, pol_h, images[idx],
                tape_cols[idx % len(tape_cols)], shadow_col, theme["box_outline"], p_rad,
            )
        used_i = n_pols

    return (used_v, used_i)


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
    page_verses: list[dict] | None = None,
    page_images: list[dict] | None = None,
    fixed_orientation: bool = False,
) -> tuple[int, int]:
    if fixed_orientation:
        pw, ph = float(page_size[0]), float(page_size[1])
    else:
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
    full_avail_h = max(ph - 2 * margin - header_h - legend_h, 50.0)

    has_memories = bool(page_verses or page_images)
    memories_h = 0.0
    if has_memories and full_avail_h >= 150.0:
        memories_h = max(84.0, min(168.0, full_avail_h * 0.25))
        avail_h = max(full_avail_h - memories_h - 8.0, 50.0)
    else:
        avail_h = full_avail_h

    if not layout.nodes:
        pdf.text(margin + 6, ph - margin - header_h - 18, "Keine Personen vorhanden.", 11, theme["subtext"])
        used = (0, 0)
        if memories_h > 0.0:
            used = _draw_memories_band_pdf(
                pdf, margin, margin + legend_h + 2.0, avail_w, memories_h,
                page_verses or [], page_images or [], theme, page_bg,
            )
        _draw_legend_pdf(pdf, margin, pw, theme)
        return used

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

    clip_bottom = margin + legend_h + (memories_h + 6.0 if memories_h > 0.0 else 0.0) - 2.0
    pdf.push_clip(margin - 2, clip_bottom, avail_w + 4, avail_h + 4)

    def to_x(x: float, _ox: float) -> float:
        return margin + extra_x + (x - layout_min_x) * scale

    def to_y(y: float, _oy: float) -> float:
        return ph - margin - header_h - extra_y - (y - layout_min_y) * scale

    _draw_layout(pdf, tree, layout, theme, scale, to_x, to_y, 0.0, 0.0, connector_style=connector_style)
    pdf.pop_state()

    used = (0, 0)
    if memories_h > 0.0:
        mem_y = margin + legend_h + 2.0
        used = _draw_memories_band_pdf(
            pdf, margin, mem_y, avail_w, memories_h,
            page_verses or [], page_images or [], theme, page_bg,
        )

    _draw_legend_pdf(pdf, margin, pw, theme)
    return used


def _paginate_album_items(
    verses: list[dict],
    images: list[dict],
    page_size: tuple[float, float],
    landscape: bool = False,
    margin: float = 30.0,
) -> list[tuple[list[dict], list[dict]]]:
    """Teilt übrige Bilder und Verse sauber auf dedizierte Familienalbum-Seiten auf."""
    if not verses and not images:
        return []
    pw, ph = (max(page_size), min(page_size)) if landscape else page_size
    header_h = 48.0
    avail_w = max(pw - 2 * margin, 180.0)
    avail_h = max(ph - 2 * margin - header_h - 26.0, 180.0)

    cols = 3 if avail_w >= 460.0 else 2
    gap_x = 12.0
    gap_y = 14.0
    pol_w = min(168.0, (avail_w - gap_x * (cols - 1)) / cols)
    pol_h = pol_w * 0.96

    v_cols = 2 if avail_w >= 440.0 else 1
    v_gap_x = 12.0
    v_gap_y = 10.0
    v_h = 84.0

    rem_imgs = list(images)
    rem_vs = list(verses)
    pages: list[tuple[list[dict], list[dict]]] = []

    while rem_imgs or rem_vs:
        rem_h = avail_h
        chunk_imgs: list[dict] = []
        chunk_vs: list[dict] = []

        if rem_imgs and rem_h >= pol_h:
            if rem_vs:
                frac = 0.60 if len(rem_imgs) > cols else 0.44
                max_img_rows = max(1, int((rem_h * frac + gap_y) // (pol_h + gap_y)))
            else:
                max_img_rows = max(1, int((rem_h + gap_y) // (pol_h + gap_y)))
            take_imgs = min(len(rem_imgs), max_img_rows * cols)
            chunk_imgs = rem_imgs[:take_imgs]
            rem_imgs = rem_imgs[take_imgs:]
            used_rows = math.ceil(len(chunk_imgs) / cols)
            rem_h -= used_rows * (pol_h + gap_y) + 4.0

        if rem_vs and (rem_h >= v_h or not chunk_imgs):
            eff_h = max(rem_h, v_h) if not chunk_imgs else rem_h
            max_v_rows = max(1, int((eff_h + v_gap_y) // (v_h + v_gap_y)))
            take_vs = min(len(rem_vs), max_v_rows * v_cols)
            chunk_vs = rem_vs[:take_vs]
            rem_vs = rem_vs[take_vs:]

        if not chunk_imgs and not chunk_vs:
            # Sicherheits-Fallback falls Dimensionen extrem klein sind
            if rem_imgs:
                chunk_imgs = [rem_imgs.pop(0)]
            elif rem_vs:
                chunk_vs = [rem_vs.pop(0)]

        pages.append((chunk_vs, chunk_imgs))

    return pages


def _render_album_page_pdf(
    pdf: PDF,
    page_size: tuple[float, float],
    theme: dict,
    page_bg: str,
    margin: float,
    page_no: int,
    total_pages: int,
    album_idx: int,
    album_total: int,
    verses: list[dict],
    images: list[dict],
    landscape: bool = False,
    artwork: str | None = None,
    title: str = "Familienalbum – Bilder & Verse",
    monogram: str = "",
) -> None:
    """Rendert eine liebevolle Scrapbook-Albumseite für überzählige Bilder & Verse."""
    pw, ph = (max(page_size), min(page_size)) if landscape else page_size
    sub_lbl = f"← Übersicht S. 1 ({page_no}/{total_pages})"
    pdf.add_page(pw, ph)
    pdf.rect(0, 0, pw, ph, fill=page_bg)
    _draw_page_artwork_pdf(pdf, pw, ph, margin, theme, page_bg, artwork=artwork, monogram=monogram)
    header_h = _draw_header(
        pdf, pw, ph, margin, title, theme, page_no, total_pages,
        motto=None, subtitle=sub_lbl, artwork=artwork, monogram=monogram,
    )

    avail_w = max(pw - 2 * margin, 180.0)
    cur_top = ph - margin - header_h - 4.0
    card_rad = float(theme.get("card_radius", 8.0))
    ornament = theme.get("ornament_color", theme["accent"])
    accent = theme["accent"]
    shadow_col = theme.get("box_shadow") or _blend_hex(page_bg, "#000000", 0.12)
    tape_cols = [
        _blend_hex(page_bg, theme.get("female_bar", accent), 0.38),
        _blend_hex(page_bg, theme.get("male_bar", ornament), 0.38),
        _blend_hex(page_bg, accent, 0.35),
    ]

    if images:
        cols = 3 if avail_w >= 460.0 else 2
        gap_x = 12.0
        gap_y = 14.0
        pol_w = min(168.0, (avail_w - gap_x * (cols - 1)) / cols)
        pol_h = pol_w * 0.96
        p_rad = 0.0 if card_rad <= 0.0 else 2.2
        rows = math.ceil(len(images) / cols)
        for r_idx in range(rows):
            row_items = images[r_idx * cols : (r_idx + 1) * cols]
            row_total_w = len(row_items) * pol_w + max(0, len(row_items) - 1) * gap_x
            row_start_x = margin + (avail_w - row_total_w) / 2.0
            py = cur_top - pol_h
            for c_idx, img_item in enumerate(row_items):
                px = row_start_x + c_idx * (pol_w + gap_x)
                src_note = f"aus: {img_item.get('source_page', '')}" if img_item.get("source_page") else ""
                _draw_polaroid_pdf(
                    pdf, px, py, pol_w, pol_h, img_item,
                    tape_cols[(r_idx * cols + c_idx) % len(tape_cols)],
                    shadow_col, theme["box_outline"], p_rad, sub_note=src_note,
                )
            cur_top = py - gap_y
        cur_top -= 4.0

    if verses:
        v_cols = 2 if avail_w >= 440.0 else 1
        v_gap_x = 12.0
        v_gap_y = 10.0
        v_w = (avail_w - v_gap_x * (v_cols - 1)) / v_cols
        v_h = 84.0
        band_bg = _blend_hex(page_bg, theme.get("header_bg", theme["box_fill"]), 0.78)
        quote_bg = _blend_hex(theme["box_fill"], band_bg, 0.22)
        quote_border = _blend_hex(page_bg, theme["line"], 0.55)
        q_rad = 0.0 if card_rad <= 0.0 else min(6.0, card_rad * 0.6)
        rows = math.ceil(len(verses) / v_cols)
        for r_idx in range(rows):
            row_items = verses[r_idx * v_cols : (r_idx + 1) * v_cols]
            qy = cur_top - v_h
            if qy < margin + 18.0:
                break
            for c_idx, v_item in enumerate(row_items):
                qx = margin + c_idx * (v_w + v_gap_x)
                src_note = f"aus: {v_item.get('source_page', '')}" if v_item.get("source_page") else ""
                _draw_quote_card_pdf(
                    pdf, qx, qy, v_w, v_h, v_item,
                    quote_bg, quote_border, accent, theme["text"], theme["subtext"], q_rad,
                    shadow_col=_blend_hex(page_bg, shadow_col, 0.70), sub_note=src_note,
                )
            cur_top = qy - v_gap_y

    # Dezente Album-Fußzeile
    foot_txt = f"Familienalbum · Seite {album_idx}/{album_total}"
    foot_w = min(avail_w, len(foot_txt) * 4.4 + 22.0)
    foot_h = 16.0
    foot_rad = 0.0 if card_rad <= 0.0 else foot_h / 2.0
    pdf.rounded_rect(margin, margin, foot_w, foot_h, foot_rad, fill=theme.get("header_bg", theme["box_fill"]), stroke=theme["line"], lw=0.55)
    pdf.text_centered(margin + foot_w / 2.0, margin + 4.8, _pdf_safe_label(foot_txt), 7.0, theme["subtext"], bold=True, max_width=foot_w - 8.0)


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
    include_memories: bool = False,
    fixed_orientation: bool = False,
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
        p_verses, p_images = _collect_page_verses_and_images(tree) if include_memories else ([], [])
        _render_single_fit_page(
            pdf, tree, layout, page_size, theme, page_bg, margin, title,
            page_no=1, total_pages=1, landscape=landscape, auto_orient=auto_orient,
            artwork=artwork, connector_style=connector_style, motto=motto, subtitle=subtitle,
            page_verses=p_verses or None, page_images=p_images or None,
            fixed_orientation=fixed_orientation,
        )
        pdf.save(path)
        return len(pdf.pages)

    # Kachelmodus (Buch / mehrseitiges Poster) mit Schnittmarken (+) & Kachel-Fußzeile
    if fixed_orientation:
        pw, ph = float(page_size[0]), float(page_size[1])
    else:
        pw, ph = (max(page_size), min(page_size)) if landscape else page_size
    monogram = _title_monogram(title, theme)
    eff_motto = motto if motto is not None else (theme.get("motto") or "")
    header_h = (48.0 if eff_motto else 38.0) + 10.0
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
    _sync_family_verses(sub, tree)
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


def _retarget_page_total_in_subtitle(subtitle: str, page_no: int, old_total: int, new_total: int) -> str:
    if not subtitle:
        return f"Seite {page_no}/{new_total}" if new_total > 1 else ""
    old_tag = f"{page_no}/{old_total}"
    new_tag = f"{page_no}/{new_total}"
    if old_tag in subtitle:
        return subtitle.replace(old_tag, new_tag)
    if old_total == 1 and new_total > 1:
        return f"{subtitle} ({new_tag})"
    return subtitle


def _call_splitter(fn, tree: FamilyTree, root_ids: list[str], layout_style: str = "classic"):
    try:
        sig = inspect.signature(fn)
        kwargs = {}
        if "layout_style" in sig.parameters:
            kwargs["layout_style"] = layout_style
        return fn(tree, root_ids, **kwargs)
    except TypeError:
        return fn(tree, root_ids)


def _render_slices_to_pdf(
    slices: list[tuple[str, str, FamilyTree, Layout]],
    source_tree: FamilyTree,
    path: str | Path,
    size: tuple[float, float],
    theme_name: str,
    title: str,
    bg_color: str | None = None,
    margin: float = 30.0,
    landscape: bool = False,
    auto_orient: bool = False,
    artwork: str | None = None,
    connector_style: str | None = None,
    motto: str | None = None,
    eff_memories: bool = True,
    fixed_orientation: bool = False,
) -> int:
    """Rendert vorab geschnittene Buchseiten inkl. Erinnerungs-Band und Überlauf-Albumseiten."""
    theme = get_theme(theme_name)
    page_bg = bg_color or theme["bg"]
    slice_memories: list[tuple[list[dict], list[dict]]] = []
    for _s_title, _s_sub, s_tree, _s_layout in slices:
        _sync_family_verses(s_tree, source_tree)
        if eff_memories:
            slice_memories.append(_collect_page_verses_and_images(s_tree))
        else:
            slice_memories.append(([], []))

    pdf = PDF()
    total_base = len(slices)
    used_counts: list[tuple[int, int]] = []
    for idx, ((s_title, s_sub, s_tree, s_layout), (p_verses, p_images)) in enumerate(
        zip(slices, slice_memories), start=1
    ):
        page_title = s_title if s_title else title
        used_v, used_i = _render_single_fit_page(
            pdf, s_tree, s_layout, size, theme, page_bg, margin=margin,
            title=page_title, page_no=idx, total_pages=total_base,
            landscape=landscape, auto_orient=auto_orient,
            artwork=artwork, connector_style=connector_style,
            motto=motto if idx == 1 else None, subtitle=s_sub,
            page_verses=p_verses if eff_memories else None,
            page_images=p_images if eff_memories else None,
            fixed_orientation=fixed_orientation,
        )
        used_counts.append((used_v, used_i))

    album_chunks: list[tuple[list[dict], list[dict]]] = []
    album_land = False if fixed_orientation else landscape
    if eff_memories:
        shown_verses: set[str] = set()
        shown_images: set[str] = set()
        for (p_verses, p_images), (used_v, used_i) in zip(slice_memories, used_counts):
            for v in p_verses[:used_v]:
                shown_verses.add(" ".join(v["quote"].split()).casefold())
            for im in p_images[:used_i]:
                shown_images.add(os.path.normcase(os.path.abspath(im["path"])))

        overflow_verses: list[dict] = []
        overflow_images: list[dict] = []
        seen_ov_v: set[str] = set(shown_verses)
        seen_ov_i: set[str] = set(shown_images)
        for (s_title, _s_sub, _s_tree, _s_lay), (p_verses, p_images), (used_v, used_i) in zip(
            slices, slice_memories, used_counts
        ):
            src_lbl = s_title or title
            for v in p_verses[used_v:]:
                vk = " ".join(v["quote"].split()).casefold()
                if vk not in seen_ov_v:
                    seen_ov_v.add(vk)
                    ov = dict(v)
                    ov["source_page"] = src_lbl
                    overflow_verses.append(ov)
            for im in p_images[used_i:]:
                ik = os.path.normcase(os.path.abspath(im["path"]))
                if ik not in seen_ov_i:
                    seen_ov_i.add(ik)
                    oi = dict(im)
                    oi["source_page"] = src_lbl
                    overflow_images.append(oi)

        if overflow_verses or overflow_images:
            album_chunks = _paginate_album_items(
                overflow_verses, overflow_images, size, landscape=album_land, margin=margin
            )

    if not album_chunks:
        pdf.save(path)
        return len(pdf.pages)

    # Zweiter Durchlauf mit exakter Gesamtseitenzahl (Seiten 1..N bleiben an Position 1..N)
    total_all = total_base + len(album_chunks)
    pdf = PDF()
    for idx, ((s_title, s_sub, s_tree, s_layout), (p_verses, p_images)) in enumerate(
        zip(slices, slice_memories), start=1
    ):
        page_title = s_title if s_title else title
        adj_sub = _retarget_page_total_in_subtitle(s_sub, idx, total_base, total_all)
        _render_single_fit_page(
            pdf, s_tree, s_layout, size, theme, page_bg, margin=margin,
            title=page_title, page_no=idx, total_pages=total_all,
            landscape=landscape, auto_orient=auto_orient,
            artwork=artwork, connector_style=connector_style,
            motto=motto if idx == 1 else None, subtitle=adj_sub,
            page_verses=p_verses if eff_memories else None,
            page_images=p_images if eff_memories else None,
            fixed_orientation=fixed_orientation,
        )

    base_monogram = _title_monogram(title, theme)
    for a_idx, (chunk_vs, chunk_imgs) in enumerate(album_chunks, start=1):
        _render_album_page_pdf(
            pdf, size, theme, page_bg, margin=margin,
            page_no=total_base + a_idx, total_pages=total_all,
            album_idx=a_idx, album_total=len(album_chunks),
            verses=chunk_vs, images=chunk_imgs,
            landscape=album_land, artwork=artwork,
            monogram=base_monogram,
        )
    pdf.save(path)
    return len(pdf.pages)


def export_book_pdf(
    tree: FamilyTree,
    path: str | Path,
    book_format: str = DEFAULT_BOOK_FORMAT,
    fit_mode: str = "auto",
    view: str = "all",
    focus_id: str | None = None,
    theme_name: str = "Klassisch",
    bg_color: str | None = None,
    layout_style: str = "classic",
    artwork: str | None = None,
    connector_style: str | None = None,
    custom_title: str | None = None,
    motto: str | None = None,
    include_memories: bool = True,
    min_readable_scale: float = MIN_READABLE_SCALE,
) -> int:
    """Exportiert den Stammbaum als Familienbuch-PDF im gewählten Buchformat (BOOK_FORMATS).

    Unterstützt dynamische Lesbarkeits-Anpassung (fit_mode):
    - ``"auto"``: passt Abstände dynamisch an und teilt große Bäume formatabhängig
      so auf Seiten auf, dass jede Seite 100% lesbar bleibt.
    - ``"single_page"``: komprimiert Abstände intelligent, um den gesamten Baum
      möglichst groß und lesbar auf einer einzelnen Seite darzustellen.
    - ``"generations"``: formatabhängige Generationen-Aufteilung mit Breiten-Schutz.
    - ``"tile"``: Poster-Kacheln mit Schnittmarken im gewählten Buchformat.

    Gibt die Anzahl erzeugter PDF-Seiten zurück.
    """
    fmt = get_book_format(book_format)
    size = (float(fmt["width_pt"]), float(fmt["height_pt"]))
    margin = float(fmt["margin_pt"])
    theme = get_theme(theme_name)
    eff_motto = motto if motto is not None else (theme.get("motto") or "")

    title = custom_title or "Familienstammbaum"
    if not custom_title and focus_id and view != "all":
        p = tree.get_person(focus_id)
        if p:
            title += f" – {p.full_name()}"

    if view == "hourglass" and focus_id and focus_id in tree.persons:
        sub = tree
    else:
        sub = tree.subtree(focus_id, view)
        _sync_family_verses(sub, tree)

    has_any_memories = False
    if include_memories:
        vs, imgs = _collect_page_verses_and_images(sub)
        has_any_memories = bool(vs or imgs)

    avail_w, avail_h = compute_printable_tree_area(
        size,
        margin=margin,
        has_motto=bool(eff_motto),
        has_memories=has_any_memories,
    )

    eff_fit = (fit_mode or "auto").strip().lower()
    if eff_fit == "tile":
        _, lay = _resolve_view_and_tree(tree, view, focus_id, layout_style=layout_style)
        return render_tree_to_pdf(
            sub,
            lay,
            path,
            size,
            mode="tile",
            theme_name=theme_name,
            margin=margin,
            title=title,
            bg_color=bg_color,
            landscape=False,
            artwork=artwork,
            connector_style=connector_style,
            auto_orient=False,
            motto=motto,
            include_memories=include_memories,
            fixed_orientation=True,
        )

    if eff_fit == "single_page" or view in ("ancestors", "hourglass"):
        dyn_layout, _metrics = layout_dynamic(
            sub,
            sub.root_ids,
            avail_w=avail_w,
            avail_h=avail_h,
            view=view,
            focus_id=focus_id,
            layout_style=layout_style,
            min_readable_scale=min_readable_scale,
            allow_ultra_compact=True,
        )
        return render_tree_to_pdf(
            sub,
            dyn_layout,
            path,
            size,
            mode="fit",
            theme_name=theme_name,
            margin=margin,
            title=title,
            bg_color=bg_color,
            landscape=False,
            artwork=artwork,
            connector_style=connector_style,
            auto_orient=False,
            motto=motto,
            include_memories=include_memories,
            fixed_orientation=True,
        )

    strategy = "generations" if eff_fit == "generations" else "auto"
    raw_pages = split_tree_into_pages(
        sub,
        sub.root_ids,
        avail_w=avail_w,
        avail_h=avail_h,
        layout_style=layout_style,
        min_readable_scale=min_readable_scale,
        strategy=strategy,
    )
    slices = _normalize_page_slices(raw_pages, sub, title, layout_style=layout_style)
    if not slices:
        dyn_layout, _ = layout_dynamic(
            sub,
            sub.root_ids,
            avail_w=avail_w,
            avail_h=avail_h,
            view=view,
            focus_id=focus_id,
            layout_style=layout_style,
            min_readable_scale=min_readable_scale,
            allow_ultra_compact=True,
        )
        return render_tree_to_pdf(
            sub,
            dyn_layout,
            path,
            size,
            mode="fit",
            theme_name=theme_name,
            margin=margin,
            title=title,
            bg_color=bg_color,
            landscape=False,
            artwork=artwork,
            connector_style=connector_style,
            auto_orient=False,
            motto=motto,
            include_memories=include_memories,
            fixed_orientation=True,
        )

    return _render_slices_to_pdf(
        slices,
        tree,
        path,
        size=size,
        theme_name=theme_name,
        title=title,
        bg_color=bg_color,
        margin=margin,
        landscape=False,
        auto_orient=False,
        artwork=artwork,
        connector_style=connector_style,
        motto=motto,
        eff_memories=include_memories,
        fixed_orientation=True,
    )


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
    include_memories: bool | None = None,
    book_format: str | None = None,
    fit_mode: str | None = None,
) -> int:
    """Exportiert eine Ansicht als PDF in 4 Modi: fit, smart_branches, generations, tile.

    Wird ``book_format`` angegeben (Key oder Label aus ``BOOK_FORMATS``), erfolgt der
    Export direkt über den formatabhängigen, dynamisch lesbaren Buch-Exporter.
    """
    if book_format is not None:
        eff_fit = fit_mode or {
            "fit": "single_page",
            "smart_branches": "auto",
            "generations": "generations",
            "tile": "tile",
        }.get(mode, "auto")
        eff_mem = (
            eff_fit in ("auto", "generations")
            if include_memories is None
            else bool(include_memories)
        )
        return export_book_pdf(
            tree,
            path,
            book_format=book_format,
            fit_mode=eff_fit,
            view=view,
            focus_id=focus_id,
            theme_name=theme_name,
            bg_color=bg_color,
            layout_style=layout_style,
            artwork=artwork,
            connector_style=connector_style,
            custom_title=custom_title,
            motto=motto,
            include_memories=eff_mem,
        )

    sub, layout = _resolve_view_and_tree(tree, view, focus_id, layout_style=layout_style)
    size = custom_size if custom_size else PAGE_SIZES.get(page_label, (595.0, 842.0))
    title = custom_title or "Familienstammbaum"
    if not custom_title and focus_id and view != "all":
        p = tree.get_person(focus_id)
        if p:
            title += f" – {p.full_name()}"

    eff_memories = (
        mode in ("smart_branches", "generations")
        if include_memories is None
        else bool(include_memories)
    )

    if mode in ("smart_branches", "generations"):
        theme = get_theme(theme_name)
        eff_motto = motto if motto is not None else (theme.get("motto") or "")
        use_land = _should_use_landscape(layout, landscape, auto_orient)
        eff_size = (max(size), min(size)) if use_land else size
        has_any_mem = False
        if eff_memories:
            vs, imgs = _collect_page_verses_and_images(sub)
            has_any_mem = bool(vs or imgs)
        avail_w, avail_h = compute_printable_tree_area(
            eff_size, margin=30.0, has_motto=bool(eff_motto), has_memories=has_any_mem
        )
        strategy = "generations" if mode == "generations" else "auto"
        slices: list[tuple[str, str, FamilyTree, Layout]] = []
        try:
            raw = split_tree_into_pages(
                sub,
                sub.root_ids,
                avail_w=avail_w,
                avail_h=avail_h,
                layout_style=layout_style,
                strategy=strategy,
            )
            slices = _normalize_page_slices(raw, sub, title, layout_style=layout_style)
        except Exception:
            slices = []

        if slices:
            return _render_slices_to_pdf(
                slices,
                tree,
                path,
                size=size,
                theme_name=theme_name,
                title=title,
                bg_color=bg_color,
                margin=30.0,
                landscape=landscape,
                auto_orient=auto_orient,
                artwork=artwork,
                connector_style=connector_style,
                motto=motto,
                eff_memories=eff_memories,
                fixed_orientation=False,
            )

        # Fallback auf saubere Einzel-Übersichtsseite
        return render_tree_to_pdf(
            sub, layout, path, size, mode="fit", theme_name=theme_name,
            title=title, bg_color=bg_color, landscape=landscape,
            artwork=artwork, connector_style=connector_style,
            auto_orient=auto_orient, motto=motto, include_memories=eff_memories,
        )

    if mode == "fit" and sub.persons:
        theme = get_theme(theme_name)
        eff_motto = motto if motto is not None else (theme.get("motto") or "")
        use_land = _should_use_landscape(layout, landscape, auto_orient)
        eff_size = (max(size), min(size)) if use_land else size
        avail_w, avail_h = compute_printable_tree_area(
            eff_size, margin=30.0, has_motto=bool(eff_motto), has_memories=eff_memories
        )
        layout, _ = layout_dynamic(
            sub,
            sub.root_ids,
            avail_w=avail_w,
            avail_h=avail_h,
            view=view,
            focus_id=focus_id,
            layout_style=layout_style,
            allow_ultra_compact=True,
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
        include_memories=eff_memories,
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


def _svg_edge_badge(
    cx: float,
    cy: float,
    label: str,
    edge_col: str,
    theme: dict,
    bold: bool = True,
    is_couple: bool = False,
) -> list[str]:
    heart_sz = 8.4 if is_couple else 0.0
    heart_space = (heart_sz + 5.0) if is_couple else 0.0
    pill_w = max(32.0, len(label) * 6.4 + 14.0 + heart_space)
    pill_h = 18.5
    fw = ' font-weight="bold"' if bold else ""
    shadow_col = _blend_hex(theme["bg"], theme.get("box_shadow") or edge_col, 0.58)
    out = [
        f'    <rect x="{cx - pill_w / 2 + 1.3:.1f}" y="{cy - pill_h / 2 + 1.3:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="{pill_h / 2:.1f}" '
        f'fill="{shadow_col}" />',
        f'    <rect x="{cx - pill_w / 2:.1f}" y="{cy - pill_h / 2:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="{pill_h / 2:.1f}" '
        f'fill="{theme["box_fill"]}" stroke="{edge_col}" stroke-width="1.1" />',
    ]
    if is_couple:
        hx = cx - pill_w / 2.0 + 7.0 + heart_sz * 0.4
        out.append(_svg_heart(hx, cy - 0.3, heart_sz, fill=edge_col))
    text_cx = cx + heart_space * 0.42
    out.append(
        f'    <text x="{text_cx:.1f}" y="{cy + 3.6:.1f}" text-anchor="middle" '
        f'font-family="Segoe UI, Helvetica, Arial, sans-serif" font-size="10.5"{fw} fill="{edge_col}">{html_escape(label)}</text>'
    )
    return out


def _svg_legend(y_top: float, width: float, theme: dict) -> list[str]:
    items = [
        ("Verheiratet", "solid", theme.get("couple_married", theme["accent"])),
        ("Unverheiratet/Eltern", "dashed", theme.get("couple_unmarried", theme["accent"])),
        ("Geschieden", "dotted", theme.get("couple_divorced", theme["line"])),
        ("Adoptiert", "dashed", theme.get("line", "#666666")),
        ("Zwillinge", "twin", theme.get("accent", theme["line"])),
    ]
    box_w = min(width - 48.0, 568.0)
    box_h = 24.0
    card_rad = float(theme.get("card_radius", 8.0))
    leg_rad = 0.0 if card_rad <= 0.0 else box_h / 2.0
    legend_bg = theme.get("header_bg", theme["box_fill"])
    shadow_col = _blend_hex(theme["bg"], theme.get("box_shadow") or theme["line"], 0.65)
    out = [
        f'  <rect x="26" y="{y_top + 2.0:.1f}" width="{box_w:.1f}" height="{box_h:.1f}" rx="{leg_rad:.1f}" fill="{shadow_col}" />',
        f'  <rect x="24" y="{y_top:.1f}" width="{box_w:.1f}" height="{box_h:.1f}" rx="{leg_rad:.1f}" '
        f'fill="{legend_bg}" stroke="{theme["line"]}" stroke-width="0.9" />',
    ]
    cur_x = 36.0
    mid_y = y_top + box_h / 2.0
    for label, style, col in items:
        item_w = 22.0 + len(label) * 5.6 + 14.0
        if cur_x + item_w > 24.0 + box_w - 6.0:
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
    accent = theme["accent"]
    art = _effective_artwork(theme, artwork)
    eff_conn = _effective_connector_style(theme, connector_style)
    eff_motto = motto if motto is not None else (theme.get("motto") or "")
    sub, layout = _resolve_view_and_tree(tree, view, focus_id, layout_style=layout_style)

    header_h = 70.0 if eff_motto else 56.0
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
    banner_h = 54.0 if eff_motto else 40.0
    hdr_rad = 0.0 if card_rad <= 0.0 else min(10.0, card_rad * 0.85)
    if header_bg:
        hdr_shadow = _blend_hex(fill_bg, theme.get("box_shadow") or theme["line"], 0.70)
        lines.append(
            f'  <rect x="26.5" y="12.5" width="{w - 48:.0f}" height="{banner_h:.0f}" rx="{hdr_rad:.1f}" fill="{hdr_shadow}" />'
        )
        lines.append(
            f'  <rect x="24" y="10" width="{w - 48:.0f}" height="{banner_h:.0f}" rx="{hdr_rad:.1f}" fill="{header_bg}" stroke="{theme["line"]}" stroke-width="0.9" />'
        )
        if not theme.get("is_dark"):
            hi_hdr = _blend_hex(header_bg, "#fffef9", 0.65)
            lines.append(
                f'  <rect x="25.5" y="11.5" width="{w - 51:.0f}" height="{banner_h - 3:.0f}" rx="{max(0.0, hdr_rad - 1.5):.1f}" fill="none" stroke="{hi_hdr}" stroke-width="0.6" />'
            )
        if card_rad > 0.0 and art != "minimal":
            stitch_hdr = _blend_hex(header_bg, ornament, 0.50)
            lines.append(
                f'  <rect x="27.5" y="13.5" width="{w - 55:.0f}" height="{banner_h - 7:.0f}" rx="{max(0.0, hdr_rad - 2.5):.1f}" fill="none" stroke="{stitch_hdr}" stroke-width="0.6" stroke-dasharray="3,3" />'
            )

    cx = w / 2.0
    title_y = 33.0 if eff_motto else 36.0
    approx_tw = len(title) * 9.6
    flourish_col = _blend_hex(theme["line"], ornament, 0.45)
    leaf_col = _blend_hex(header_bg or fill_bg, accent, 0.35)
    left_start = 66.0 if monogram and w >= 280.0 else 42.0
    right_end = w - 42.0
    left_end = cx - approx_tw / 2.0 - 14.0
    right_start = cx + approx_tw / 2.0 + 14.0
    fy = title_y - 5.0
    if left_end - left_start > 22.0:
        mlx = (left_start + left_end) / 2.0
        lines.append(
            f'  <path d="M {left_start:.1f} {fy:.1f} C {mlx - 10:.1f} {fy - 5:.1f}, {mlx + 10:.1f} {fy + 4:.1f}, {left_end:.1f} {fy:.1f}" '
            f'fill="none" stroke="{flourish_col}" stroke-width="1.1" stroke-linecap="round" />'
        )
        lines.append(f'  <ellipse cx="{left_end - 10:.1f}" cy="{fy - 3.0:.1f}" rx="4.5" ry="2.0" fill="{leaf_col}" transform="rotate(-24 {left_end - 10:.1f} {fy - 3.0:.1f})" />')
        lines.append(f'  <circle cx="{left_end + 4:.1f}" cy="{fy:.1f}" r="2.2" fill="{accent}" />')
    if right_end - right_start > 22.0:
        mrx = (right_start + right_end) / 2.0
        lines.append(
            f'  <path d="M {right_start:.1f} {fy:.1f} C {mrx - 10:.1f} {fy + 4:.1f}, {mrx + 10:.1f} {fy - 5:.1f}, {right_end:.1f} {fy:.1f}" '
            f'fill="none" stroke="{flourish_col}" stroke-width="1.1" stroke-linecap="round" />'
        )
        lines.append(f'  <ellipse cx="{right_start + 10:.1f}" cy="{fy - 3.0:.1f}" rx="4.5" ry="2.0" fill="{leaf_col}" transform="rotate(24 {right_start + 10:.1f} {fy - 3.0:.1f})" />')
        lines.append(f'  <circle cx="{right_start - 4:.1f}" cy="{fy:.1f}" r="2.2" fill="{accent}" />')

    if w >= 280.0 and (monogram or art != "minimal"):
        emb_cx = 46.0
        emb_cy = 10.0 + banner_h / 2.0
        emb_r = 13.5 if art != "minimal" else 12.0
        emb_bg = _blend_hex(header_bg or fill_bg, ornament, 0.24)
        crest_uri = None
        if art != "minimal":
            crest_uri = _load_heritage_asset_data_uri("crest.png", max_px=128, opacity=1.0)
            if not crest_uri:
                crest_uri = _load_heritage_asset_data_uri("book_cover_art.png", max_px=128, opacity=1.0)
        lines.append(f'  <circle cx="{emb_cx:.1f}" cy="{emb_cy:.1f}" r="{emb_r:.1f}" fill="{emb_bg}" stroke="{accent}" stroke-width="1.2" />')
        if crest_uri:
            clip_r = emb_r - 1.6
            lines.append(f'  <clipPath id="clip-header-crest"><circle cx="{emb_cx:.1f}" cy="{emb_cy:.1f}" r="{clip_r:.1f}" /></clipPath>')
            lines.append(
                f'  <image x="{emb_cx - clip_r:.1f}" y="{emb_cy - clip_r:.1f}" width="{clip_r * 2:.1f}" height="{clip_r * 2:.1f}" '
                f'href="{crest_uri}" preserveAspectRatio="xMidYMid slice" clip-path="url(#clip-header-crest)" opacity="0.98" />'
            )
            lines.append(f'  <circle cx="{emb_cx:.1f}" cy="{emb_cy:.1f}" r="{emb_r:.1f}" fill="none" stroke="{accent}" stroke-width="1.2" />')
            lines.append(f'  <circle cx="{emb_cx:.1f}" cy="{emb_cy:.1f}" r="{emb_r - 1.8:.1f}" fill="none" stroke="{ornament}" stroke-width="0.6" />')
        elif monogram:
            lines.append(f'  <circle cx="{emb_cx:.1f}" cy="{emb_cy:.1f}" r="{emb_r - 2.6:.1f}" fill="none" stroke="{ornament}" stroke-width="0.7" />')
            lines.append(
                f'  <text x="{emb_cx:.1f}" y="{emb_cy + 4.0:.1f}" text-anchor="middle" '
                f'font-family="Georgia, Times New Roman, serif" font-size="11" font-weight="bold" fill="{theme["text"]}">{html_escape(monogram)}</text>'
            )

    lines.append(
        f'  <text x="{cx:.1f}" y="{title_y:.1f}" text-anchor="middle" font-family="Georgia, Times New Roman, serif" '
        f'font-size="18.5" font-weight="bold" fill="{theme["text"]}">{html_escape(title)}</text>'
    )
    if eff_motto:
        lines.append(
            f'  <text x="{cx:.1f}" y="{title_y + 18:.1f}" text-anchor="middle" font-family="Georgia, Times New Roman, serif" '
            f'font-size="11.5" font-style="italic" fill="{theme["subtext"]}">{html_escape(str(eff_motto))}</text>'
        )
    lines.append(f'  <g transform="translate(0, {header_h:.0f})">')

    # Verbindungslinien (Kurven oder orthogonal) mit hellem Halo + Knospenpunkte an Kurvengabeln
    badge_lines: list[str] = []
    fork_buds: dict[tuple[int, int], tuple[float, float, str]] = {}
    consumed_edges: set[int] = set()
    if eff_conn == "curved" and layout.edges:
        curved_groups, consumed_edges = _group_curved_bus_edges(layout.edges)
        for sx, sy, ex, ey, src_edge in curved_groups:
            my = (sy + ey) / 2.0
            edge_col = _edge_color(src_edge, theme)
            edge_style = getattr(src_edge, "style", "solid") or "solid"
            lines.extend(_svg_cubic_elements(sx, sy, sx, my, ex, my, ex, ey, fill_bg, 1.6 + 3.0, style="solid"))
            lines.extend(_svg_cubic_elements(sx, sy, sx, my, ex, my, ex, ey, edge_col, 1.6, style=edge_style))
            fork_buds.setdefault((round(sx * 2), round(sy * 2)), (sx, sy, edge_col))
            if src_edge.label:
                badge_lines.extend(_svg_edge_badge((sx + ex) / 2.0, my, src_edge.label, edge_col, theme, bold=False, is_couple=False))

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
            if e.kind == "twin":
                fork_buds.setdefault((round(e.x1 * 2), round(e.y1 * 2)), (e.x1, e.y1, edge_col))
        else:
            lines.extend(_svg_line_elements(e.x1, e.y1, e.x2, e.y2, fill_bg, sw + 3.0, style="solid"))
            lines.extend(_svg_line_elements(e.x1, e.y1, e.x2, e.y2, edge_col, sw, style=edge_style))

        if e.label:
            mx = (e.x1 + e.x2) / 2.0
            if e.kind == "couple":
                my = (e.y1 + e.y2) / 2.0 - 13.0
                badge_lines.extend(_svg_edge_badge(mx, my, e.label, edge_col, theme, bold=True, is_couple=True))
            elif e.kind == "twin":
                badge_lines.extend(_svg_edge_badge(e.x1, e.y1, e.label, edge_col, theme, bold=True, is_couple=False))
            else:
                my = (e.y1 + e.y2) / 2.0
                badge_lines.extend(_svg_edge_badge(mx, my, e.label, edge_col, theme, bold=False, is_couple=False))

    for bx, by, bcol in fork_buds.values():
        lines.append(f'    <circle cx="{bx:.1f}" cy="{by:.1f}" r="4.0" fill="{fill_bg}" />')
        lines.append(f'    <circle cx="{bx:.1f}" cy="{by:.1f}" r="2.6" fill="{bcol}" />')

    # Personen-Karten
    photo_uri_cache: dict[str, str | None] = {}
    is_dark = bool(theme.get("is_dark"))
    for node_idx, n in enumerate(layout.nodes):
        p = sub.get_person(n.person_id)
        if not p:
            continue
        left = n.x - BOX_W / 2
        top = n.y - BOX_H / 2
        card_fill = theme.get(p.gender, theme["diverse"]) if p.gender in ("m", "f") else theme["diverse"]
        bar_key = {"m": "male_bar", "f": "female_bar"}.get(p.gender, "diverse_bar")
        bar_color = theme.get(bar_key, theme["accent"])
        shadow = theme.get("box_shadow")
        r = 0.0 if card_rad <= 0.0 else min(max(3.0, card_rad), 16.0)
        hi_col = _blend_hex(card_fill, "#fffef9", 0.72)

        text_y_offset = 0.0
        content_left = left + 8.0

        if shadow:
            outer_shadow = _blend_hex(fill_bg, shadow, 0.52)
            lines.append(f'    <rect x="{left + 4.2:.1f}" y="{top + 4.2:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" fill="{outer_shadow}" />')
            lines.append(f'    <rect x="{left + 2.2:.1f}" y="{top + 2.2:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" fill="{shadow}" />')

        if card_style == "modern":
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.2" />'
            )
            if not is_dark:
                lines.append(
                    f'    <rect x="{left + 1.4:.1f}" y="{top + 1.4:.1f}" width="{BOX_W - 2.8:.1f}" height="{BOX_H - 2.8:.1f}" rx="{max(0.0, r - 1.4):.1f}" '
                    f'fill="none" stroke="{hi_col}" stroke-width="0.7" />'
                )
            bar_r = 0.0 if r <= 0.0 else 3.0
            lines.append(
                f'    <rect x="{left + 1.5:.1f}" y="{top + 3.0:.1f}" width="6.5" height="{BOX_H - 6.0:.1f}" rx="{bar_r:.1f}" fill="{bar_color}" />'
            )
            content_left = left + 10.0
        elif card_style == "banner":
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.4" />'
            )
            if not is_dark:
                lines.append(
                    f'    <rect x="{left + 1.4:.1f}" y="{top + 1.4:.1f}" width="{BOX_W - 2.8:.1f}" height="{BOX_H - 2.8:.1f}" rx="{max(0.0, r - 1.4):.1f}" '
                    f'fill="none" stroke="{hi_col}" stroke-width="0.7" />'
                )
            banner_r = 0.0 if r <= 0.0 else min(r, 5.0)
            lines.append(
                f'    <rect x="{left + 0.8:.1f}" y="{top:.1f}" width="{BOX_W - 1.6:.1f}" height="10" rx="{banner_r:.1f}" fill="{bar_color}" />'
            )
            dot_col = _blend_hex(card_fill, accent, 0.55)
            lines.append(f'    <circle cx="{left + 5.5:.1f}" cy="{top + BOX_H - 5.5:.1f}" r="1.5" fill="{dot_col}" />')
            lines.append(f'    <circle cx="{left + BOX_W - 5.5:.1f}" cy="{top + BOX_H - 5.5:.1f}" r="1.5" fill="{dot_col}" />')
            content_left = left + 6.0
            text_y_offset = 5.0
        elif card_style in ("double_border", "ornate"):
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.5" />'
            )
            if not is_dark:
                lines.append(
                    f'    <rect x="{left + 1.4:.1f}" y="{top + 1.4:.1f}" width="{BOX_W - 2.8:.1f}" height="{BOX_H - 2.8:.1f}" rx="{max(0.0, r - 1.4):.1f}" '
                    f'fill="none" stroke="{hi_col}" stroke-width="0.7" />'
                )
            in_r = 0.0 if r <= 0.0 else max(2.0, r - 3.0)
            lines.append(
                f'    <rect x="{left + 4:.1f}" y="{top + 4:.1f}" width="{BOX_W - 8:.1f}" height="{BOX_H - 8:.1f}" rx="{in_r:.1f}" '
                f'fill="none" stroke="{accent}" stroke-width="0.9" />'
            )
            dr = 2.4 if card_style == "ornate" else 1.8
            for (dx, dy) in ((left + 6, top + 6), (left + BOX_W - 6, top + 6), (left + 6, top + BOX_H - 6), (left + BOX_W - 6, top + BOX_H - 6)):
                lines.append(f'    <circle cx="{dx:.1f}" cy="{dy:.1f}" r="{dr:.1f}" fill="{accent}" />')
            bar_r = 0.0 if r <= 0.0 else 1.9
            lines.append(
                f'    <rect x="{left + 5:.1f}" y="{top + 5:.1f}" width="3.8" height="{BOX_H - 10:.1f}" rx="{bar_r:.1f}" fill="{bar_color}" />'
            )
            content_left = left + 11.0
        else:
            lines.append(
                f'    <rect x="{left:.1f}" y="{top:.1f}" width="{BOX_W:.1f}" height="{BOX_H:.1f}" rx="{r:.1f}" '
                f'fill="{card_fill}" stroke="{theme["box_outline"]}" stroke-width="1.4" />'
            )
            if not is_dark:
                lines.append(
                    f'    <rect x="{left + 1.4:.1f}" y="{top + 1.4:.1f}" width="{BOX_W - 2.8:.1f}" height="{BOX_H - 2.8:.1f}" rx="{max(0.0, r - 1.4):.1f}" '
                    f'fill="none" stroke="{hi_col}" stroke-width="0.7" />'
                )
            bar_r = 0.0 if r <= 0.0 else 2.5
            lines.append(
                f'    <rect x="{left + 1.5:.1f}" y="{top + 3.0:.1f}" width="5.5" height="{BOX_H - 6.0:.1f}" rx="{bar_r:.1f}" fill="{bar_color}" />'
            )
            dot_col = _blend_hex(card_fill, accent, 0.50)
            lines.append(f'    <circle cx="{left + BOX_W - 5.5:.1f}" cy="{top + 5.5:.1f}" r="1.4" fill="{dot_col}" />')
            lines.append(f'    <circle cx="{left + BOX_W - 5.5:.1f}" cy="{top + BOX_H - 5.5:.1f}" r="1.4" fill="{dot_col}" />')
            content_left = left + 9.0

        # Kreisförmiges Porträt (Base64 + clipPath) ODER Doppelring-Monogramm-Medaillon
        av_r = 15.0
        av_cx = content_left + av_r + 3.0
        av_cy = n.y + text_y_offset
        uri: str | None = None
        if p.photo:
            if p.photo not in photo_uri_cache:
                photo_uri_cache[p.photo] = _image_to_data_uri(p.photo, max_px=160)
            uri = photo_uri_cache[p.photo]

        if uri:
            clip_id = f"clip-avatar-{node_idx}"
            lines.append(f'    <circle cx="{av_cx:.1f}" cy="{av_cy:.1f}" r="{av_r + 2.0:.1f}" fill="{_blend_hex(card_fill, bar_color, 0.18)}" />')
            lines.append(f'    <clipPath id="{clip_id}"><circle cx="{av_cx:.1f}" cy="{av_cy:.1f}" r="{av_r:.1f}" /></clipPath>')
            lines.append(
                f'    <image x="{av_cx - av_r:.1f}" y="{av_cy - av_r:.1f}" width="{av_r * 2:.1f}" height="{av_r * 2:.1f}" '
                f'href="{uri}" preserveAspectRatio="xMidYMid slice" clip-path="url(#{clip_id})" />'
            )
            lines.append(f'    <circle cx="{av_cx:.1f}" cy="{av_cy:.1f}" r="{av_r:.1f}" fill="none" stroke="{bar_color}" stroke-width="1.6" />')
        else:
            av_fill = _blend_hex(card_fill, bar_color, 0.22)
            inner_ring = _blend_hex(card_fill, bar_color, 0.45)
            init_col = theme["text"] if is_dark else bar_color
            lines.append(f'    <circle cx="{av_cx:.1f}" cy="{av_cy:.1f}" r="{av_r:.1f}" fill="{av_fill}" stroke="{bar_color}" stroke-width="1.2" />')
            lines.append(f'    <circle cx="{av_cx:.1f}" cy="{av_cy:.1f}" r="{av_r - 2.6:.1f}" fill="none" stroke="{inner_ring}" stroke-width="0.7" />')
            lines.append(
                f'    <text x="{av_cx:.1f}" y="{av_cy + 4.0:.1f}" text-anchor="middle" '
                f'font-family="Georgia, Times New Roman, serif" font-size="11" font-weight="bold" fill="{init_col}">{html_escape(_person_initials(p))}</text>'
            )

        text_left = av_cx + av_r + 5.0
        text_w = max((left + BOX_W - 6.0) - text_left, 80.0)
        text_x = text_left + text_w / 2.0

        birth_sub = _person_name_changes(p)
        life = p.life_span()
        bplace = (getattr(p, "birth_place", "") or "").strip()
        name_lines = _wrap_name_lines(p.full_name(), text_w, 11.5)
        ny = n.y + text_y_offset

        serif_ff = "Georgia, Times New Roman, serif"
        sans_ff = "Segoe UI, Helvetica, Arial, sans-serif"

        if len(name_lines) == 2 and birth_sub:
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 15:.1f}" text-anchor="middle" font-family="{serif_ff}" font-size="11" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[0])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 2:.1f}" text-anchor="middle" font-family="{serif_ff}" font-size="11" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[1])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 11:.1f}" text-anchor="middle" font-family="{serif_ff}" font-size="9" font-style="italic" fill="{theme["subtext"]}">{html_escape(birth_sub)}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 23:.1f}" text-anchor="middle" font-family="{sans_ff}" font-size="9.5" fill="{theme["subtext"]}">{html_escape(life)}</text>')
        elif len(name_lines) == 2:
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 11:.1f}" text-anchor="middle" font-family="{serif_ff}" font-size="11.5" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[0])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 3:.1f}" text-anchor="middle" font-family="{serif_ff}" font-size="11.5" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[1])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 19:.1f}" text-anchor="middle" font-family="{sans_ff}" font-size="9.5" fill="{theme["subtext"]}">{html_escape(life)}</text>')
        elif birth_sub:
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 12:.1f}" text-anchor="middle" font-family="{serif_ff}" font-size="11.5" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[0])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 4:.1f}" text-anchor="middle" font-family="{serif_ff}" font-size="9.2" font-style="italic" fill="{theme["subtext"]}">{html_escape(birth_sub)}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 19:.1f}" text-anchor="middle" font-family="{sans_ff}" font-size="9.5" fill="{theme["subtext"]}">{html_escape(life)}</text>')
        elif bplace:
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 11:.1f}" text-anchor="middle" font-family="{serif_ff}" font-size="11.5" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[0])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 5:.1f}" text-anchor="middle" font-family="{sans_ff}" font-size="9.5" fill="{theme["subtext"]}">{html_escape(life)}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 19:.1f}" text-anchor="middle" font-family="{sans_ff}" font-size="8.8" fill="{theme["subtext"]}">{html_escape(_truncate_text(bplace, text_w, 8.8))}</text>')
        else:
            lines.append(f'    <text x="{text_x:.1f}" y="{ny - 5:.1f}" text-anchor="middle" font-family="{serif_ff}" font-size="11.5" font-weight="bold" fill="{theme["text"]}">{html_escape(name_lines[0])}</text>')
            lines.append(f'    <text x="{text_x:.1f}" y="{ny + 14:.1f}" text-anchor="middle" font-family="{sans_ff}" font-size="9.5" fill="{theme["subtext"]}">{html_escape(life)}</text>')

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
                f'font-family="{sans_ff}" font-size="8.5" font-weight="bold" fill="{badge_fg}">{html_escape(str(page_ref))}</text>'
            )

    # Edge-Badges (Hochzeitsdatum, Zwillinge, ...) erst nach den Karten -> immer sichtbar
    lines.extend(badge_lines)
    lines.append("  </g>")
    lines.extend(_svg_legend(h - legend_h + 6.0, w, theme))
    lines.append("</svg>")
    out = Path(path)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


from .htmlexport import export_familienbuch_html, export_html  # noqa: E402, F401


