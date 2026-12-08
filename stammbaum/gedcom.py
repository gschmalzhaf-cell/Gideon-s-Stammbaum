"""GEDCOM-Import/Export (Version 5.5.1, die gängigen Tags).

Unterstützt INDI (NAME/GIVN/SURN/NICK/TITL/SEX/BIRT/DEAT/NOTE/OBJE/EVEN)
und FAM (HUSB/WIFE/CHIL/MARR/DIV). Datumskonvertierung zwischen dem
Freitext-Format der App ("12.06.1974") und GEDCOM ("12 JUN 1974").
"""

from __future__ import annotations

import re

from .model import EVENT_KINDS, Family, FamilyTree, Person, Event

MONTHS_DE = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
             "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
MONTHS_DE_NAME = ["Januar", "Februar", "März", "April", "Mai", "Juni",
                  "Juli", "August", "September", "Oktober", "November", "Dezember"]

GEDCOM_EVENT_TAGS = {
    "Geburt": None, "Tod": None,          # werden über BIRT/DEAT abgebildet
    "Hochzeit": None, "Scheidung": None,  # familienweit über MARR/DIV
    "Adoption": "ADOP", "Verlobung": "ENGA", "Umzug": "RESI",
    "Taufe": "CHR", "Beruf": "OCCU",
}


def to_gedcom_date(text: str) -> str:
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text.strip())
    if m:
        mon = int(m.group(2))
        if 1 <= mon <= 12:
            return f"{int(m.group(1))} {MONTHS_DE[mon - 1]} {m.group(3)}"
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text.strip())
    if m:
        mon = int(m.group(2))
        if 1 <= mon <= 12:
            return f"{int(m.group(3))} {MONTHS_DE[mon - 1]} {m.group(1)}"
    m = re.fullmatch(r"(\d{4})", text.strip())
    if m:
        return m.group(1)
    return text.upper()


def from_gedcom_date(text: str) -> str:
    m = re.fullmatch(r"(\d{1,2}) ([A-Z]{3}) (\d{4})", text.strip().upper())
    if m and m.group(2) in MONTHS_DE:
        mon = MONTHS_DE.index(m.group(2)) + 1
        return f"{int(m.group(1)):02d}.{mon:02d}.{m.group(3)}"
    return text


