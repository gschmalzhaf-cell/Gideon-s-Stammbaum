"""Datenmodell für Gideon's Stammbaum.

Personen und Familien werden als JSON gespeichert. Datumsangaben sind
Freitext (z. B. "12.03.1950" oder "März 1950"), für Sortierung und
Altersberechnung wird zusätzlich ein ISO-Schlüssel (YYYY-MM-DD, YYYY-MM
bzw. YYYY) abgeleitet, sofern das Datum maschinenlesbar ist.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field, asdict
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
    "Beruf",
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


def date_sort_key(date_text: str) -> str:
    """Leitet aus einem Freitext-Datum einen sortierbaren Schlüssel ab.

    Unterstützt "YYYY-MM-DD", "YYYY.MM.DD", "DD.MM.YYYY", "DD. Monat YYYY",
    "Monat YYYY" sowie "YYYY". Unbekannte Formate liefern "".
    """
    if not date_text:
        return ""
    text = date_text.strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.fullmatch(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", text)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text)
    if m:
        return f"{int(m.group(3)):04d}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.fullmatch(r"(\d{1,2})\.?\s+([A-Za-zÄÖÜäöüß]+)\s+(\d{4})", text)
    if m and m.group(2).lower() in _MONTH_MAP:
        mon = _MONTH_MAP[m.group(2).lower()]
        return f"{int(m.group(3)):04d}-{mon:02d}-{int(m.group(1)):02d}"
    m = re.fullmatch(r"([A-Za-zÄÖÜäöüß]+)\s+(\d{4})", text)
    if m and m.group(1).lower() in _MONTH_MAP:
        mon = _MONTH_MAP[m.group(1).lower()]
        return f"{int(m.group(2)):04d}-{mon:02d}"
    m = re.fullmatch(r"(\d{4})", text)
    if m:
        return f"{int(m.group(1)):04d}"
    return ""


@dataclass
class Event:
    kind: str = "Sonstiges"
    date: str = ""
    place: str = ""
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Event":
        return Event(
            kind=str(d.get("kind", "Sonstiges")),
            date=str(d.get("date", "")),
            place=str(d.get("place", "")),
            note=str(d.get("note", "")),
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

    def full_name(self) -> str:
        parts = [p for p in (self.title, self.given_names, self.surname or self.birth_name) if p]
        name = " ".join(parts) or "(unbenannt)"
        if self.nickname:
            name += f' „{self.nickname}"'
        return name

    def display_birth_name(self) -> str:
        if self.birth_name and self.surname and self.birth_name.strip() != self.surname.strip():
            return f"geb. {self.birth_name.strip()}"
        return ""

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
    note: str = ""
    events: list[Event] = field(default_factory=list)
    relation_type: str = "married"
    child_relations: dict[str, str] = field(default_factory=dict)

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
        f = Family(
            id=str(d.get("id") or new_id()),
            partner_ids=[str(p) for p in d.get("partner_ids", [])],
            child_ids=[str(c) for c in d.get("child_ids", [])],
            marriage_date=str(d.get("marriage_date", "")),
            marriage_place=str(d.get("marriage_place", "")),
            divorce_date=divorce_date,
            divorce_place=str(d.get("divorce_place", "")),
            note=str(d.get("note", "")),
            relation_type=relation_type,
            child_relations=child_relations,
        )
        f.events = [Event.from_dict(e) for e in d.get("events", [])]
        return f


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
            if not fam.partner_ids and not fam.child_ids:
                empty_fams.append(fid)
        for fid in empty_fams:
            self.families.pop(fid, None)
        if not self.root_ids and self.persons:
            self.root_ids = [next(iter(self.persons))]

    # --- Familien -----------------------------------------------------
    def add_family(self, family: Family | None = None) -> Family:
        f = family or Family()
        self.families[f.id] = f
        return f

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

    def add_child(self, parent_pid: str, child: Person | None = None) -> tuple[Person, Family | None]:
        """Kind zur Familie des Elternteils hinzufügen (legt Familie an, falls nötig)."""
        c = self.add_person(child)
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
        if not fam.partner_ids and not fam.child_ids:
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
                sub.families[fid] = Family(
                    id=fam.id,
                    partner_ids=p_ids,
                    child_ids=c_ids,
                    marriage_date=fam.marriage_date,
                    marriage_place=fam.marriage_place,
                    divorce_date=fam.divorce_date,
                    divorce_place=fam.divorce_place,
                    note=fam.note,
                    events=list(fam.events),
                    relation_type=fam.relation_type,
                    child_relations={
                        cid: fam.child_relations[cid]
                        for cid in c_ids
                        if cid in fam.child_relations
                    },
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
        Path(path).write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @staticmethod
    def load(path: str | Path) -> "FamilyTree":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return FamilyTree.from_dict(data)
