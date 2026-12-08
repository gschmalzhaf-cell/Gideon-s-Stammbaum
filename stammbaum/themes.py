"""Design-Themes und Seitenformate für Gideon's Stammbaum (GUI, PDF und SVG)."""

from __future__ import annotations

THEMES = {
    "Klassisch": {
        "bg": "#f7f3e9",
        "box_fill": "#ffffff",
        "box_outline": "#5a4a2f",
        "box_shadow": "#ddd5c3",
        "text": "#2b2b2b",
        "subtext": "#6b6b6b",
        "line": "#8a7a5a",
        "accent": "#b08d57",
        "male": "#dce9f7",
        "female": "#f7dce4",
        "diverse": "#e8e2f4",
        "male_bar": "#4a7eb5",
        "female_bar": "#c25b7c",
        "diverse_bar": "#7c68b0",
    },
    "Modern": {
        "bg": "#1e2430",
        "box_fill": "#2c3546",
        "box_outline": "#5b7ba6",
        "box_shadow": "#141922",
        "text": "#eef2f7",
        "subtext": "#9fb0c3",
        "line": "#6c8db8",
        "accent": "#4fc3f7",
        "male": "#274a66",
        "female": "#5c3049",
        "diverse": "#3f3a5c",
        "male_bar": "#4fc3f7",
        "female_bar": "#f06292",
        "diverse_bar": "#b39ddb",
    },
    "Natur": {
        "bg": "#eef5e8",
        "box_fill": "#ffffff",
        "box_outline": "#4a6b3a",
        "box_shadow": "#d2e2c7",
        "text": "#24331c",
        "subtext": "#5f7355",
        "line": "#6e8f5e",
        "accent": "#588157",
        "male": "#d9e8d0",
        "female": "#f3e4c8",
        "diverse": "#e4e0f0",
        "male_bar": "#4f772d",
        "female_bar": "#bc6c25",
        "diverse_bar": "#6d597a",
    },
    "Elegant": {
        "bg": "#faf7f2",
        "box_fill": "#fffdf8",
        "box_outline": "#8c6d4f",
        "box_shadow": "#e6ddd0",
        "text": "#3d2f23",
        "subtext": "#8a7a68",
        "line": "#b39b7d",
        "accent": "#9a6b3f",
        "male": "#e3e9f2",
        "female": "#f2e4e0",
        "diverse": "#eae4ef",
        "male_bar": "#526d96",
        "female_bar": "#a6635c",
        "diverse_bar": "#7b6888",
    },
    "Pergament": {
        "bg": "#efe3c8",
        "box_fill": "#fbf5e6",
        "box_outline": "#704c24",
        "box_shadow": "#d6c39c",
        "text": "#362312",
        "subtext": "#6e5338",
        "line": "#8c6438",
        "accent": "#a44a21",
        "male": "#e5dec9",
        "female": "#f1ddd1",
        "diverse": "#e8dfea",
        "male_bar": "#6c584c",
        "female_bar": "#a44a21",
        "diverse_bar": "#7d5a70",
    },
    "Ozean": {
        "bg": "#eef4f8",
        "box_fill": "#ffffff",
        "box_outline": "#2c5f7c",
        "box_shadow": "#cfe0eb",
        "text": "#173242",
        "subtext": "#4e6d80",
        "line": "#4c809e",
        "accent": "#0077b6",
        "male": "#d7ecf7",
        "female": "#fce2ea",
        "diverse": "#e2e6f7",
        "male_bar": "#0077b6",
        "female_bar": "#c95b7a",
        "diverse_bar": "#5a67b0",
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

MM_TO_PT = 72.0 / 25.4
