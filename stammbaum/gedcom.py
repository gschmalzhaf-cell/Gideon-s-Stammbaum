"""GEDCOM-Import/Export (Version 5.5.1, die gängigen Tags).

Unterstützt INDI (NAME/GIVN/SURN/NICK/TITL/SEX/BIRT/DEAT/NOTE/OBJE/EVEN)
und FAM (HUSB/WIFE/CHIL/MARR/DIV). Datumskonvertierung zwischen dem
Freitext-Format der App ("12.06.1974") und GEDCOM ("12 JUN 1974").
"""

from __future__ import annotations

import re

from .model import EVENT_KINDS, RELATION_TYPES, Family, FamilyTree, Person, Event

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
    cleaned = text.strip().upper()
    m = re.fullmatch(r"(\d{1,2}) ([A-Z]{3}) (\d{4})", cleaned)
    if m and m.group(2) in MONTHS_DE:
        mon = MONTHS_DE.index(m.group(2)) + 1
        return f"{int(m.group(1)):02d}.{mon:02d}.{m.group(3)}"
    m = re.fullmatch(r"([A-Z]{3}) (\d{4})", cleaned)
    if m and m.group(1) in MONTHS_DE:
        mon = MONTHS_DE.index(m.group(1))
        return f"{MONTHS_DE_NAME[mon]} {m.group(2)}"
    return text


def export_gedcom(tree: FamilyTree) -> str:
    lines = [
        "0 HEAD",
        "1 SOUR FAMILIENSTAMMBAUM",
        "2 NAME Familienstammbaum",
        "1 GEDC",
        "2 VERS 5.5.1",
        "2 FORM LINEAGE-LINKED",
        "1 CHAR UTF-8",
    ]
    indi_ids: dict[str, str] = {}
    fam_ids: dict[str, str] = {
        f.id: f"@F{i}@" for i, f in enumerate(tree.families.values(), start=1)
    }
    for i, p in enumerate(tree.persons.values(), start=1):
        xref = f"@I{i}@"
        indi_ids[p.id] = xref
        lines.append(f"0 {xref} INDI")
        surname = p.effective_surname()
        all_given = p.all_given_names()
        lines.append(f"1 NAME {all_given} /{surname}/")
        if p.has_changed_surname():
            lines.append(f"2 SURN {p.birth_name}")
        if all_given:
            lines.append(f"2 GIVN {all_given}")
        if p.middle_names:
            lines.append(f"2 _MIDN {p.middle_names}")
        if p.birth_given_names:
            lines.append(f"2 _BIRTHGIVN {p.birth_given_names}")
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
                if ev.verse:
                    lines.append(f"2 _VERSE {ev.verse}")
            else:
                lines.append("1 EVEN")
                lines.append(f"2 TYPE {ev.kind}")
                if ev.date:
                    lines.append(f"2 DATE {to_gedcom_date(ev.date)}")
                if ev.place:
                    lines.append(f"2 PLAC {ev.place}")
                if ev.note:
                    lines.append(f"2 NOTE {ev.note}")
                if ev.verse:
                    lines.append(f"2 _VERSE {ev.verse}")
        for fam in tree.parent_families(p.id):
            if fam.id in fam_ids:
                lines.append(f"1 FAMC {fam_ids[fam.id]}")
                crel = fam.child_relation(p.id)
                if crel in ("adopted", "foster", "step"):
                    lines.append(f"2 PEDI {crel}")

    for f in tree.families.values():
        xref = fam_ids[f.id]
        lines.append(f"0 {xref} FAM")
        for pid in f.partner_ids:
            role = "HUSB" if tree.persons.get(pid, Person()).gender == "m" else "WIFE"
            if pid in indi_ids:
                lines.append(f"1 {role} {indi_ids[pid]}")
        for cid in f.child_ids:
            if cid in indi_ids:
                lines.append(f"1 CHIL {indi_ids[cid]}")
        for grp in f.twin_groups:
            xrefs = [indi_ids[cid] for cid in grp if cid in indi_ids]
            if len(xrefs) >= 2:
                lines.append(f"1 _TWIN {' '.join(xrefs)}")
        if f.relation_type:
            lines.append(f"1 _RELTYPE {f.relation_type}")
        if f.marriage_date or f.marriage_place:
            lines.append("1 MARR")
            if f.marriage_date:
                lines.append(f"2 DATE {to_gedcom_date(f.marriage_date)}")
            if f.marriage_place:
                lines.append(f"2 PLAC {f.marriage_place}")
        if f.marriage_verse:
            lines.append(f"1 _MVERSE {f.marriage_verse}")
        if f.divorce_date or f.divorce_place:
            lines.append("1 DIV")
            if f.divorce_date:
                lines.append(f"2 DATE {to_gedcom_date(f.divorce_date)}")
            if f.divorce_place:
                lines.append(f"2 PLAC {f.divorce_place}")
        if f.note:
            for idx, note_line in enumerate(f.note.splitlines()):
                lines.append(f"{'1 NOTE' if idx == 0 else '2 CONT'} {note_line}")
    lines.append("0 TRLR")
    return "\n".join(lines) + "\n"


