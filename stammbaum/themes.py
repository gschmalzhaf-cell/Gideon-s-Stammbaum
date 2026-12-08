"""Design-Themes für Gideon's Stammbaum (werden von GUI und PDF-Export genutzt)."""

from __future__ import annotations

THEMES = {
    "Klassisch": {
        "bg": "#f7f3e9",
        "box_fill": "#ffffff",
        "box_outline": "#5a4a2f",
        "text": "#2b2b2b",
        "subtext": "#6b6b6b",
        "line": "#8a7a5a",
        "accent": "#b08d57",
        "male": "#dce9f7",
        "female": "#f7dce4",
        "diverse": "#e8e2f4",
    },
    "Modern": {
        "bg": "#1e2430",
        "box_fill": "#2c3546",
        "box_outline": "#5b7ba6",
        "text": "#eef2f7",
        "subtext": "#9fb0c3",
        "line": "#5b7ba6",
        "accent": "#4fc3f7",
        "male": "#274a66",
        "female": "#5c3049",
        "diverse": "#3f3a5c",
    },
    "Natur": {
        "bg": "#eef5e8",
        "box_fill": "#ffffff",
        "box_outline": "#4a6b3a",
        "text": "#24331c",
        "subtext": "#5f7355",
        "line": "#7a9a6a",
        "accent": "#6a994e",
        "male": "#d9e8d0",
        "female": "#f3e4c8",
        "diverse": "#e4e0f0",
    },
    "Elegant": {
        "bg": "#faf7f2",
        "box_fill": "#fffdf8",
        "box_outline": "#8c6d4f",
        "text": "#3d2f23",
        "subtext": "#8a7a68",
        "line": "#b39b7d",
        "accent": "#9a6b3f",
        "male": "#e3e9f2",
        "female": "#f2e4e0",
        "diverse": "#eae4ef",
    },
}

DEFAULT_THEME = "Klassisch"


def get_theme(name: str) -> dict:
    return THEMES.get(name, THEMES[DEFAULT_THEME])


# Seitenformate in PDF-Punkten (1 pt = 1/72 Zoll)
PAGE_SIZES = {
    "Poster A0 (841×1189 mm)": (2384.0, 3370.0),
    "Poster A1 (594×841 mm)": (1684.0, 2384.0),
    "Poster A2 (420×594 mm)": (1190.0, 1684.0),
    "Poster A3 (297×420 mm)": (842.0, 1190.0),
    "Buch A4 (210×297 mm)": (595.0, 842.0),
    "Buch A5 (148×210 mm)": (420.0, 595.0),
    "Buch US-Letter": (612.0, 792.0),
}