def export_gedcom(tree: FamilyTree) -> str:
    lines = [
        "0 HEAD",
        "1 SOUR GIDEONS_STAMMBAUM",
        "2 NAME Gideon's Stammbaum",
        "1 GEDC",
        "2 VERS 5.5.1",
        "2 FORM LINEAGE-LINKED",
        "1 CHAR UTF-8",
    ]
    indi_ids: dict[str, str] = {}
    for i, p in enumerate(tree.persons.values(), start=1):
        xref = f"@I{i}@"
        indi_ids[p.id] = xref
        lines.append(f"0 {xref} INDI")
        surname = p.surname or p.birth_name
        lines.append(f"1 NAME {p.given_names} /{surname}/")
        if p.birth_name and p.birth_name != surname:
            lines.append(f"2 SURN {p.birth_name}")
        if p.given_names:
            lines.append(f"2 GIVN {p.given_names}")
        if p.nickname:
            lines.append(f"1 NICK {p.nickname}")
        if p.title:
            lines.append(f"1 TITL {p.title}")
        lines.append(f"1 SEX {'M' if p.gender == 'm' else 'F' if p.gender == 'f' else 'U'}")
        if p.birth_date or p.birth_place:
            lines.append("1 BIRT")
            if p.birth_date:
                lines.append(f"2 DATE {to_gedcom_date(p.birth_date)}")
            if p.birth_place:
                lines.append(f"2 PLAC {p.birth_place}")
        if p.death_date or p.death_place:
            lines.append("1 DEAT")
            if p.death_date:
                lines.append(f"2 DATE {to_gedcom_date(p.death_date)}")
            if p.death_place:
                lines.append(f"2 PLAC {p.death_place}")
        if p.photo:
            lines.append("1 OBJE")
            lines.append(f"2 FILE {p.photo}")
        for doc in p.documents:
            lines.append("1 OBJE")
            lines.append(f"2 FILE {doc}")
        if p.notes:
            for idx, note_line in enumerate(p.notes.splitlines()):
                lines.append(f"{'1 NOTE' if idx == 0 else '2 CONT'} {note_line}")
        for ev in p.events:
            tag = GEDCOM_EVENT_TAGS.get(ev.kind)
            if tag:
                lines.append(f"1 {tag}")
                if ev.date:
                    lines.append(f"2 DATE {to_gedcom_date(ev.date)}")
                if ev.place:
                    lines.append(f"2 PLAC {ev.place}")
                if ev.note:
                    lines.append(f"2 NOTE {ev.note}")
            else:
                lines.append("1 EVEN")
                lines.append(f"2 TYPE {ev.kind}")
                if ev.date:
                    lines.append(f"2 DATE {to_gedcom_date(ev.date)}")
                if ev.place:
                    lines.append(f"2 PLAC {ev.place}")
                if ev.note:
                    lines.append(f"2 NOTE {ev.note}")

    for i, f in enumerate(tree.families.values(), start=1):
        xref = f"@F{i}@"
        lines.append(f"0 {xref} FAM")
        for pid in f.partner_ids:
            role = "HUSB" if tree.persons.get(pid, Person()).gender == "m" else "WIFE"
            if pid in indi_ids:
                lines.append(f"1 {role} {indi_ids[pid]}")
        for cid in f.child_ids:
            if cid in indi_ids:
                lines.append(f"1 CHIL {indi_ids[cid]}")
        if f.marriage_date or f.marriage_place:
            lines.append("1 MARR")
            if f.marriage_date:
                lines.append(f"2 DATE {to_gedcom_date(f.marriage_date)}")
            if f.marriage_place:
                lines.append(f"2 PLAC {f.marriage_place}")
        if f.divorce_date or f.divorce_place:
            lines.append("1 DIV")
            if f.divorce_date:
                lines.append(f"2 DATE {to_gedcom_date(f.divorce_date)}")
            if f.divorce_place:
                lines.append(f"2 PLAC {f.divorce_place}")
        if f.note:
            lines.append(f"1 NOTE {f.note}")
    lines.append("0 TRLR")
    return "\n".join(lines) + "\n"


