"""Gideon's Stammbaum – Familienbaum-Software."""

from __future__ import annotations

import sys
from pathlib import Path

__version__ = "1.8.0"
__app_name__ = "Gideon's Stammbaum"


def resource_path(relative: str | Path) -> Path:
    """Löst gebündelte Ressourcen (assets/, examples/) für Dev-Modus und PyInstaller auf.

    Prüft in gefrorenen Builds zuerst ``sys._MEIPASS`` (PyInstaller ``--onefile``
    und ``--onedir`` ``_internal/``), danach das Verzeichnis neben der ausführbaren
    Datei und fällt im Entwicklermodus auf das Projektwurzelverzeichnis zurück.
    """
    rel = Path(relative)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / rel
        if candidate.exists():
            return candidate
    if getattr(sys, "frozen", False):
        exe_candidate = Path(sys.executable).resolve().parent / rel
        if exe_candidate.exists():
            return exe_candidate
    return Path(__file__).resolve().parent.parent / rel


def asset_path(filename: str) -> Path | None:
    """Liefert den Pfad zu einer Datei in ``assets/``, falls vorhanden, sonst ``None``."""
    if not filename:
        return None
    p = resource_path(Path("assets") / filename)
    return p if p.is_file() else None


def list_assets(
    extensions: tuple[str, ...] = (".png", ".ico", ".jpg", ".jpeg", ".webp", ".svg"),
) -> list[Path]:
    """Listet alle vorhandenen Bild-/Icon-Dateien im ``assets/``-Verzeichnis auf."""
    assets_dir = resource_path("assets")
    if not assets_dir.is_dir():
        return []
    exts = {e.lower() for e in extensions}
    return sorted(
        p for p in assets_dir.iterdir() if p.is_file() and p.suffix.lower() in exts
    )

