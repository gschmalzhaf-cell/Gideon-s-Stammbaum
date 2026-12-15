"""Design-Themes, Beziehungs-Visualisierung und Seitenformate für Gideon's Stammbaum."""

from __future__ import annotations

import re

RELATION_VISUALS = {
    "married": {
        "label_de": "Verheiratet",
        "label_en": "Married",
        "symbol": "oo",
        "pdf_symbol": "oo",
        "dashed": False,
    },
    "unmarried": {
        "label_de": "Unverheiratet / Eltern",
        "label_en": "Unmarried / Co-parents",
        "symbol": "♥",
        "pdf_symbol": "~",
        "dashed": True,
    },
    "partnership": {
        "label_de": "Lebenspartnerschaft",
        "label_en": "Partnership",
        "symbol": "∞",
        "pdf_symbol": "=",
        "dashed": False,
    },
    "divorced": {
        "label_de": "Geschieden",
        "label_en": "Divorced",
        "symbol": "o|o",
        "pdf_symbol": "o|o",
        "dashed": True,
    },
    "separated": {
        "label_de": "Getrennt",
        "label_en": "Separated",
        "symbol": "o/o",
        "pdf_symbol": "o/o",
        "dashed": True,
    },
    "widowed": {
        "label_de": "Verwitwet",
        "label_en": "Widowed",
        "symbol": "†",
        "pdf_symbol": "†",
        "dashed": False,
    },
}

ARTWORK_STYLES: list[str] = [
    "botanical",
    "watercolor",
    "floral",
    "vintage",
    "celestial",
    "festlich",
    "minimal",
]

LAYOUT_STYLES: dict[str, str] = {
    "classic": "Klassisch (oben → unten)",
    "tree_up": "Lebensbaum (Wurzeln unten → Krone oben)",
    "horizontal": "Kompakt quer (links → rechts, ideal für Hochformat)",
    "radial": "Fächer / Kreis-Stammbaum",
}

LAYOUT_STYLES_EN: dict[str, str] = {
    "classic": "Classic (top → bottom)",
    "tree_up": "Tree of Life (roots bottom → crown top)",
    "horizontal": "Compact Horizontal (left → right, ideal for portrait)",
    "radial": "Fan / Radial Family Tree",
}