def _map_pedi(value: str) -> str | None:
    v = value.strip().lower()
    if v in ("adopted", "foster", "step"):
        return v
    if v in ("birth", "biological"):
        return "biological"
    return None


def import_gedcom(text: str) -> FamilyTree:
    tree = FamilyTree()
    indi: dict[str, Person] = {}
    fam_records: dict[str, Family] = {}
    fam_links: dict[str, dict] = {}
    fam_meta: dict[str, dict] = {}
    famc_pedi: dict[tuple[str, str], str] = {}
    current = None
    current_tag = None
    sub_tag = None
    current_famc: str | None = None
    current_chil: str | None = None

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
            current_famc = None
            current_chil = None
            if current_tag == "INDI":
                new_indi(current)
            elif current_tag == "FAM":
                f = Family()
                fam_records[current] = f
                fam_links[current] = {"husb": [], "wife": [], "chil": [], "twins": []}
                fam_meta[current] = {"explicit_reltype": False, "has_marr": False, "has_div": False}
                tree.families[f.id] = f
            continue
        m = re.match(r"^(\d+)\s+(\w+)(?:\s+(.*))?$", line)
        if not m:
            continue
        level, tag, value = int(m.group(1)), m.group(2), (m.group(3) or "").strip()
        if level == 1:
            sub_tag = None
            current_famc = None
            current_chil = None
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
                elif tag == "_MIDN" and value:
                    p.middle_names = value
                    if p.given_names.endswith(" " + value):
                        p.given_names = p.given_names[: -(len(value) + 1)].strip()
                    elif p.given_names == value:
                        p.given_names = ""
                elif tag == "_BIRTHGIVN" and value:
                    p.birth_given_names = value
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
                elif tag == "FAMC":
                    sub_tag = "FAMC"
                    current_famc = value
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
                meta = fam_meta[current]
                if tag == "HUSB":
                    links["husb"].append(value)
                elif tag == "WIFE":
                    links["wife"].append(value)
                elif tag == "CHIL":
                    links["chil"].append(value)
                    sub_tag = "CHIL"
                    current_chil = value
                elif tag == "_TWIN":
                    xrefs = re.findall(r"@[^@]+@", value)
                    if len(xrefs) >= 2:
                        links["twins"].append(xrefs)
                elif tag == "MARR":
                    sub_tag = "MARR"
                    meta["has_marr"] = True
                elif tag == "DIV":
                    sub_tag = "DIV"
                    meta["has_div"] = True
                elif tag == "_RELTYPE":
                    rel = value.lower()
                    if rel in RELATION_TYPES:
                        f.relation_type = rel
                        meta["explicit_reltype"] = True
                elif tag == "_MVERSE":
                    f.marriage_verse = value
                elif tag == "NOTE":
                    sub_tag = "NOTE"
                    f.note = value
        elif level == 2 and sub_tag:
            if current_tag == "INDI" and current in indi:
                p = indi[current]
                if sub_tag == "NAME":
                    if tag == "SURN" and value and value != p.surname:
                        p.birth_name = value
                    elif tag == "GIVN" and value and not p.given_names:
                        p.given_names = value
                    elif tag == "_MIDN" and value:
                        p.middle_names = value
                        if p.given_names.endswith(" " + value):
                            p.given_names = p.given_names[: -(len(value) + 1)].strip()
                        elif p.given_names == value:
                            p.given_names = ""
                    elif tag == "_BIRTHGIVN" and value:
                        p.birth_given_names = value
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
                elif sub_tag == "FAMC":
                    if tag == "PEDI" and current_famc and current:
                        crel = _map_pedi(value)
                        if crel:
                            famc_pedi[(current_famc, current)] = crel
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
                    elif tag == "_VERSE":
                        ev.verse = value
                elif sub_tag in ("Adoption", "Verlobung", "Umzug", "Taufe", "Beruf") and p.events:
                    ev = p.events[-1]
                    if tag == "DATE":
                        ev.date = from_gedcom_date(value)
                    elif tag == "PLAC":
                        ev.place = value
                    elif tag == "NOTE":
                        ev.note = value
                    elif tag == "_VERSE":
                        ev.verse = value
            elif current_tag == "FAM" and current in fam_records:
                f = fam_records[current]
                if sub_tag == "MARR":
                    if tag == "DATE":
                        f.marriage_date = from_gedcom_date(value)
                    elif tag == "PLAC":
                        f.marriage_place = value
                    elif tag == "_VERSE":
                        f.marriage_verse = value
                elif sub_tag == "DIV":
                    if tag == "DATE":
                        f.divorce_date = from_gedcom_date(value)
                    elif tag == "PLAC":
                        f.divorce_place = value
                elif sub_tag == "NOTE":
                    if tag == "CONT":
                        f.note += "\n" + value
                    elif tag == "CONC":
                        f.note += value
                elif sub_tag == "CHIL":
                    if tag == "PEDI" and current_chil and current:
                        crel = _map_pedi(value)
                        if crel:
                            famc_pedi[(current, current_chil)] = crel

    xref_to_id = {xref: p.id for xref, p in indi.items()}
    for xref, links in fam_links.items():
        f = fam_records[xref]
        meta = fam_meta[xref]
        f.partner_ids = [xref_to_id[x] for x in links["husb"] + links["wife"] if x in xref_to_id]
        f.child_ids = [xref_to_id[x] for x in links["chil"] if x in xref_to_id]
        twin_groups: list[list[str]] = []
        child_set = set(f.child_ids)
        for raw_grp in links["twins"]:
            resolved: list[str] = []
            for x in raw_grp:
                if x in xref_to_id:
                    cid = xref_to_id[x]
                    if cid not in resolved:
                        resolved.append(cid)
                        if cid not in child_set:
                            f.child_ids.append(cid)
                            child_set.add(cid)
            if len(resolved) >= 2:
                twin_groups.append(resolved)
        f.twin_groups = twin_groups
        if not meta["explicit_reltype"]:
            if meta["has_div"] or f.divorce_date or f.divorce_place:
                f.relation_type = "divorced"
            elif meta["has_marr"] or f.marriage_date or f.marriage_place:
                f.relation_type = "married"
    for (fam_xref, indi_xref), crel in famc_pedi.items():
        if fam_xref in fam_records and indi_xref in xref_to_id:
            f = fam_records[fam_xref]
            cid = xref_to_id[indi_xref]
            if cid not in f.child_ids:
                f.child_ids.append(cid)
            f.child_relations[cid] = crel
    tree.root_ids = tree.top_roots()
    return tree
