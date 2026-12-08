"""Portabler ZIP-Bundle-Export und -Import (.stammbaum.zip).

Packt den Stammbaum (tree.json), optionale Ansichtsmetadaten (meta.json)
sowie alle referenzierten Fotos, Dokumente und Hintergrundbilder in ein
einzelnes ZIP-Archiv mit relativen ``media/``-Pfaden.
"""

from __future__ import annotations

import json
import re
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath

from .model import FamilyTree


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[\\/\x00]+", "_", name).strip()
    if not cleaned or cleaned in (".", ".."):
        return "file"
    return cleaned


def _unique_media_name(original_name: str, used: set[str]) -> str:
    safe = _safe_filename(original_name)
    p = Path(safe)
    stem = p.stem or "file"
    suffix = p.suffix
    candidate = safe
    idx = 1
    while candidate.lower() in used:
        candidate = f"{stem}_{idx}{suffix}"
        idx += 1
    used.add(candidate.lower())
    return candidate


def _validate_zip_member(info: zipfile.ZipInfo, extract_root: Path) -> Path:
    """Validiert einen ZIP-Eintrag gegen Zip-Slip und Symlink-Ausbrüche."""
    filename = info.filename
    if not filename or "\x00" in filename:
        raise ValueError(f"Ungültiger Archivpfad: {filename!r}")
    norm = filename.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise ValueError(f"Absoluter Archivpfad nicht erlaubt (Zip-Slip): {filename}")
    parts = PurePosixPath(norm).parts
    if any(part == ".." for part in parts):
        raise ValueError(f"Unsicherer Archivpfad (Zip-Slip): {filename}")

    mode = info.external_attr >> 16
    if mode and stat.S_ISLNK(mode):
        raise ValueError(f"Symlinks im Archiv sind nicht erlaubt: {filename}")

    dest = (extract_root / Path(*parts)).resolve()
    if dest != extract_root and not dest.is_relative_to(extract_root):
        raise ValueError(f"Unsicherer Archivpfad (Zip-Slip): {filename}")
    return dest


def export_bundle(
    tree: FamilyTree,
    zip_path: str | Path,
    bg_image: str | None = None,
    metadata: dict | None = None,
) -> Path:
    """Exportiert einen Stammbaum samt aller Medien als portables ZIP-Bundle."""
    out_path = Path(zip_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cloned = tree.clone()
    meta: dict = dict(metadata) if metadata else {}

    source_to_rel: dict[Path, str] = {}
    used_names: set[str] = set()

    def register_media(raw_path: str) -> str:
        if not raw_path:
            return ""
        src = Path(raw_path)
        if not src.is_file():
            return raw_path
        resolved = src.resolve()
        if resolved in source_to_rel:
            return source_to_rel[resolved]
        fname = _unique_media_name(src.name, used_names)
        rel = f"media/{fname}"
        source_to_rel[resolved] = rel
        return rel

    for person in cloned.persons.values():
        if person.photo:
            person.photo = register_media(person.photo)
        if person.documents:
            person.documents = [register_media(doc) for doc in person.documents]
        for ev in getattr(person, "events", []):
            if getattr(ev, "images", None):
                ev.images = [register_media(img) for img in ev.images]

    for fam in cloned.families.values():
        for ev in getattr(fam, "events", []):
            if getattr(ev, "images", None):
                ev.images = [register_media(img) for img in ev.images]

    effective_bg = bg_image if bg_image is not None else meta.get("bg_image")
    if isinstance(effective_bg, str) and effective_bg:
        meta["bg_image"] = register_media(effective_bg)
    elif bg_image is not None:
        meta["bg_image"] = ""

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        tree_bytes = json.dumps(cloned.to_dict(), ensure_ascii=False, indent=2).encode("utf-8")
        zf.writestr("tree.json", tree_bytes)
        if meta:
            meta_bytes = json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8")
            zf.writestr("meta.json", meta_bytes)
        for src_file, rel_path in source_to_rel.items():
            zf.write(src_file, arcname=rel_path)

    return out_path


def import_bundle(
    zip_path: str | Path,
    extract_dir: str | Path,
) -> tuple[FamilyTree, dict]:
    """Entpackt ein ZIP-Bundle sicher und löst relative ``media/``-Pfade auf."""
    archive_path = Path(zip_path)
    extract_root = Path(extract_dir).resolve()
    extract_root.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(archive_path, "r") as zf:
        validated: list[tuple[zipfile.ZipInfo, Path]] = []
        for info in zf.infolist():
            dest = _validate_zip_member(info, extract_root)
            validated.append((info, dest))

        for info, dest in validated:
            if info.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)

    tree_file = extract_root / "tree.json"
    if not tree_file.is_file():
        raise ValueError("Bundle enthält keine tree.json.")
    tree = FamilyTree.load(tree_file)

    meta_file = extract_root / "meta.json"
    meta: dict = {}
    if meta_file.is_file():
        loaded_meta = json.loads(meta_file.read_text(encoding="utf-8"))
        if isinstance(loaded_meta, dict):
            meta = loaded_meta

    def resolve_media(raw_path: str) -> str:
        if not raw_path:
            return ""
        norm = raw_path.replace("\\", "/")
        if norm.startswith("media/"):
            parts = PurePosixPath(norm).parts
            if any(part == ".." for part in parts):
                raise ValueError(f"Unsicherer Medienpfad: {raw_path}")
            candidate = (extract_root / Path(*parts)).resolve()
            if not candidate.is_relative_to(extract_root):
                raise ValueError(f"Unsicherer Medienpfad: {raw_path}")
            return str(candidate)
        return raw_path

    for person in tree.persons.values():
        if person.photo:
            person.photo = resolve_media(person.photo)
        if person.documents:
            person.documents = [resolve_media(doc) for doc in person.documents]

    if isinstance(meta.get("bg_image"), str) and meta["bg_image"]:
        meta["bg_image"] = resolve_media(meta["bg_image"])

    return tree, meta