_VALID_CARD_STYLES = {"classic", "modern", "double_border", "banner", "ornate"}
_VALID_CONNECTOR_STYLES = {"curved", "orthogonal"}
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_COLOR_KEYS = {
    "bg",
    "box_fill",
    "box_outline",
    "box_shadow",
    "text",
    "subtext",
    "line",
    "accent",
    "male",
    "female",
    "diverse",
    "male_bar",
    "female_bar",
    "diverse_bar",
    "couple_married",
    "couple_unmarried",
    "couple_divorced",
    "header_bg",
    "ornament_color",
    "ui_bg",
    "ui_surface",
    "ui_surface_alt",
    "ui_border",
    "ui_text",
    "ui_muted",
    "ui_accent",
    "ui_accent_fg",
}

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
        "card_style": "classic",
        "couple_married": "#b08d57",
        "couple_unmarried": "#5c8a72",
        "couple_divorced": "#b5524c",
        "header_bg": "#ede5d2",
        "is_dark": False,
        "ui_bg": "#f2ecdf",
        "ui_surface": "#fbf8f2",
        "ui_surface_alt": "#ebe2cf",
        "ui_border": "#d5c8ae",
        "ui_text": "#2b251c",
        "ui_muted": "#6b6050",
        "ui_accent": "#9c7943",
        "ui_accent_fg": "#ffffff",
        "artwork": "vintage",
        "connector_style": "curved",
        "card_radius": 8.0,
        "ornament_color": "#dfd4bc",
        "motto": "",
        "monogram": "",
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
        "card_style": "modern",
        "couple_married": "#4fc3f7",
        "couple_unmarried": "#81c784",
        "couple_divorced": "#e57373",
        "header_bg": "#252d3d",
        "is_dark": True,
        "ui_bg": "#181d27",
        "ui_surface": "#232a38",
        "ui_surface_alt": "#2d3648",
        "ui_border": "#3b475e",
        "ui_text": "#eef2f7",
        "ui_muted": "#9fb0c3",
        "ui_accent": "#4fc3f7",
        "ui_accent_fg": "#0f1722",
        "artwork": "minimal",
        "connector_style": "orthogonal",
        "card_radius": 5.0,
        "ornament_color": "#34455e",
        "motto": "",
        "monogram": "",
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
        "card_style": "banner",
        "couple_married": "#588157",
        "couple_unmarried": "#bc6c25",
        "couple_divorced": "#a44a3f",
        "header_bg": "#dfecd4",
        "is_dark": False,
        "ui_bg": "#e6f0de",
        "ui_surface": "#f7fbf4",
        "ui_surface_alt": "#dcebd1",
        "ui_border": "#bfd4b2",
        "ui_text": "#202e19",
        "ui_muted": "#566b4c",
        "ui_accent": "#4a7349",
        "ui_accent_fg": "#ffffff",
        "artwork": "botanical",
        "connector_style": "curved",
        "card_radius": 11.0,
        "ornament_color": "#c6d9bc",
        "motto": "",
        "monogram": "",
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
        "card_style": "double_border",
        "couple_married": "#9a6b3f",
        "couple_unmarried": "#6c8c7b",
        "couple_divorced": "#a64d4d",
        "header_bg": "#f2ebe0",
        "is_dark": False,
        "ui_bg": "#f3ede3",
        "ui_surface": "#fdfbf7",
        "ui_surface_alt": "#ebe2d4",
        "ui_border": "#d8cbb8",
        "ui_text": "#36291e",
        "ui_muted": "#7a6b5a",
        "ui_accent": "#8c5e34",
        "ui_accent_fg": "#ffffff",
        "artwork": "vintage",
        "connector_style": "curved",
        "card_radius": 8.0,
        "ornament_color": "#e3d7c6",
        "motto": "",
        "monogram": "",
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
        "card_style": "ornate",
        "couple_married": "#a44a21",
        "couple_unmarried": "#5e7a52",
        "couple_divorced": "#8f2d2d",
        "header_bg": "#e4d3ae",
        "is_dark": False,
        "ui_bg": "#e8d9b8",
        "ui_surface": "#f7efdc",
        "ui_surface_alt": "#dfcca3",
        "ui_border": "#c7b084",
        "ui_text": "#332010",
        "ui_muted": "#694e34",
        "ui_accent": "#9c441c",
        "ui_accent_fg": "#ffffff",
        "artwork": "vintage",
        "connector_style": "curved",
        "card_radius": 7.0,
        "ornament_color": "#d9c49e",
        "motto": "",
        "monogram": "",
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
        "card_style": "banner",
        "couple_married": "#0077b6",
        "couple_unmarried": "#2a9d8f",
        "couple_divorced": "#c94c5a",
        "header_bg": "#dceaf2",
        "is_dark": False,
        "ui_bg": "#e3eef5",
        "ui_surface": "#f7fbfe",
        "ui_surface_alt": "#d5e6f0",
        "ui_border": "#b6d1e0",
        "ui_text": "#142c3b",
        "ui_muted": "#4b697c",
        "ui_accent": "#0077b6",
        "ui_accent_fg": "#ffffff",
        "artwork": "watercolor",
        "connector_style": "curved",
        "card_radius": 11.0,
        "ornament_color": "#c7e0ed",
        "motto": "",
        "monogram": "",
    },
    "Königlich": {
        "bg": "#f6f1e7",
        "box_fill": "#fffdf7",
        "box_outline": "#7a1f3d",
        "box_shadow": "#dcd2be",
        "text": "#1d2238",
        "subtext": "#5c5360",
        "line": "#8c7248",
        "accent": "#c59b43",
        "male": "#e4e9f5",
        "female": "#f6e3e8",
        "diverse": "#ece4f4",
        "male_bar": "#1f3566",
        "female_bar": "#7a1f3d",
        "diverse_bar": "#5e3c78",
        "card_style": "ornate",
        "couple_married": "#c59b43",
        "couple_unmarried": "#3a6b6e",
        "couple_divorced": "#9e2a3b",
        "header_bg": "#ebe1ce",
        "is_dark": False,
        "ui_bg": "#efe8da",
        "ui_surface": "#fcf9f2",
        "ui_surface_alt": "#e6dcc8",
        "ui_border": "#cfc0a4",
        "ui_text": "#1d2238",
        "ui_muted": "#5c5360",
        "ui_accent": "#7a1f3d",
        "ui_accent_fg": "#ffffff",
        "artwork": "vintage",
        "connector_style": "curved",
        "card_radius": 7.0,
        "ornament_color": "#decba8",
        "motto": "",
        "monogram": "",
    },
    "Aquarell": {
        "bg": "#f9f6fb",
        "box_fill": "#ffffff",
        "box_outline": "#9a82b5",
        "box_shadow": "#e7dff0",
        "text": "#332c3d",
        "subtext": "#746982",
        "line": "#a291b8",
        "accent": "#e08d79",
        "male": "#dff3ec",
        "female": "#fde8df",
        "diverse": "#ece3f7",
        "male_bar": "#5ea897",
        "female_bar": "#e08d79",
        "diverse_bar": "#9575cd",
        "card_style": "modern",
        "couple_married": "#e08d79",
        "couple_unmarried": "#5ea897",
        "couple_divorced": "#c76b7c",
        "header_bg": "#f1eaf7",
        "is_dark": False,
        "ui_bg": "#f3edf8",
        "ui_surface": "#fdfbfe",
        "ui_surface_alt": "#eae0f2",
        "ui_border": "#d4c5e3",
        "ui_text": "#312a3b",
        "ui_muted": "#6f647d",
        "ui_accent": "#8b6bb0",
        "ui_accent_fg": "#ffffff",
        "artwork": "watercolor",
        "connector_style": "curved",
        "card_radius": 12.0,
        "ornament_color": "#e2d4ef",
        "motto": "",
        "monogram": "",
    },
    "Nachthimmel": {
        "bg": "#111629",
        "box_fill": "#1d2540",
        "box_outline": "#c9a84c",
        "box_shadow": "#090c18",
        "text": "#f2efe4",
        "subtext": "#a6b1cc",
        "line": "#d4b45c",
        "accent": "#e6c665",
        "male": "#203354",
        "female": "#3d2645",
        "diverse": "#2b2a4d",
        "male_bar": "#6495ed",
        "female_bar": "#d97aa6",
        "diverse_bar": "#9f8be6",
        "card_style": "double_border",
        "couple_married": "#e6c665",
        "couple_unmarried": "#6fd1b8",
        "couple_divorced": "#e06c75",
        "header_bg": "#182038",
        "is_dark": True,
        "ui_bg": "#0d1222",
        "ui_surface": "#171f38",
        "ui_surface_alt": "#212b4a",
        "ui_border": "#334066",
        "ui_text": "#f2efe4",
        "ui_muted": "#a6b1cc",
        "ui_accent": "#e6c665",
        "ui_accent_fg": "#111629",
        "artwork": "celestial",
        "connector_style": "curved",
        "card_radius": 9.0,
        "ornament_color": "#2a355c",
        "motto": "",
        "monogram": "",
    },
    "Kirschblüte": {
        "bg": "#fdf2f5",
        "box_fill": "#fffafb",
        "box_outline": "#b84a62",
        "box_shadow": "#f0d4dc",
        "text": "#231f20",
        "subtext": "#6b555b",
        "line": "#c97488",
        "accent": "#c83e5b",
        "male": "#e8eff5",
        "female": "#fde3ea",
        "diverse": "#f2e6f5",
        "male_bar": "#4a6d8c",
        "female_bar": "#c83e5b",
        "diverse_bar": "#8e5b96",
        "card_style": "banner",
        "couple_married": "#c83e5b",
        "couple_unmarried": "#5c8f76",
        "couple_divorced": "#8c3240",
        "header_bg": "#f9e3e9",
        "is_dark": False,
        "ui_bg": "#fae8ed",
        "ui_surface": "#fff9fb",
        "ui_surface_alt": "#f5d8e0",
        "ui_border": "#e3bcc7",
        "ui_text": "#261c1f",
        "ui_muted": "#6b555b",
        "ui_accent": "#c83e5b",
        "ui_accent_fg": "#ffffff",
        "artwork": "floral",
        "connector_style": "curved",
        "card_radius": 12.0,
        "ornament_color": "#f5cad6",
        "motto": "",
        "monogram": "",
    },
    "Bauhaus": {
        "bg": "#fafafa",
        "box_fill": "#ffffff",
        "box_outline": "#1a1a1a",
        "box_shadow": "#e0e0e0",
        "text": "#111111",
        "subtext": "#555555",
        "line": "#2b2b2b",
        "accent": "#d9381e",
        "male": "#e3ecf7",
        "female": "#fce6e2",
        "diverse": "#faf1d6",
        "male_bar": "#1d4e9e",
        "female_bar": "#d9381e",
        "diverse_bar": "#d9a01e",
        "card_style": "modern",
        "couple_married": "#1d4e9e",
        "couple_unmarried": "#d9a01e",
        "couple_divorced": "#d9381e",
        "header_bg": "#f0f0f0",
        "is_dark": False,
        "ui_bg": "#f2f2f2",
        "ui_surface": "#ffffff",
        "ui_surface_alt": "#e8e8e8",
        "ui_border": "#cccccc",
        "ui_text": "#111111",
        "ui_muted": "#555555",
        "ui_accent": "#d9381e",
        "ui_accent_fg": "#ffffff",
        "artwork": "minimal",
        "connector_style": "orthogonal",
        "card_radius": 3.0,
        "ornament_color": "#e5e5e5",
        "motto": "",
        "monogram": "",
    },
    "Antik-Urkunde": {
        "bg": "#e8dab8",
        "box_fill": "#f6ecd2",
        "box_outline": "#6e4e27",
        "box_shadow": "#cbb98f",
        "text": "#2e1e0f",
        "subtext": "#63492c",
        "line": "#7d5b32",
        "accent": "#9c6b30",
        "male": "#e6ddc3",
        "female": "#eedbcc",
        "diverse": "#e7decb",
        "male_bar": "#5c4a32",
        "female_bar": "#8c4a2f",
        "diverse_bar": "#6e5347",
        "card_style": "ornate",
        "couple_married": "#9c6b30",
        "couple_unmarried": "#526e49",
        "couple_divorced": "#802b24",
        "header_bg": "#dccaa1",
        "is_dark": False,
        "ui_bg": "#e0d0aa",
        "ui_surface": "#f3e7c9",
        "ui_surface_alt": "#d6c295",
        "ui_border": "#bda577",
        "ui_text": "#2e1e0f",
        "ui_muted": "#63492c",
        "ui_accent": "#8c5e28",
        "ui_accent_fg": "#ffffff",
        "artwork": "vintage",
        "connector_style": "orthogonal",
        "card_radius": 4.0,
        "ornament_color": "#d4c094",
        "motto": "",
        "monogram": "",
    },
    "Lebensbaum": {
        "bg": "#f8f4ea",
        "box_fill": "#fffdf8",
        "box_outline": "#5c7a56",
        "box_shadow": "#dde2d2",
        "text": "#263322",
        "subtext": "#5d6e58",
        "line": "#728f67",
        "accent": "#c48b47",
        "male": "#dfebd8",
        "female": "#f7e6d6",
        "diverse": "#eae5f2",
        "male_bar": "#587d52",
        "female_bar": "#c47d52",
        "diverse_bar": "#7f6c96",
        "card_style": "banner",
        "couple_married": "#c48b47",
        "couple_unmarried": "#587d52",
        "couple_divorced": "#b0584d",
        "header_bg": "#ece6d6",
        "is_dark": False,
        "ui_bg": "#f0ebde",
        "ui_surface": "#fcfaf3",
        "ui_surface_alt": "#e4decb",
        "ui_border": "#c9c4b0",
        "ui_text": "#243020",
        "ui_muted": "#5a6b55",
        "ui_accent": "#587d52",
        "ui_accent_fg": "#ffffff",
        "artwork": "botanical",
        "connector_style": "curved",
        "card_radius": 12.0,
        "ornament_color": "#c5d7bd",
        "motto": "",
        "monogram": "",
    },
    "Familienfest": {
        "bg": "#fffaf0",
        "box_fill": "#ffffff",
        "box_outline": "#d97c65",
        "box_shadow": "#f0dfd1",
        "text": "#2f2926",
        "subtext": "#756861",
        "line": "#5da298",
        "accent": "#e57a5e",
        "male": "#d9f0ec",
        "female": "#fde3db",
        "diverse": "#fdf2cc",
        "male_bar": "#3f968b",
        "female_bar": "#e57a5e",
        "diverse_bar": "#d9a63a",
        "card_style": "modern",
        "couple_married": "#e57a5e",
        "couple_unmarried": "#3f968b",
        "couple_divorced": "#c2555a",
        "header_bg": "#faeedb",
        "is_dark": False,
        "ui_bg": "#faf2e4",
        "ui_surface": "#fffdf9",
        "ui_surface_alt": "#f3e5cf",
        "ui_border": "#e3ccb3",
        "ui_text": "#2f2926",
        "ui_muted": "#756861",
        "ui_accent": "#e06d50",
        "ui_accent_fg": "#ffffff",
        "artwork": "watercolor",
        "connector_style": "curved",
        "card_radius": 13.0,
        "ornament_color": "#f7d6c4",
        "motto": "",
        "monogram": "",
    },
    # Design-System "Chronik & Aquarell": warmes Archivpapier, Sepia-Tinte,
    # Salbeigrün, Terrakotta-Akzent, scharfe Ecken, Aquarell-Vignetten
    "Chronik & Aquarell": {
        "bg": "#FCF9F2",
        "box_fill": "#FFFFFF",
        "box_outline": "#D0C4BC",
        "box_shadow": "#EBE8E1",
        "text": "#2A231D",
        "subtext": "#4D453F",
        "line": "#7F756F",
        "accent": "#A04028",
        "male": "#D4E8CE",
        "female": "#EEE0D6",
        "diverse": "#F0EEE7",
        "male_bar": "#51634F",
        "female_bar": "#A04028",
        "diverse_bar": "#7F756F",
        "card_style": "classic",
        "couple_married": "#A04028",
        "couple_unmarried": "#51634F",
        "couple_divorced": "#BA1A1A",
        "header_bg": "#F0EEE7",
        "is_dark": False,
        "ui_bg": "#F6F3EC",
        "ui_surface": "#FFFFFF",
        "ui_surface_alt": "#F0EEE7",
        "ui_border": "#D0C4BC",
        "ui_text": "#1C1C18",
        "ui_muted": "#4D453F",
        "ui_accent": "#A04028",
        "ui_accent_fg": "#FFFFFF",
        "artwork": "watercolor",
        "connector_style": "curved",
        "card_radius": 0.0,
        "ornament_color": "#D0C4BC",
        "motto": "",
        "monogram": "",
    },
    "Bilderbuch": {
        "bg": "#fbf4e6",
        "box_fill": "#fffdf7",
        "box_outline": "#7a5a42",
        "box_shadow": "#e6d6bc",
        "text": "#2f241c",
        "subtext": "#726052",
        "line": "#6d8a68",
        "accent": "#d46b50",
        "male": "#dcece0",
        "female": "#fbe4dc",
        "diverse": "#ece4f5",
        "male_bar": "#528260",
        "female_bar": "#d46b50",
        "diverse_bar": "#876ba6",
        "card_style": "banner",
        "couple_married": "#d46b50",
        "couple_unmarried": "#528260",
        "couple_divorced": "#b85552",
        "header_bg": "#f3e7d1",
        "is_dark": False,
        "ui_bg": "#f4ead8",
        "ui_surface": "#fdf8ee",
        "ui_surface_alt": "#eadcc3",
        "ui_border": "#d6c3a5",
        "ui_text": "#2f241c",
        "ui_muted": "#705e4f",
        "ui_accent": "#c95f44",
        "ui_accent_fg": "#ffffff",
        "artwork": "botanical",
        "connector_style": "curved",
        "card_radius": 15.0,
        "ornament_color": "#d4e0c8",
        "motto": "",
        "monogram": "",
    },
    "Kuschelig": {
        "bg": "#f8eee4",
        "box_fill": "#fffbf6",
        "box_outline": "#7c5844",
        "box_shadow": "#e3d0be",
        "text": "#33231b",
        "subtext": "#785f51",
        "line": "#997161",
        "accent": "#c8745b",
        "male": "#dcebe7",
        "female": "#fce3dc",
        "diverse": "#f5e7d3",
        "male_bar": "#53867c",
        "female_bar": "#c8745b",
        "diverse_bar": "#c49248",
        "card_style": "double_border",
        "couple_married": "#c8745b",
        "couple_unmarried": "#53867c",
        "couple_divorced": "#a84c4c",
        "header_bg": "#efdfcf",
        "is_dark": False,
        "ui_bg": "#f1e3d5",
        "ui_surface": "#fcf6ef",
        "ui_surface_alt": "#e8d5c3",
        "ui_border": "#d4bca7",
        "ui_text": "#33231b",
        "ui_muted": "#755c4e",
        "ui_accent": "#bf684f",
        "ui_accent_fg": "#ffffff",
        "artwork": "floral",
        "connector_style": "curved",
        "card_radius": 14.0,
        "ornament_color": "#edd0c4",
        "motto": "",
        "monogram": "",
    },
}