def import_gedcom(text: str) -> FamilyTree:
    tree = FamilyTree()
    indi: dict[str, Person] = {}
    fam_records: dict[str, Family] = {}
    fam_links: dict[str, dict] = {}
    current = None
    current_tag = None
    sub_tag = None

    def new_indi(xref: str) -> Person:
        p = Person()
        indi[xref] = p
        tree.persons[p.id] = p
        return p

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        m = re.match(r"^(\d+)\s+(@[^@]+@)\s+(\w+)", line)
        if m and m.group(1) == "0":
            current_tag = m.group(3)
            current = m.group(2)
            sub_tag = None
            if current_tag == "INDI":
                new_indi(current)
            elif current_tag == "FAM":
                f = Family()
                fam_records[current] = f
                fam_links[current] = {"husb": [], "wife": [], "chil": []}
                tree.families[f.id] = f
            continue
        m = re.match(r"^(\d+)\s+(\w+)(?:\s+(.*))?$", line)
        if not m:
            continue
        level, tag, value = int(m.group(1)), m.group(2), (m.group(3) or "").strip()
        if level == 1:
            sub_tag = None
            if current_tag == "INDI" and current in indi:
                p = indi[current]
                if tag == "NAME":
                    sub_tag = "NAME"
                    nm = re.match(r"^(.*?)/([^/]*)/", value)
                    if nm:
                        p.given_names = nm.group(1).strip()
                        p.surname = nm.group(2).strip()
                    else:
                        p.given_names = value
                elif tag == "SEX":
                    p.gender = {"M": "m", "F": "f"}.get(value, "d")
                elif tag in ("NICK", "TITL"):
                    setattr(p, "nickname" if tag == "NICK" else "title", value)
                elif tag == "BIRT":
                    sub_tag = "BIRT"
                elif tag == "DEAT":
                    sub_tag = "DEAT"
                elif tag == "NOTE":
                    sub_tag = "NOTE"
                    p.notes = value
                elif tag == "OBJE":
                    sub_tag = "OBJE"
                elif tag in ("ADOP", "ENGA", "RESI", "CHR", "OCCU"):
                    sub_tag = (
                        "Adoption" if tag == "ADOP"
                        else "Verlobung" if tag == "ENGA"
                        else "Umzug" if tag == "RESI"
                        else "Taufe" if tag == "CHR"
                        else "Beruf"
                    )
                    indi[current].events.append(Event(kind=sub_tag))
                elif tag == "EVEN":
                    sub_tag = "EVEN"
                    indi[current].events.append(Event(kind="Sonstiges"))
            elif current_tag == "FAM" and current in fam_records:
                f = fam_records[current]
                links = fam_links[current]
                if tag == "HUSB":
                    links["husb"].append(value)
                elif tag == "WIFE":
                    links["wife"].append(value)
                elif tag == "CHIL":
                    links["chil"].append(value)
                elif tag == "MARR":
                    sub_tag = "MARR"
                elif tag == "DIV":
                    sub_tag = "DIV"
                elif tag == "NOTE":
                    f.note = value
        elif level == 2 and sub_tag:
            if current_tag == "INDI" and current in indi:
                p = indi[current]
                if sub_tag == "NAME":
                    if tag == "SURN" and value and value != p.surname:
                        p.birth_name = value
                    elif tag == "GIVN" and value and not p.given_names:
                        p.given_names = value
                elif sub_tag == "NOTE":
                    if tag == "CONT":
                        p.notes += "\n" + value
                    elif tag == "CONC":
                        p.notes += value
                elif sub_tag == "BIRT":
                    if tag == "DATE":
                        p.birth_date = from_gedcom_date(value)
                    elif tag == "PLAC":
                        p.birth_place = value
                elif sub_tag == "DEAT":
                    if tag == "DATE":
                        p.death_date = from_gedcom_date(value)
                    elif tag == "PLAC":
                        p.death_place = value
                elif sub_tag == "OBJE":
                    if tag == "FILE":
                        if not p.photo:
                            p.photo = value
                        else:
                            p.documents.append(value)
                elif sub_tag == "EVEN" and p.events:
                    ev = p.events[-1]
                    if tag == "TYPE":
                        ev.kind = value if value in EVENT_KINDS else "Sonstiges"
                    elif tag == "DATE":
                        ev.date = from_gedcom_date(value)
                    elif tag == "PLAC":
                        ev.place = value
                    elif tag == "NOTE":
                        ev.note = value
                elif sub_tag in ("Adoption", "Verlobung", "Umzug", "Taufe", "Beruf") and p.events:
                    ev = p.events[-1]
                    if tag == "DATE":
                        ev.date = from_gedcom_date(value)
                    elif tag == "PLAC":
                        ev.place = value
                    elif tag == "NOTE":
                        ev.note = value
            elif current_tag == "FAM" and current in fam_records:
                f = fam_records[current]
                if sub_tag == "MARR":
                    if tag == "DATE":
                        f.marriage_date = from_gedcom_date(value)
                    elif tag == "PLAC":
                        f.marriage_place = value
                elif sub_tag == "DIV":
                    if tag == "DATE":
                        f.divorce_date = from_gedcom_date(value)
                    elif tag == "PLAC":
                        f.divorce_place = value

    xref_to_id = {xref: p.id for xref, p in indi.items()}
    for xref, links in fam_links.items():
        f = fam_records[xref]
        f.partner_ids = [xref_to_id[x] for x in links["husb"] + links["wife"] if x in xref_to_id]
        f.child_ids = [xref_to_id[x] for x in links["chil"] if x in xref_to_id]
    tree.root_ids = tree.top_roots()
    return tree
