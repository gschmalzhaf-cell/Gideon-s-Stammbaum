"""Datenmodell für Gideon's Stammbaum.

Personen und Familien werden als JSON gespeichert. Datumsangaben sind
Freitext (z. B. "12.03.1950" oder "März 1950"), für Sortierung und
Altersberechnung wird zusätzlich ein ISO-Schlüssel (YYYY-MM-DD, YYYY-MM
bzw. YYYY) abgeleitet, sofern das Datum maschinenlesbar ist.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from dataclasses import dataclass, field, asdict
from functools import lru_cache
from pathlib import Path

EVENT_KINDS = [
    "Geburt",
    "Tod",
    "Hochzeit",
    "Scheidung",
    "Adoption",
    "Verlobung",
    "Umzug",
    "Taufe",
    "Konfirmation",
    "Beruf",
    "Lebensweisheit",
    "Sonstiges",
]

GENDER_LABELS = {"m": "männlich", "f": "weiblich", "d": "divers"}

RELATION_TYPES = [
    "married",
    "unmarried",
    "partnership",
    "divorced",
    "separated",
    "widowed",
]

CHILD_RELATION_TYPES = [
    "biological",
    "adopted",
    "foster",
    "step",
]

_MONTH_MAP = {
    "januar": 1, "jan": 1, "january": 1,
    "februar": 2, "feb": 2, "february": 2,
    "märz": 3, "maerz": 3, "mrz": 3, "mar": 3, "march": 3,
    "april": 4, "apr": 4,
    "mai": 5, "may": 5,
    "juni": 6, "jun": 6, "june": 6,
    "juli": 7, "jul": 7, "july": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10, "oct": 10, "october": 10,
    "november": 11, "nov": 11,
    "dezember": 12, "dez": 12, "dec": 12, "december": 12,
}


def new_id() -> str:
    return uuid.uuid4().hex[:12]


_DATE_QUALIFIER_RE = re.compile(
    r"^(?:(?:ca\.?|um|etwa|vor|nach|abt\.?|bef\.?|aft\.?)\s+|~\s*)",
    re.IGNORECASE,
)


def _valid_ymd(year: int, month: int | None = None, day: int | None = None) -> bool:
    if year < 1 or year > 9999:
        return False
    if month is not None and not (1 <= month <= 12):
        return False
    if day is not None and not (1 <= day <= 31):
        return False
    return True


@lru_cache(maxsize=4096)
def date_sort_key(date_text: str) -> str:
    """Leitet aus einem Freitext-Datum einen sortierbaren Schlüssel ab.

    Unterstützt "YYYY-MM-DD", "YYYY.MM.DD", "YYYY/MM/DD", "DD.MM.YYYY",
    "DD. Monat YYYY", "Monat YYYY" sowie "YYYY" (optional mit vorangestellten
    Genealogie-Zusätzen wie "ca.", "um", "vor", "nach", "etwa", "~").
    Unbekannte oder ungültige Formate liefern "".
    """
    if not date_text or not isinstance(date_text, str):
        return ""
    text = _DATE_QUALIFIER_RE.sub("", date_text.strip()).strip()
    if not text:
        return ""
    m = re.fullmatch(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if _valid_ymd(y, mo, d):
            return f"{y:04d}-{mo:02d}-{d:02d}"
        return ""
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if _valid_ymd(y, mo, d):
            return f"{y:04d}-{mo:02d}-{d:02d}"
        return ""
    m = re.fullmatch(r"(\d{1,2})\.?\s+([A-Za-zÄÖÜäöüß]+)\s+(\d{4})", text)
    if m and m.group(2).lower() in _MONTH_MAP:
        d, mo, y = int(m.group(1)), _MONTH_MAP[m.group(2).lower()], int(m.group(3))
        if _valid_ymd(y, mo, d):
            return f"{y:04d}-{mo:02d}-{d:02d}"
        return ""
    m = re.fullmatch(r"([A-Za-zÄÖÜäöüß]+)\s+(\d{4})", text)
    if m and m.group(1).lower() in _MONTH_MAP:
        mo, y = _MONTH_MAP[m.group(1).lower()], int(m.group(2))
        if _valid_ymd(y, mo):
            return f"{y:04d}-{mo:02d}"
        return ""
    m = re.fullmatch(r"(\d{4})", text)
    if m:
        y = int(m.group(1))
        if _valid_ymd(y):
            return f"{y:04d}"
        return ""
    return ""


@dataclass
class Event:
    kind: str = "Sonstiges"
    date: str = ""
    place: str = ""
    note: str = ""
    verse: str = ""                              # Spruch zum Ereignis (Taufspruch, Konfirmationsspruch, Lebensweisheit ...)
    images: list[str] = field(default_factory=list)  # Bilder zum Ereignis (Dateipfade)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Event":
        raw_images = d.get("images", [])
        return Event(
            kind=str(d.get("kind", "Sonstiges")),
            date=str(d.get("date", "")),
            place=str(d.get("place", "")),
            note=str(d.get("note", "")),
            verse=str(d.get("verse", "")),
            images=[str(x) for x in raw_images] if isinstance(raw_images, list) else [],
        )


@dataclass
class Person:
    id: str = field(default_factory=new_id)
    given_names: str = ""        # Vornamen
    birth_name: str = ""         # Geburtsname
    surname: str = ""            # (aktueller) Familienname
    gender: str = "d"            # m / f / d
    title: str = ""              # z. B. Dr., Prof.
    nickname: str = ""           # Spitzname
    birth_date: str = ""
    birth_place: str = ""
    death_date: str = ""
    death_place: str = ""
    photo: str = ""              # Dateipfad zum Bild (JPG/PNG/GIF/BMP/WEBP)
    notes: str = ""
    documents: list[str] = field(default_factory=list)  # Medienarchiv: Pfade zu Scans/Urkunden
    events: list[Event] = field(default_factory=list)
    middle_names: str = ""       # Weitere Vornamen, z. B. "Maria Elisabeth"
    birth_given_names: str = ""  # Geburtsvorname / früherer Vorname

    def effective_surname(self) -> str:
        return self.surname.strip() or self.birth_name.strip()

    def has_changed_surname(self) -> bool:
        return bool(
            self.birth_name.strip()
            and self.surname.strip()
            and self.birth_name.strip() != self.surname.strip()
        )

    def has_changed_given_name(self) -> bool:
        return bool(
            self.birth_given_names.strip()
            and self.birth_given_names.strip() != self.given_names.strip()
        )

    def all_given_names(self) -> str:
        return " ".join(p for p in (self.given_names.strip(), self.middle_names.strip()) if p)

    def full_name(self) -> str:
        parts = [
            p.strip()
            for p in (self.title, self.given_names, self.middle_names, self.effective_surname())
            if p and p.strip()
        ]
        name = " ".join(parts) or "(unbenannt)"
        if self.nickname:
            name += f' „{self.nickname}"'
        return name

    def display_birth_name(self) -> str:
        if self.has_changed_surname():
            return f"geb. {self.birth_name.strip()}"
        return ""

    def display_name_changes(self) -> str:
        parts: list[str] = []
        if self.has_changed_surname():
            parts.append(f"geb. {self.birth_name.strip()}")
        if self.has_changed_given_name():
            parts.append(f"ehem. {self.birth_given_names.strip()}")
        return " · ".join(parts)

    def life_span(self) -> str:
        b = self.birth_date or "?"
        d = self.death_date
        return f"* {b}" + (f"  † {d}" if d else "")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["events"] = [e.to_dict() for e in self.events]
        return d

    @staticmethod
    def from_dict(d: dict) -> "Person":
        p = Person(
            id=str(d.get("id") or new_id()),
            given_names=str(d.get("given_names", "")),
            birth_name=str(d.get("birth_name", "")),
            surname=str(d.get("surname", "")),
            gender=str(d.get("gender", "d")),
            title=str(d.get("title", "")),
            nickname=str(d.get("nickname", "")),
            birth_date=str(d.get("birth_date", "")),
            birth_place=str(d.get("birth_place", "")),
            death_date=str(d.get("death_date", "")),
            death_place=str(d.get("death_place", "")),
            photo=str(d.get("photo", "")),
            notes=str(d.get("notes", "")),
            middle_names=str(d.get("middle_names", "")),
            birth_given_names=str(d.get("birth_given_names", "")),
        )
        p.documents = [str(x) for x in d.get("documents", [])]
        p.events = [Event.from_dict(e) for e in d.get("events", [])]
        return p


@dataclass
class Family:
    """Eine Familie: Partner + gemeinsame Kinder + Familienereignisse."""

    id: str = field(default_factory=new_id)
    partner_ids: list[str] = field(default_factory=list)
    child_ids: list[str] = field(default_factory=list)
    marriage_date: str = ""
    marriage_place: str = ""
    divorce_date: str = ""
    divorce_place: str = ""
    marriage_verse: str = ""  # Trauvers / Spruch zur Hochzeit
    note: str = ""
    events: list[Event] = field(default_factory=list)
    relation_type: str = "married"
    child_relations: dict[str, str] = field(default_factory=dict)
    twin_groups: list[list[str]] = field(default_factory=list)

    def child_relation(self, cid: str) -> str:
        return self.child_relations.get(cid, "biological")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["events"] = [e.to_dict() for e in self.events]
        return d

    @staticmethod
    def from_dict(d: dict) -> "Family":
        divorce_date = str(d.get("divorce_date", ""))
        raw_rel = d.get("relation_type")
        if raw_rel:
            relation_type = str(raw_rel)
        else:
            relation_type = "divorced" if divorce_date.strip() else "married"
        raw_cr = d.get("child_relations")
        child_relations = (
            {str(k): str(v) for k, v in raw_cr.items()}
            if isinstance(raw_cr, dict)
            else {}
        )
        raw_twins = d.get("twin_groups")
        twin_groups: list[list[str]] = []
        if isinstance(raw_twins, list):
            for grp in raw_twins:
                if isinstance(grp, list):
                    cleaned: list[str] = []
                    for cid in grp:
                        s = str(cid)
                        if s and s not in cleaned:
                            cleaned.append(s)
                    if len(cleaned) >= 2:
                        twin_groups.append(cleaned)
        f = Family(
            id=str(d.get("id") or new_id()),
            partner_ids=[str(p) for p in d.get("partner_ids", [])],
            child_ids=[str(c) for c in d.get("child_ids", [])],
            marriage_date=str(d.get("marriage_date", "")),
            marriage_place=str(d.get("marriage_place", "")),
            divorce_date=divorce_date,
            divorce_place=str(d.get("divorce_place", "")),
            marriage_verse=str(d.get("marriage_verse", "")),
            note=str(d.get("note", "")),
            relation_type=relation_type,
            child_relations=child_relations,
            twin_groups=twin_groups,
        )
        f.events = [Event.from_dict(e) for e in d.get("events", [])]
        return f


def is_empty_family(
    fam: Family,
    persons: dict[str, Person] | None = None,
    *,
    include_childless_only: bool = True,
) -> bool:
    """Prüft, ob eine Familie/Partnerschaft leer bzw. unvollständig ist.

    Wenn ``persons`` angegeben ist, zählen nur tatsächlich existierende Personen-IDs.
    - ``include_childless_only=True`` (Standard, sicher):
      True bei 0 gültigen Kindern und weniger als 2 gültigen Partnern
      (also komplett leere Partnerschaft ODER Einzelpartner ohne Kinder).
    - ``include_childless_only=False``:
      Zusätzlich True für partnerlose Familien (0 gültige Partner), selbst wenn
      noch Kinder eingetragen sind.
    """
    if persons is None:
        valid_partners = list(dict.fromkeys(p for p in fam.partner_ids if p))
        valid_children = list(dict.fromkeys(c for c in fam.child_ids if c))
    else:
        valid_partners = list(dict.fromkeys(p for p in fam.partner_ids if p in persons))
        valid_children = list(dict.fromkeys(c for c in fam.child_ids if c in persons))

    if len(valid_children) == 0:
        return len(valid_partners) < 2
    if not include_childless_only:
        return len(valid_partners) == 0
    return False


class FamilyTree:
    def __init__(self) -> None:
        self.persons: dict[str, Person] = {}
        self.families: dict[str, Family] = {}
        self.root_ids: list[str] = []  # Startpersonen der Anzeige

    # --- Personen -----------------------------------------------------
    def add_person(self, person: Person | None = None) -> Person:
        p = person or Person()
        self.persons[p.id] = p
        return p

    def get_person(self, pid: str) -> Person | None:
        return self.persons.get(pid)

    def delete_person(self, pid: str) -> None:
        self.persons.pop(pid, None)
        self.root_ids = [r for r in self.root_ids if r != pid]
        empty_fams: list[str] = []
        for fid, fam in self.families.items():
            fam.partner_ids = [p for p in fam.partner_ids if p != pid]
            fam.child_ids = [c for c in fam.child_ids if c != pid]
            fam.child_relations.pop(pid, None)
            if fam.twin_groups:
                fam.twin_groups = [
                    grp for grp in ([c for c in g if c != pid] for g in fam.twin_groups)
                    if len(grp) >= 2
                ]
            if self.is_empty_family(fam, include_childless_only=True):
                empty_fams.append(fid)
        for fid in empty_fams:
            self.families.pop(fid, None)
        if not self.root_ids and self.persons:
            self.root_ids = [next(iter(self.persons))]

    remove_person = delete_person

    # --- Familien -----------------------------------------------------
    def add_family(self, family: Family | None = None) -> Family:
        f = family or Family()
        self.families[f.id] = f
        return f

    def remove_family(self, fam_id: str) -> bool:
        """Entfernt eine Partnerschaft/Familie anhand ihrer ID (Personen bleiben erhalten)."""
        return self.families.pop(fam_id, None) is not None

    delete_family = remove_family

    def valid_partner_ids(self, fam: Family) -> list[str]:
        """Liefert alle existierenden, eindeutigen Partner-IDs einer Familie."""
        return list(dict.fromkeys(pid for pid in fam.partner_ids if pid in self.persons))

    def valid_child_ids(self, fam: Family) -> list[str]:
        """Liefert alle existierenden, eindeutigen Kinder-IDs einer Familie."""
        return list(dict.fromkeys(cid for cid in fam.child_ids if cid in self.persons))

    def is_empty_family(self, fam: Family, include_childless_only: bool = True) -> bool:
        """Prüft, ob eine Familie leer/unvollständig ist (siehe Modul-Funktion ``is_empty_family``)."""
        return is_empty_family(fam, self.persons, include_childless_only=include_childless_only)

    def find_empty_families(self, include_childless_only: bool = True) -> list[Family]:
        """Findet alle leeren/unvollständigen Partnerschaften im Stammbaum.

        - ``include_childless_only=True`` (Standard): findet Partnerschaften ohne Kinder
          mit 0 oder 1 gültigem Partner (sicher entfernbar, ohne Kinder zu lösen).
        - ``include_childless_only=False``: umfasst zusätzlich partnerlose Familien,
          denen noch Kinder zugeordnet sind.
        """
        return [
            fam
            for fam in self.families.values()
            if self.is_empty_family(fam, include_childless_only=include_childless_only)
        ]

    def find_partnerless_families_with_children(self) -> list[Family]:
        """Findet Familien ohne gültige Partner, die jedoch noch gültige Kinder enthalten."""
        return [
            fam
            for fam in self.families.values()
            if len(self.valid_partner_ids(fam)) == 0 and len(self.valid_child_ids(fam)) > 0
        ]

    def cleanup_empty_families(self, include_childless_only: bool = True) -> list[str]:
        """Entfernt leere/verwaiste Partnerschaften sicher und bereinigt verwaiste Personen-IDs.

        Gibt die Liste der entfernten Familien-IDs zurück.
        """
        to_remove = [
            fam.id
            for fam in self.families.values()
            if self.is_empty_family(fam, include_childless_only=include_childless_only)
        ]
        for fid in to_remove:
            self.families.pop(fid, None)

        # Verwaiste (nicht mehr existierende) Personen-IDs in verbleibenden Familien bereinigen
        for fam in self.families.values():
            fam.partner_ids = self.valid_partner_ids(fam)
            fam.child_ids = self.valid_child_ids(fam)
            valid_cset = set(fam.child_ids)
            fam.child_relations = {
                cid: rel for cid, rel in fam.child_relations.items() if cid in valid_cset
            }
            if fam.twin_groups:
                fam.twin_groups = [
                    grp
                    for grp in ([cid for cid in g if cid in valid_cset] for g in fam.twin_groups)
                    if len(grp) >= 2
                ]
        return to_remove

    def family_display_label(self, fam: Family) -> str:
        """Erzeugt eine verständliche deutsche Bezeichnung für eine Familie/Partnerschaft."""
        partners = [self.persons[pid] for pid in self.valid_partner_ids(fam)]
        children = [self.persons[cid] for cid in self.valid_child_ids(fam)]
        if len(partners) >= 2:
            return " & ".join(p.full_name() for p in partners)
        if len(partners) == 1:
            if children:
                return f"{partners[0].full_name()} (Alleinerziehend / ohne Partner)"
            return f"{partners[0].full_name()} (Ohne zweiten Partner – leer)"
        if children:
            n = len(children)
            suffix = "Kind" if n == 1 else "Kinder"
            return f"(Ohne Partner – {n} {suffix})"
        return "(Leere Partnerschaft ohne Partner)"

    def families_of(self, pid: str) -> list[Family]:
        return [f for f in self.families.values() if pid in f.partner_ids or pid in f.child_ids]

    def partner_families(self, pid: str) -> list[Family]:
        return [f for f in self.families.values() if pid in f.partner_ids]

    def parent_families(self, pid: str) -> list[Family]:
        return [f for f in self.families.values() if pid in f.child_ids]

    def families_with_children(self, pid: str) -> list[Family]:
        return [f for f in self.families.values() if pid in f.partner_ids and f.child_ids]

    def spouses(self, pid: str) -> list[Person]:
        result: list[Person] = []
        seen: set[str] = set()
        for f in self.families.values():
            if pid in f.partner_ids:
                for other in f.partner_ids:
                    if other != pid and other in self.persons and other not in seen:
                        seen.add(other)
                        result.append(self.persons[other])
        return result

    def children(self, pid: str) -> list[Person]:
        result: list[Person] = []
        seen: set[str] = set()
        for f in self.families_with_children(pid):
            for cid in f.child_ids:
                if cid in self.persons and cid not in seen:
                    seen.add(cid)
                    result.append(self.persons[cid])
        return result

    def parents(self, pid: str) -> list[Person]:
        result: list[Person] = []
        seen: set[str] = set()
        for f in self.parent_families(pid):
            for ppid in f.partner_ids:
                if ppid in self.persons and ppid not in seen:
                    seen.add(ppid)
                    result.append(self.persons[ppid])
        return result

    def add_partner(self, pid: str, partner: Person | None = None,
                    with_children: bool = True) -> tuple[Person, Family]:
        p = self.add_person(partner)
        # Falls bereits eine Familie mit nur einem Partner existiert und Kinder hat, dort ergänzen
        if with_children:
            for fam in self.families.values():
                if fam.partner_ids == [pid] and fam.child_ids:
                    fam.partner_ids.append(p.id)
                    return p, fam
        fam = self.add_family()
        fam.partner_ids = [pid, p.id]
        return p, fam

    def add_child(
        self,
        parent_pid: str,
        child: Person | None = None,
        fam_id: str | None = None,
    ) -> tuple[Person, Family | None]:
        """Kind zur Familie des Elternteils hinzufügen (legt Familie an, falls nötig)."""
        c = self.add_person(child)
        if fam_id and fam_id in self.families:
            fam = self.families[fam_id]
            if c.id not in fam.child_ids:
                fam.child_ids.append(c.id)
            return c, fam
        fams = self.families_with_children(parent_pid) or self.partner_families(parent_pid)
        if fams:
            fam = fams[0]
            if c.id not in fam.child_ids:
                fam.child_ids.append(c.id)
            return c, fam
        fam = self.add_family()
        fam.partner_ids = [parent_pid]
        fam.child_ids = [c.id]
        return c, fam

    def add_twin(self, sibling_pid: str, twin: Person | None = None) -> tuple[Person, Family]:
        """Fügt einen Zwilling/Mehrling zu sibling_pid in derselben Elternfamilie hinzu."""
        sibling = self.get_person(sibling_pid)
        t = twin or Person()
        if sibling is not None:
            if not t.birth_date and sibling.birth_date:
                t.birth_date = sibling.birth_date
            if not t.birth_place and sibling.birth_place:
                t.birth_place = sibling.birth_place
            if not t.birth_name and not t.surname:
                if sibling.birth_name:
                    t.birth_name = sibling.birth_name
                    if sibling.surname and sibling.surname.strip() == sibling.birth_name.strip():
                        t.surname = sibling.surname
                elif sibling.surname:
                    t.surname = sibling.surname
        self.add_person(t)

        fams = self.parent_families(sibling_pid)
        if fams:
            fam = fams[0]
        else:
            fam = self.add_family()
            fam.child_ids = [sibling_pid]

        if t.id not in fam.child_ids:
            fam.child_ids.append(t.id)

        merged = False
        for grp in fam.twin_groups:
            if sibling_pid in grp:
                if t.id not in grp:
                    grp.append(t.id)
                merged = True
                break
        if not merged:
            fam.twin_groups.append([sibling_pid, t.id])
        return t, fam

    def set_twin_group(self, fam_id: str, child_ids: list[str]) -> None:
        """Markiert >= 2 gültige Kinder einer Familie als Zwillings-/Mehrlingsgruppe."""
        fam = self.families.get(fam_id)
        if fam is None:
            return
        child_set = set(fam.child_ids)
        valid: list[str] = []
        for cid in child_ids:
            if cid in child_set and cid in self.persons and cid not in valid:
                valid.append(cid)
        if len(valid) < 2:
            return
        valid_set = set(valid)
        new_groups: list[list[str]] = []
        for grp in fam.twin_groups:
            rem = [cid for cid in grp if cid not in valid_set]
            if len(rem) >= 2:
                new_groups.append(rem)
        new_groups.append(valid)
        fam.twin_groups = new_groups

    def remove_from_twins(self, child_pid: str) -> None:
        """Entfernt ein Kind aus allen Zwillings-/Mehrlingsgruppen."""
        for fam in self.families.values():
            if not fam.twin_groups:
                continue
            fam.twin_groups = [
                grp for grp in ([c for c in g if c != child_pid] for g in fam.twin_groups)
                if len(grp) >= 2
            ]

    def twins_of(self, pid: str) -> list[Person]:
        """Liefert alle Zwillings-/Mehrlingsgeschwister einer Person."""
        result: list[Person] = []
        seen: set[str] = {pid}
        for fam in self.parent_families(pid):
            for grp in fam.twin_groups:
                if pid in grp:
                    for cid in grp:
                        if cid not in seen and cid in self.persons:
                            seen.add(cid)
                            result.append(self.persons[cid])
        return result

    def add_parent(self, child_pid: str, parent: Person | None = None) -> tuple[Person, Family]:
        p = self.add_person(parent)
        fams = self.parent_families(child_pid)
        if fams:
            fam = fams[0]
            if p.id not in fam.partner_ids:
                fam.partner_ids.append(p.id)
            return p, fam
        fam = self.add_family()
        fam.partner_ids = [p.id]
        fam.child_ids = [child_pid]
        return p, fam

    def link_partners(self, pid1: str, pid2: str, relation_type: str = "married") -> Family:
        """Verknüpft zwei bestehende Personen als Partner oder aktualisiert eine bestehende Familie."""
        if pid1 == pid2:
            raise ValueError("Eine Person kann nicht mit sich selbst verknüpft werden.")
        rel = relation_type or "married"
        pair = {pid1, pid2}
        for fam in self.families.values():
            if set(fam.partner_ids) == pair:
                fam.relation_type = rel
                return fam
        fam = self.add_family()
        fam.partner_ids = [pid1, pid2]
        fam.relation_type = rel
        return fam

    def set_parents_for_child(
        self,
        child_pid: str,
        parent1_id: str | None,
        parent2_id: str | None,
        relation_type: str = "unmarried",
        child_relation: str = "biological",
    ) -> Family | None:
        """Setzt die Eltern eines Kindes flexibel (0, 1 oder 2 Eltern, auch unverheiratet)."""
        desired_parents: list[str] = []
        for pid in (parent1_id, parent2_id):
            if pid and pid != child_pid and pid in self.persons and pid not in desired_parents:
                desired_parents.append(pid)

        target_fam: Family | None = None
        if desired_parents:
            desired_set = set(desired_parents)
            for fam in self.families.values():
                if set(fam.partner_ids) == desired_set:
                    target_fam = fam
                    break

        empty_fams: list[str] = []
        for fid, fam in self.families.items():
            if target_fam is not None and fid == target_fam.id:
                continue
            if child_pid in fam.child_ids:
                fam.child_ids = [c for c in fam.child_ids if c != child_pid]
                fam.child_relations.pop(child_pid, None)
                if fam.twin_groups:
                    fam.twin_groups = [
                        grp for grp in ([c for c in g if c != child_pid] for g in fam.twin_groups)
                        if len(grp) >= 2
                    ]
                if not fam.child_ids and (
                    not fam.partner_ids
                    or (
                        len(fam.partner_ids) == 1
                        and not fam.marriage_date
                        and not fam.divorce_date
                        and not fam.note
                        and not fam.events
                    )
                ):
                    empty_fams.append(fid)
        for fid in empty_fams:
            self.families.pop(fid, None)

        if not desired_parents:
            return None

        if target_fam is None:
            target_fam = self.add_family()
            target_fam.partner_ids = desired_parents
            target_fam.relation_type = relation_type or "unmarried"

        if child_pid not in target_fam.child_ids:
            target_fam.child_ids.append(child_pid)
        target_fam.child_relations[child_pid] = child_relation or "biological"
        return target_fam

    def link_existing_child(self, fam_id: str, child_pid: str, child_relation: str = "biological") -> None:
        """Verknüpft eine bestehende Person als Kind einer bestehenden Familie."""
        fam = self.families.get(fam_id)
        if fam is None or child_pid not in self.persons:
            return
        if child_pid in fam.partner_ids:
            return
        if child_pid not in fam.child_ids:
            fam.child_ids.append(child_pid)
        fam.child_relations[child_pid] = child_relation or "biological"

    def unlink_child(self, fam_id: str, child_pid: str) -> None:
        """Entfernt ein Kind aus einer Familie."""
        fam = self.families.get(fam_id)
        if fam is None:
            return
        fam.child_ids = [c for c in fam.child_ids if c != child_pid]
        fam.child_relations.pop(child_pid, None)
        if fam.twin_groups:
            fam.twin_groups = [
                grp for grp in ([c for c in g if c != child_pid] for g in fam.twin_groups)
                if len(grp) >= 2
            ]
        if self.is_empty_family(fam, include_childless_only=True):
            self.families.pop(fam_id, None)

    def set_family_relation(self, fam_id: str, relation_type: str) -> None:
        """Ändert den Beziehungstyp einer Familie."""
        fam = self.families.get(fam_id)
        if fam is None:
            return
        fam.relation_type = relation_type or "married"

    def top_roots(self) -> list[str]:
        """Ermittelt alle obersten Wurzelpersonen (ohne Eltern im Baum).

        Vermeidet doppelte Wurzeln für verheiratete Paare ohne Eltern und stellt
        sicher, dass auch isolierte Personen angezeigt werden.
        """
        if not self.persons:
            return []
        no_parents = [pid for pid in self.persons if not self.parents(pid)]
        if not no_parents:
            return list(self.root_ids) if self.root_ids else [next(iter(self.persons))]

        # Wenn Partner eines elternlosen Knotens selbst Eltern hat, wird der Partner
        # über seine Eltern erreicht -> nicht als eigene Wurzel starten.
        roots: list[str] = []
        covered_partners: set[str] = set()
        # Bevorzuge explizite root_ids zuerst, falls sie keine Eltern haben
        ordered = [r for r in self.root_ids if r in no_parents] + [
            pid for pid in no_parents if pid not in self.root_ids
        ]
        for pid in ordered:
            if pid in covered_partners:
                continue
            spouses = self.spouses(pid)
            if any(self.parents(sp.id) for sp in spouses):
                continue
            roots.append(pid)
            for sp in spouses:
                if not self.parents(sp.id):
                    covered_partners.add(sp.id)
        if not roots:
            return [ordered[0]]
        return roots

    def sorted_child_ids(self, fam: Family) -> list[str]:
        """Liefert fam.child_ids (nur existierende Personen) von ältestem zu jüngstem Kind.

        Personen mit auswertbarem Geburtsdatum kommen aufsteigend zuerst, Personen ohne
        Geburtsdatum folgen in ihrer ursprünglichen Reihenfolge. Zwillings-/Mehrlingsgruppen
        bleiben zusammen und werden anhand des frühesten Geburtsdatums der Gruppe eingeordnet.
        """
        existing: list[str] = []
        seen: set[str] = set()
        for cid in fam.child_ids:
            if cid in self.persons and cid not in seen:
                seen.add(cid)
                existing.append(cid)
        if not existing:
            return []

        orig_idx = {cid: idx for idx, cid in enumerate(existing)}

        def _child_key(cid: str) -> tuple[int, str, int]:
            dk = date_sort_key(self.persons[cid].birth_date)
            return (0 if dk else 1, dk, orig_idx[cid])

        units: list[list[str]] = []
        grouped: set[str] = set()
        for grp in getattr(fam, "twin_groups", []) or []:
            members = [cid for cid in grp if cid in orig_idx and cid not in grouped]
            if len(members) >= 2:
                members.sort(key=_child_key)
                units.append(members)
                grouped.update(members)

        for cid in existing:
            if cid not in grouped:
                units.append([cid])

        units.sort(key=lambda unit: min(_child_key(cid) for cid in unit))
        result: list[str] = []
        for unit in units:
            result.extend(unit)
        return result

    def _primary_partner_family(self, pid: str) -> Family | None:
        """Ermittelt die primäre Partnerfamilie einer Person (bevorzugt mit Kindern & aktiv)."""
        fams = self.partner_families(pid)
        if not fams:
            return None

        def _fam_rank(fam: Family) -> tuple[int, int, int, str]:
            valid_children = sum(1 for cid in fam.child_ids if cid in self.persons)
            has_kids = 0 if valid_children > 0 else 1
            rel = getattr(fam, "relation_type", "married")
            is_active = 0 if (not fam.divorce_date and rel not in ("divorced", "separated")) else 1
            mk = date_sort_key(fam.marriage_date) or "9999-99-99"
            return (has_kids, is_active, -valid_children, mk)

        return min(fams, key=_fam_rank)

    def _order_couple(
        self, primary: Person, partner: Person | None, fam: Family | None
    ) -> tuple[Person | None, Person | None, Family | None]:
        """Ordnet ein Paar als (Patriarch, Matriarchin, Familie): männlich/weiblich, sonst älteste zuerst."""
        if partner is None:
            return primary, None, fam
        if primary.gender == "m" and partner.gender == "f":
            return primary, partner, fam
        if primary.gender == "f" and partner.gender == "m":
            return partner, primary, fam
        dk1 = date_sort_key(primary.birth_date)
        dk2 = date_sort_key(partner.birth_date)
        k1 = (0 if dk1 else 1, dk1, 0)
        k2 = (0 if dk2 else 1, dk2, 1)
        if k2 < k1:
            return partner, primary, fam
        return primary, partner, fam

    def patriarch_matriarch(
        self, focus_id: str | None = None, view: str = "all"
    ) -> tuple[Person | None, Person | None, Family | None]:
        """Ermittelt das Stamm- bzw. Ausgangspaar (Patriarch, Matriarchin, Familie).

        Bei gesetzter focus_id und view != 'all' wird mit dieser Person und ihrem
        primären Partner gestartet. Bei view == 'all' wird das älteste Wurzelpaar
        mit Nachfahren aus top_roots() gewählt.
        """
        if not self.persons:
            return None, None, None

        if focus_id and view != "all" and focus_id in self.persons:
            start_pid = focus_id
        else:
            roots = [rid for rid in self.top_roots() if rid in self.persons]
            if not roots:
                roots = list(self.persons.keys())

            def _root_rank(rid: str) -> tuple[int, int, str, int]:
                p = self.persons[rid]
                desc_count = len(self.descendants(rid))
                has_desc = 0 if desc_count > 1 else 1
                dk = date_sort_key(p.birth_date)
                return (has_desc, 0 if dk else 1, dk or "9999-99-99", -desc_count)

            start_pid = min(roots, key=_root_rank)

        primary = self.persons[start_pid]
        fam = self._primary_partner_family(start_pid)
        partner: Person | None = None
        if fam is not None:
            for other_id in fam.partner_ids:
                if other_id != start_pid and other_id in self.persons:
                    partner = self.persons[other_id]
                    break
        return self._order_couple(primary, partner, fam)

    def main_lineage_generations(
        self, focus_id: str | None = None, view: str = "all"
    ) -> list[list[Person]]:
        """Liefert die direkten Generationen ab Stammeltern (oder Fokuspaar), Kinder älteste -> jüngste."""
        if not self.persons:
            return []

        patriarch, matriarch, founding_fam = self.patriarch_matriarch(focus_id, view)
        gen0 = [p for p in (patriarch, matriarch) if p is not None]
        if not gen0:
            return []

        generations: list[list[Person]] = [gen0]
        visited: set[str] = {p.id for p in gen0}
        processed_fams: set[str] = set()

        current = gen0
        is_first = True
        while current:
            next_gen: list[Person] = []
            if is_first and founding_fam is not None and founding_fam.id not in processed_fams:
                processed_fams.add(founding_fam.id)
                for cid in self.sorted_child_ids(founding_fam):
                    if cid not in visited and cid in self.persons:
                        visited.add(cid)
                        next_gen.append(self.persons[cid])
            is_first = False

            for parent in current:
                for fam in self.families_with_children(parent.id):
                    if fam.id in processed_fams:
                        continue
                    processed_fams.add(fam.id)
                    for cid in self.sorted_child_ids(fam):
                        if cid not in visited and cid in self.persons:
                            visited.add(cid)
                            next_gen.append(self.persons[cid])

            if not next_gen:
                break
            generations.append(next_gen)
            current = next_gen

        return generations

    # --- Teilbäume ----------------------------------------------------
    def descendants(self, pid: str) -> set[str]:
        seen: set[str] = set()
        stack = [pid]
        while stack:
            cur = stack.pop()
            if cur in seen or cur not in self.persons:
                continue
            seen.add(cur)
            for c in self.children(cur):
                stack.append(c.id)
        return seen

    def ancestors(self, pid: str) -> set[str]:
        seen: set[str] = set()
        stack = [pid]
        while stack:
            cur = stack.pop()
            if cur in seen or cur not in self.persons:
                continue
            seen.add(cur)
            for p in self.parents(cur):
                stack.append(p.id)
        return seen

    def subtree_ids(self, pid: str | None, mode: str) -> set[str]:
        """mode: 'all' | 'ancestors' | 'descendants' | 'branch' (Nebenzweig)."""
        if not pid or pid not in self.persons or mode == "all":
            return set(self.persons.keys())
        if mode == "ancestors":
            return self.ancestors(pid)
        if mode == "descendants":
            ids = self.descendants(pid)
            # Partner der Nachfahren einschließen, damit Paare vollständig bleiben
            with_spouses = set(ids)
            for cur in ids:
                for sp in self.spouses(cur):
                    with_spouses.add(sp.id)
            return with_spouses
        if mode == "branch":
            ids = self.descendants(pid)
            with_spouses = set(ids)
            for cur in ids:
                for sp in self.spouses(cur):
                    with_spouses.add(sp.id)
            for parent in self.parents(pid):
                with_spouses.add(parent.id)
            return with_spouses
        return set(self.persons.keys())

    def subtree(self, focus_id: str | None, mode: str) -> "FamilyTree":
        """Erstellt einen gefilterten Teil-Stammbaum für Ansicht oder Export."""
        ids = self.subtree_ids(focus_id, mode)
        sub = FamilyTree()
        sub.persons = {k: v for k, v in self.persons.items() if k in ids}
        for fid, fam in self.families.items():
            p_ids = [p for p in fam.partner_ids if p in ids]
            c_ids = [c for c in fam.child_ids if c in ids]
            if p_ids or c_ids:
                c_set = set(c_ids)
                sub_twins = [
                    grp for grp in ([cid for cid in g if cid in c_set] for g in fam.twin_groups)
                    if len(grp) >= 2
                ]
                sub.families[fid] = Family(
                    id=fam.id,
                    partner_ids=p_ids,
                    child_ids=c_ids,
                    marriage_date=fam.marriage_date,
                    marriage_place=fam.marriage_place,
                    divorce_date=fam.divorce_date,
                    divorce_place=fam.divorce_place,
                    marriage_verse=fam.marriage_verse,
                    note=fam.note,
                    events=list(fam.events),
                    relation_type=fam.relation_type,
                    child_relations={
                        cid: fam.child_relations[cid]
                        for cid in c_ids
                        if cid in fam.child_relations
                    },
                    twin_groups=sub_twins,
                )
        if mode == "descendants" and focus_id and focus_id in sub.persons:
            sub.root_ids = [focus_id]
        elif mode == "ancestors" and focus_id and focus_id in sub.persons:
            sub.root_ids = [focus_id]
        elif mode == "branch" and focus_id and focus_id in sub.persons:
            sub.root_ids = sub.top_roots()
        else:
            sub.root_ids = sub.top_roots()
        return sub

    # --- Persistenz ---------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "app": "Gideon's Stammbaum",
            "version": 1,
            "persons": [p.to_dict() for p in self.persons.values()],
            "families": [f.to_dict() for f in self.families.values()],
            "root_ids": list(self.root_ids),
        }

    @staticmethod
    def from_dict(d: dict) -> "FamilyTree":
        tree = FamilyTree()
        for pd in d.get("persons", []):
            p = Person.from_dict(pd)
            tree.persons[p.id] = p
        for fd in d.get("families", []):
            f = Family.from_dict(fd)
            tree.families[f.id] = f
        tree.root_ids = [str(r) for r in d.get("root_ids", []) if r in tree.persons]
        if not tree.root_ids and tree.persons:
            tree.root_ids = [next(iter(tree.persons))]
        return tree

    def clone(self) -> "FamilyTree":
        return FamilyTree.from_dict(self.to_dict())

    def save(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, target)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    @staticmethod
    def load(path: str | Path) -> "FamilyTree":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return FamilyTree.from_dict(data)