DEFAULT_THEME = "Bilderbuch"


def get_theme(name: str) -> dict:
    return THEMES.get(name, THEMES[DEFAULT_THEME])


def _select_base_theme(spec: dict) -> dict:
    base_name = spec.get("base_theme")
    if isinstance(base_name, str) and base_name in THEMES:
        return THEMES[base_name]
    if spec.get("is_dark") is True:
        if spec.get("artwork") == "minimal":
            return THEMES["Modern"]
        return THEMES["Nachthimmel"]
    artwork_defaults = {
        "botanical": "Lebensbaum",
        "watercolor": "Familienfest",
        "floral": "Kirschblüte",
        "vintage": "Klassisch",
        "celestial": "Nachthimmel",
        "minimal": "Bauhaus",
    }
    artwork = spec.get("artwork")
    if isinstance(artwork, str) and artwork in artwork_defaults:
        return THEMES[artwork_defaults[artwork]]
    return THEMES[DEFAULT_THEME]


def register_custom_theme(name: str, spec: dict) -> str:
    """Registriert ein benutzerdefiniertes Theme sicher in THEMES.

    Fehlende Farb-, Karten- oder UI-Chrome-Schlüssel werden automatisch aus einem
    passenden Basis-Theme ergänzt und Farbwerte auf gültiges ``#rrggbb``-Format
    geprüft. Gibt den registrierten Theme-Namen zurück.
    """
    clean_name = str(name).strip() if name is not None else ""
    if not clean_name:
        clean_name = "Benutzerdefiniert"
    raw = spec if isinstance(spec, dict) else {}
    merged = dict(_select_base_theme(raw))

    for key, val in raw.items():
        if key == "base_theme":
            continue
        if key in _COLOR_KEYS:
            if isinstance(val, str) and _HEX_COLOR_RE.match(val.strip()):
                merged[key] = val.strip().lower()
        elif key == "is_dark":
            if isinstance(val, bool):
                merged[key] = val
        elif key == "artwork":
            if isinstance(val, str) and val.strip() in ARTWORK_STYLES:
                merged[key] = val.strip()
        elif key == "connector_style":
            if isinstance(val, str) and val.strip() in _VALID_CONNECTOR_STYLES:
                merged[key] = val.strip()
        elif key == "card_style":
            if isinstance(val, str) and val.strip() in _VALID_CARD_STYLES:
                merged[key] = val.strip()
        elif key == "card_radius":
            try:
                radius = float(val)
                merged[key] = max(0.0, min(24.0, radius))
            except (TypeError, ValueError):
                pass
        elif key in ("motto", "monogram"):
            if val is not None:
                merged[key] = str(val).strip()

    THEMES[clean_name] = merged
    return clean_name


def shift_hex(hex_color: str, delta: int) -> str:
    """Verschiebt einen #rrggbb-Farbwert um delta (-255..+255) für Hover-/Active-Zustände."""
    s = (hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return hex_color
    try:
        r = max(0, min(255, int(s[0:2], 16) + delta))
        g = max(0, min(255, int(s[2:4], 16) + delta))
        b = max(0, min(255, int(s[4:6], 16) + delta))
        return f"#{r:02x}{g:02x}{b:02x}"
    except ValueError:
        return hex_color


def blend_hex(c1: str, c2: str, t: float) -> str:
    """Mischt zwei #rrggbb-Farben linear (t=0 -> c1, t=1 -> c2)."""
    s1 = (c1 or "").strip().lstrip("#")
    s2 = (c2 or "").strip().lstrip("#")
    if len(s1) != 6:
        return c2 if len(s2) == 6 else "#cccccc"
    if len(s2) != 6:
        return c1
    ratio = max(0.0, min(1.0, float(t)))
    try:
        r1, g1, b1 = int(s1[0:2], 16), int(s1[2:4], 16), int(s1[4:6], 16)
        r2, g2, b2 = int(s2[0:2], 16), int(s2[2:4], 16), int(s2[4:6], 16)
        r = max(0, min(255, int(round(r1 + (r2 - r1) * ratio))))
        g = max(0, min(255, int(round(g1 + (g2 - g1) * ratio))))
        b = max(0, min(255, int(round(b1 + (b2 - b1) * ratio))))
        return f"#{r:02x}{g:02x}{b:02x}"
    except ValueError:
        return c1


def contrast_text_color(bg_hex: str) -> str:
    """Liefert eine kontrastreiche Textfarbe (#ffffff oder #1f1a16) für einen Hintergrund."""
    s = (bg_hex or "").strip().lstrip("#")
    if len(s) != 6:
        return "#1c1c1c"
    try:
        r = int(s[0:2], 16) / 255.0
        g = int(s[2:4], 16) / 255.0
        b = int(s[4:6], 16) / 255.0
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        return "#ffffff" if lum < 0.58 else "#1f1a16"
    except ValueError:
        return "#1c1c1c"


def theme_supports_heritage_art(theme: dict) -> bool:
    """Gibt True zurück, wenn das Theme florale/botanische Heritage-Illustrationen harmonisch trägt."""
    artwork = str(theme.get("artwork", "minimal") or "minimal")
    return artwork != "minimal"


def get_theme_tokens(name_or_theme: str | dict) -> dict[str, object]:
    """Liefert abgeleitete Design-Tokens (GUI, Anzeige & Export) für ein Theme.

    Mutiert ``THEMES`` nicht und funktioniert auch für benutzerdefinierte KI-Themes.
    """
    theme = dict(name_or_theme) if isinstance(name_or_theme, dict) else dict(get_theme(name_or_theme))
    is_dark = bool(theme.get("is_dark", False))
    bg = str(theme.get("bg", "#fbf4e6"))
    box_fill = str(theme.get("box_fill", "#fffdf7"))
    accent = str(theme.get("accent", "#d46b50"))
    line = str(theme.get("line", "#6d8a68"))
    orn = str(theme.get("ornament_color") or theme.get("box_shadow") or "#d4e0c8")
    ui_surface = str(theme.get("ui_surface", box_fill))
    ui_surface_alt = str(theme.get("ui_surface_alt", theme.get("header_bg", "#eadcc3")))
    ui_border = str(theme.get("ui_border", line))
    ui_accent = str(theme.get("ui_accent", accent))

    artwork = str(theme.get("artwork", "minimal") or "minimal")
    wm_opacity = 0.0 if artwork == "minimal" else (0.11 if is_dark else 0.14)
    orn_opacity = 0.0 if artwork == "minimal" else (0.42 if is_dark else 0.62)

    return {
        "is_dark": is_dark,
        "surface_tint": blend_hex(ui_surface, ui_accent, 0.08 if is_dark else 0.05),
        "accent_soft": blend_hex(bg, accent, 0.22 if is_dark else 0.14),
        "border_soft": blend_hex(bg, ui_border, 0.65),
        "card_highlight": blend_hex(box_fill, "#ffffff", 0.14 if is_dark else 0.65),
        "badge_bg": blend_hex(box_fill, accent, 0.22 if is_dark else 0.14),
        "badge_fg": str(theme.get("text", "#2f241c")),
        "focus_ring": blend_hex(bg, accent, 0.72),
        "edge_highlight": blend_hex(line, accent, 0.65),
        "minimap_bg": blend_hex(ui_surface, bg, 0.55),
        "minimap_border": ui_border,
        "minimap_viewport": ui_accent,
        "ornament_tint": blend_hex(bg, orn, 0.50),
        "watermark_opacity": wm_opacity,
        "ornament_opacity": orn_opacity,
        "supports_heritage_art": artwork != "minimal",
    }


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
