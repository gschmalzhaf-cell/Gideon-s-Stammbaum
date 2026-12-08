"""Verwandtschaftsrechner, Plausibilitätsprüfung und Kalender für Gideon's Stammbaum.

Rein auf der Python-Standardbibliothek aufbauend (GUI-frei, voll testbar).
"""

from __future__ import annotations

from collections import deque
from datetime import date, datetime, timedelta, timezone
import html
from pathlib import Path
import re

from .model import Family, FamilyTree, Person, date_sort_key
from .themes import get_theme

GERMAN_MONTHS: list[str] = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]

ANNIVERSARY_NAMES: dict[int, str] = {
    1: "Papierhochzeit",
    5: "Holzhochzeit",
    10: "Rosenhochzeit",
    15: "Kristallhochzeit",
    20: "Porzellanhochzeit",
    25: "Silberhochzeit",
    30: "Perlenhochzeit",
    40: "Rubinhochzeit",
    50: "Goldene Hochzeit",
    60: "Diamantene Hochzeit",
    65: "Eiserne Hochzeit",
    70: "Gnadenhochzeit",
}

_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


# ---------------------------------------------------------------------------
# Datums-Hilfsfunktionen
# ---------------------------------------------------------------------------

def _parse_date_parts(date_text: str) -> tuple[int | None, int | None, int | None]:
    """Extrahiert (Jahr, Monat, Tag) aus einem Freitext-Datum."""
    key = date_sort_key(date_text)
    if not key:
        return None, None, None
    parts = key.split("-")
    try:
        year = int(parts[0])
        month = int(parts[1]) if len(parts) >= 2 else None
        day = int(parts[2]) if len(parts) >= 3 else None
    except ValueError:
        return None, None, None
    if month is not None and not (1 <= month <= 12):
        return year, None, None
    if day is not None and not (1 <= day <= 31):
        return year, month, None
    return year, month, day


def _birth_year(p: Person) -> int | None:
    y, _, _ = _parse_date_parts(p.birth_date)
    return y


def _death_year(p: Person) -> int | None:
    y, _, _ = _parse_date_parts(p.death_date)
    return y


def _compare_dates(d1: str, d2: str) -> int | None:
    """Vergleicht zwei Datumsangaben unter Berücksichtigung von Teilgenauigkeit.

    Liefert -1 (d1 < d2), 0 (gleich / nicht unterscheidbar), 1 (d1 > d2)
    oder None, falls mindestens ein Datum nicht lesbar ist.
    """
    y1, m1, day1 = _parse_date_parts(d1)
    y2, m2, day2 = _parse_date_parts(d2)
    if y1 is None or y2 is None:
        return None
    if y1 != y2:
        return -1 if y1 < y2 else 1
    if m1 is not None and m2 is not None:
        if m1 != m2:
            return -1 if m1 < m2 else 1
        if day1 is not None and day2 is not None:
            if day1 != day2:
                return -1 if day1 < day2 else 1
    return 0


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _g(person: Person, male: str, female: str, neutral: str) -> str:
    if person.gender == "m":
        return male
    if person.gender == "f":
        return female
    return neutral


def _safe_date(year: int, month: int, day: int) -> date | None:
    """Erzeugt ein gültiges date-Objekt; behandelt 29.02. in Nicht-Schaltjahren."""
    try:
        return date(year, month, day)
    except ValueError:
        if month == 2 and day == 29:
            return date(year, 2, 28)
        return None


def _next_occurrence(today: date, month: int, day: int) -> date | None:
    cand = _safe_date(today.year, month, day)
    if cand is None:
        return None
    if cand < today:
        cand = _safe_date(today.year + 1, month, day)
    return cand


# ---------------------------------------------------------------------------
# 1. Verwandtschaftsrechner
# ---------------------------------------------------------------------------

def _child_relation_between(tree: FamilyTree, parent_id: str, child_id: str) -> str:
    """Ermittelt die Kind-Beziehung (biological/adopted/foster/step) zwischen Elternteil und Kind."""
    found: list[str] = []
    for fam in tree.families.values():
        if parent_id in fam.partner_ids and child_id in fam.child_ids:
            crels = getattr(fam, "child_relations", {}) or {}
            found.append(crels.get(child_id, "biological"))
    if "biological" in found:
        return "biological"
    return found[0] if found else "biological"


def _partner_family_between(tree: FamilyTree, pid1: str, pid2: str) -> Family | None:
    fams = [
        fam for fam in tree.families.values()
        if pid1 in fam.partner_ids and pid2 in fam.partner_ids
    ]
    if not fams:
        return None
    # Bevorzuge aktive Ehe/Partnerschaft, falls mehrere Einträge existieren
    for fam in fams:
        rel = getattr(fam, "relation_type", "married")
        if rel in ("married", "partnership", "unmarried") and not fam.divorce_date:
            return fam
    return fams[0]


def _partner_label(fam: Family, p2: Person) -> tuple[str, str]:
    rel = getattr(fam, "relation_type", "married")
    if fam.divorce_date or rel in ("divorced", "separated"):
        label = _g(p2, "Ex-Partner", "Ex-Partnerin", "Ex-Partner")
        suffix = " (geschieden)" if (fam.divorce_date or rel == "divorced") else " (getrennt)"
        return label, suffix
    if rel == "widowed":
        label = _g(p2, "Ehemann", "Ehefrau", "Ehepartner")
        return label, " (verwitwet)"
    if rel in ("unmarried", "partnership"):
        label = _g(p2, "Partner", "Partnerin", "Partner")
        return label, ""
    label = _g(p2, "Ehemann", "Ehefrau", "Ehepartner")
    return label, ""


def _ancestor_distances(tree: FamilyTree, start_id: str) -> dict[str, tuple[int, list[str]]]:
    """BFS nach oben zu allen Vorfahren: {ancestor_id: (distanz, pfad_ab_start)}."""
    visited: dict[str, tuple[int, list[str]]] = {start_id: (0, [start_id])}
    queue: deque[str] = deque([start_id])
    while queue:
        cur = queue.popleft()
        dist, path = visited[cur]
        for parent in tree.parents(cur):
            if parent.id not in visited:
                visited[parent.id] = (dist + 1, path + [parent.id])
                queue.append(parent.id)
    return visited


def _shortest_graph_path(
    tree: FamilyTree, pid1: str, pid2: str
) -> tuple[list[str], list[str]] | None:
    """Kürzester Pfad im Familiengraphen. Liefert (person_ids, edge_dirs) oder None."""
    adj: dict[str, list[tuple[str, str]]] = {pid: [] for pid in tree.persons}
    for fam in tree.families.values():
        partners = [p for p in fam.partner_ids if p in tree.persons]
        children = [c for c in fam.child_ids if c in tree.persons]
        for i, a in enumerate(partners):
            for b in partners[i + 1:]:
                adj[a].append((b, "partner"))
                adj[b].append((a, "partner"))
        for p in partners:
            for c in children:
                adj[c].append((p, "up"))
                adj[p].append((c, "down"))
        if not partners and len(children) >= 2:
            for i, a in enumerate(children):
                for b in children[i + 1:]:
                    adj[a].append((b, "sibling"))
                    adj[b].append((a, "sibling"))

    visited = {pid1}
    queue: deque[tuple[str, list[str], list[str]]] = deque([(pid1, [pid1], [])])
    while queue:
        cur, path, dirs = queue.popleft()
        if cur == pid2:
            return path, dirs
        for nxt, direction in adj.get(cur, ()):
            if nxt not in visited:
                visited.add(nxt)
                queue.append((nxt, path + [nxt], dirs + [direction]))
    return None


def _classify_blood_relation(
    tree: FamilyTree, p1: Person, p2: Person, up: int, down: int
) -> tuple[str, str]:
    """Klassifiziert eine Bluts-/Eltern-Kind-Beziehung anhand (up, down) über den nächsten gemeinsamen Vorfahren."""
    # Direkter Vorfahre (p2 ist Vorfahre von p1)
    if up > 0 and down == 0:
        if up == 1:
            crel = _child_relation_between(tree, p2.id, p1.id)
            if crel == "adopted":
                lbl = _g(p2, "Adoptivvater", "Adoptivmutter", "Adoptivelternteil")
            elif crel == "foster":
                lbl = _g(p2, "Pflegevater", "Pflegemutter", "Pflegeelternteil")
            elif crel == "step":
                lbl = _g(p2, "Stiefvater", "Stiefmutter", "Stiefelternteil")
            else:
                lbl = _g(p2, "Vater", "Mutter", "Elternteil")
        elif up == 2:
            lbl = _g(p2, "Großvater", "Großmutter", "Großelternteil")
        elif up == 3:
            lbl = _g(p2, "Urgroßvater", "Urgroßmutter", "Urgroßelternteil")
        elif up == 4:
            lbl = _g(p2, "Ururgroßvater", "Ururgroßmutter", "Ururgroßelternteil")
        else:
            lbl = f"Vorfahre ({up}. Generation)"
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."

    # Direkter Nachfahre (p2 ist Nachfahre von p1)
    if up == 0 and down > 0:
        if down == 1:
            crel = _child_relation_between(tree, p1.id, p2.id)
            if crel == "adopted":
                lbl = _g(p2, "Adoptivsohn", "Adoptivtochter", "Adoptivkind")
            elif crel == "foster":
                lbl = _g(p2, "Pflegesohn", "Pflegetochter", "Pflegekind")
            elif crel == "step":
                lbl = _g(p2, "Stiefsohn", "Stieftochter", "Stiefkind")
            else:
                lbl = _g(p2, "Sohn", "Tochter", "Kind")
        elif down == 2:
            lbl = _g(p2, "Enkel", "Enkelin", "Enkelkind")
        elif down == 3:
            lbl = _g(p2, "Urenkel", "Urenkelin", "Urenkelkind")
        elif down == 4:
            lbl = _g(p2, "Ururenkel", "Ururenkelin", "Ururenkelkind")
        else:
            lbl = f"Nachfahre ({down}. Generation)"
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."

    # Geschwister / Halbgeschwister
    if up == 1 and down == 1:
        p1_parents = {p.id for p in tree.parents(p1.id)}
        p2_parents = {p.id for p in tree.parents(p2.id)}
        shared = p1_parents & p2_parents
        is_half = len(shared) == 1 and (p1_parents != p2_parents)
        if is_half:
            lbl = _g(p2, "Halbbruder", "Halbschwester", "Halbgeschwister")
        else:
            lbl = _g(p2, "Bruder", "Schwester", "Geschwister")
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."

    # Onkel / Tante / Großonkel / Großtante
    if down == 1 and up >= 2:
        if up == 2:
            lbl = _g(p2, "Onkel", "Tante", "Onkel/Tante")
        elif up == 3:
            lbl = _g(p2, "Großonkel", "Großtante", "Großonkel/Großtante")
        elif up == 4:
            lbl = _g(p2, "Urgroßonkel", "Urgroßtante", "Urgroßonkel/Urgroßtante")
        else:
            lbl = f"Seitenverwandter Vorfahre ({up}. Generation)"
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."

    # Neffe / Nichte / Großneffe / Großnichte
    if up == 1 and down >= 2:
        if down == 2:
            lbl = _g(p2, "Neffe", "Nichte", "Neffe/Nichte")
        elif down == 3:
            lbl = _g(p2, "Großneffe", "Großnichte", "Großneffe/Großnichte")
        elif down == 4:
            lbl = _g(p2, "Urgroßneffe", "Urgroßnichte", "Urgroßneffe/Urgroßnichte")
        else:
            lbl = f"Seitenverwandter Nachfahre ({down}. Generation)"
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."

    # Cousins / Cousinen
    grade = min(up, down) - 1
    removal = abs(up - down)
    base = _g(p2, "Cousin", "Cousine", "Cousin/Cousine")
    if removal == 0:
        lbl = f"{base} {grade}. Grades"
    else:
        lbl = f"{base} {grade}. Grades ({removal}x versetzt)"
    return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."


def _classify_affinal_path(
    tree: FamilyTree, p1: Person, p2: Person, path: list[str], dirs: list[str]
) -> tuple[str, str]:
    """Klassifiziert angeheiratete, Stief- oder allgemeinere Verwandtschaftspfade."""
    pattern = tuple(dirs)
    if pattern == ("sibling",):
        lbl = _g(p2, "Bruder", "Schwester", "Geschwister")
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."
    if pattern == ("partner", "up"):
        lbl = _g(p2, "Schwiegervater", "Schwiegermutter", "Schwiegerelternteil")
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."
    if pattern == ("down", "partner"):
        lbl = _g(p2, "Schwiegersohn", "Schwiegertochter", "Schwiegerkind")
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."
    if pattern == ("partner", "down"):
        lbl = _g(p2, "Stiefsohn", "Stieftochter", "Stiefkind")
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."
    if pattern == ("up", "partner"):
        lbl = _g(p2, "Stiefvater", "Stiefmutter", "Stiefelternteil")
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."
    if pattern in (
        ("partner", "up", "down"),
        ("up", "down", "partner"),
        ("partner", "sibling"),
        ("sibling", "partner"),
        ("partner", "up", "down", "partner"),
    ):
        lbl = _g(p2, "Schwager", "Schwägerin", "Schwager/Schwägerin")
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."
    if pattern == ("up", "up", "down", "partner"):
        lbl = _g(p2, "Onkel (angeheiratet)", "Tante (angeheiratet)", "Onkel/Tante (angeheiratet)")
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."
    if pattern == ("partner", "up", "down", "down"):
        lbl = _g(p2, "Neffe (angeheiratet)", "Nichte (angeheiratet)", "Neffe/Nichte (angeheiratet)")
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."
    if pattern == ("partner", "up", "up"):
        lbl = _g(p2, "Schwieger-Großvater", "Schwieger-Großmutter", "Schwieger-Großelternteil")
        return lbl, f"{p2.full_name()} ist {lbl} von {p1.full_name()}."

    steps = len(path) - 1
    names = " → ".join(tree.persons[pid].full_name() for pid in path if pid in tree.persons)
    lbl = f"Entfernt verwandt / verschwägert ({steps} Schritte)"
    return lbl, f"Verbindung über {steps} Schritte: {names}"


def find_relationship(tree: FamilyTree, pid1: str, pid2: str) -> dict:
    """Berechnet die exakte deutsche Verwandtschaftsbeziehung zwischen pid1 und pid2.

    Rückgabe:
        {"label": str, "detail": str, "path": list[str], "steps": int | None}
    """
    p1 = tree.get_person(pid1)
    p2 = tree.get_person(pid2)
    if p1 is None or p2 is None:
        return {
            "label": "Person nicht gefunden",
            "detail": "Eine oder beide Personen sind nicht im Stammbaum enthalten.",
            "path": [],
            "steps": None,
        }
    if pid1 == pid2:
        return {
            "label": "Identische Person",
            "detail": f"{p1.full_name()} ist dieselbe Person.",
            "path": [pid1],
            "steps": 0,
        }

    # 1. Direkte Partnerschaft prüfen
    partner_fam = _partner_family_between(tree, pid1, pid2)
    if partner_fam is not None:
        lbl, suffix = _partner_label(partner_fam, p2)
        return {
            "label": lbl,
            "detail": f"{p2.full_name()} ist {lbl} von {p1.full_name()}{suffix}.",
            "path": [pid1, pid2],
            "steps": 1,
        }

    # 1b. Zwillinge / Mehrlinge prüfen
    if any(t.id == pid2 for t in tree.twins_of(pid1)):
        lbl = _g(p2, "Zwillingsbruder", "Zwillingsschwester", "Zwilling")
        bfs_res = _shortest_graph_path(tree, pid1, pid2)
        path = bfs_res[0] if bfs_res else [pid1, pid2]
        return {
            "label": lbl,
            "detail": "Zwillinge / Mehrlinge",
            "path": path,
            "steps": len(path) - 1,
        }

    # 2. Kürzesten Gesamtpfad im Familiengraphen bestimmen
    bfs_res = _shortest_graph_path(tree, pid1, pid2)
    if bfs_res is None:
        return {
            "label": "Nicht direkt verwandt",
            "detail": f"Keine familiäre Verbindung zwischen {p1.full_name()} und {p2.full_name()} gefunden.",
            "path": [],
            "steps": None,
        }
    bfs_path, bfs_dirs = bfs_res
    bfs_steps = len(bfs_path) - 1

    # 3. Gemeinsame Vorfahren (Bluts- / Eltern-Kind-Beziehung) prüfen
    anc1 = _ancestor_distances(tree, pid1)
    anc2 = _ancestor_distances(tree, pid2)
    common = set(anc1.keys()) & set(anc2.keys())
    if common:
        best_anc = min(common, key=lambda a: (anc1[a][0] + anc2[a][0], max(anc1[a][0], anc2[a][0])))
        up, path1 = anc1[best_anc]
        down, path2 = anc2[best_anc]
        blood_steps = up + down
        if blood_steps <= bfs_steps:
            blood_path = path1[:-1] + list(reversed(path2))
            lbl, detail = _classify_blood_relation(tree, p1, p2, up, down)
            return {
                "label": lbl,
                "detail": detail,
                "path": blood_path,
                "steps": blood_steps,
            }

    # 4. Angeheiratete / Stief- / entfernte Verbindung
    lbl, detail = _classify_affinal_path(tree, p1, p2, bfs_path, bfs_dirs)
    return {
        "label": lbl,
        "detail": detail,
        "path": bfs_path,
        "steps": bfs_steps,
    }


# ---------------------------------------------------------------------------
# 2. Plausibilitätsprüfung
# ---------------------------------------------------------------------------

def check_plausibility(tree: FamilyTree, reference_year: int | None = None) -> list[dict]:
    """Prüft den Stammbaum auf logische Fehler, Warnungen und Hinweise.

    Rückgabe: Liste von {"severity": "error"|"warning"|"info", "person_ids": list[str], "message": str}.
    """
    ref_year = reference_year if reference_year is not None else datetime.now().year
    issues: list[dict] = []

    def add(severity: str, person_ids: list[str], message: str) -> None:
        issues.append({
            "severity": severity,
            "person_ids": person_ids,
            "message": message,
        })

    # 1. Personenbezogene Datumsprüfungen (Tod vor Geburt, Alter > 120)
    for p in tree.persons.values():
        if p.birth_date and p.death_date:
            if _compare_dates(p.death_date, p.birth_date) == -1:
                add(
                    "error",
                    [p.id],
                    f"{p.full_name()}: Sterbedatum ({p.death_date}) liegt vor dem Geburtsdatum ({p.birth_date}).",
                )
        if not p.death_date:
            by = _birth_year(p)
            if by is not None and (ref_year - by) > 120:
                add(
                    "warning",
                    [p.id],
                    f"{p.full_name()} (* {p.birth_date}) wäre {ref_year - by} Jahre alt und hat kein Sterbedatum.",
                )

    # 2. Familienbezogene Prüfungen (Eltern-Kind-Alter, Hochzeit/Scheidung)
    for fam in tree.families.values():
        partners = [tree.persons[pid] for pid in fam.partner_ids if pid in tree.persons]
        partner_ids = [p.id for p in partners]
        fam_label = " & ".join(p.full_name() for p in partners) or f"Familie {fam.id}"
        child_rels = getattr(fam, "child_relations", {}) or {}

        # Scheidung vor Hochzeit
        if fam.marriage_date and fam.divorce_date:
            if _compare_dates(fam.divorce_date, fam.marriage_date) == -1:
                add(
                    "error",
                    partner_ids,
                    f"{fam_label}: Scheidungsdatum ({fam.divorce_date}) liegt vor dem Hochzeitsdatum ({fam.marriage_date}).",
                )

        # Hochzeit/Scheidung vor Geburt oder nach Tod eines Partners
        for p in partners:
            if fam.marriage_date:
                if p.birth_date and _compare_dates(fam.marriage_date, p.birth_date) == -1:
                    add(
                        "error",
                        [p.id],
                        f"{p.full_name()}: Hochzeitsdatum ({fam.marriage_date}) liegt vor dem Geburtsdatum ({p.birth_date}).",
                    )
                if p.death_date and _compare_dates(p.death_date, fam.marriage_date) == -1:
                    add(
                        "warning",
                        [p.id],
                        f"{p.full_name()}: Hochzeitsdatum ({fam.marriage_date}) liegt nach dem Sterbedatum ({p.death_date}).",
                    )
            if fam.divorce_date:
                if p.birth_date and _compare_dates(fam.divorce_date, p.birth_date) == -1:
                    add(
                        "error",
                        [p.id],
                        f"{p.full_name()}: Scheidungsdatum ({fam.divorce_date}) liegt vor dem Geburtsdatum ({p.birth_date}).",
                    )
                if p.death_date and _compare_dates(p.death_date, fam.divorce_date) == -1:
                    add(
                        "warning",
                        [p.id],
                        f"{p.full_name()}: Scheidungsdatum ({fam.divorce_date}) liegt nach dem Sterbedatum ({p.death_date}).",
                    )

        # Eltern-Kind-Plausibilität
        for cid in fam.child_ids:
            child = tree.get_person(cid)
            if child is None:
                continue
            cb_y = _birth_year(child)
            crel = child_rels.get(cid, "biological")
            for parent in partners:
                pb_y = _birth_year(parent)
                if child.birth_date and parent.birth_date and _compare_dates(child.birth_date, parent.birth_date) == -1:
                    add(
                        "error",
                        [parent.id, child.id],
                        f"{child.full_name()} (* {child.birth_date}) wurde vor Elternteil {parent.full_name()} (* {parent.birth_date}) geboren.",
                    )
                elif cb_y is not None and pb_y is not None:
                    age_at_birth = cb_y - pb_y
                    if age_at_birth < 12:
                        add(
                            "warning",
                            [parent.id, child.id],
                            f"{parent.full_name()} war bei der Geburt von {child.full_name()} erst ca. {age_at_birth} Jahre alt.",
                        )
                    elif age_at_birth > 75:
                        add(
                            "warning",
                            [parent.id, child.id],
                            f"{parent.full_name()} war bei der Geburt von {child.full_name()} bereits ca. {age_at_birth} Jahre alt.",
                        )
                # Geburt nach Tod des biologischen Elternteils
                if crel == "biological" and child.birth_date and parent.death_date:
                    pd_y = _death_year(parent)
                    if parent.gender == "f" and _compare_dates(parent.death_date, child.birth_date) == -1:
                        add(
                            "error",
                            [parent.id, child.id],
                            f"{child.full_name()} (* {child.birth_date}) wurde nach dem Tod von {parent.full_name()} († {parent.death_date}) geboren.",
                        )
                    elif parent.gender != "f" and cb_y is not None and pd_y is not None and (cb_y - pd_y) > 1:
                        add(
                            "warning",
                            [parent.id, child.id],
                            f"{child.full_name()} (* {child.birth_date}) wurde mehr als ein Jahr nach dem Tod von {parent.full_name()} († {parent.death_date}) geboren.",
                        )

        # Zwillings- / Mehrlings-Plausibilität (abweichende Geburtsjahre)
        for grp in getattr(fam, "twin_groups", []) or []:
            twin_persons = [tp for cid in grp if (tp := tree.get_person(cid)) is not None]
            known_years = {y for tp in twin_persons if (y := _birth_year(tp)) is not None}
            if len(known_years) > 1:
                names_str = ", ".join(
                    f"{tp.full_name()} (* {tp.birth_date or '?'})" for tp in twin_persons
                )
                add(
                    "warning",
                    [tp.id for tp in twin_persons],
                    f"Zwillinge/Mehrlinge mit unterschiedlichen Geburtsjahren: {names_str}.",
                )

    # 3. Mögliche Duplikate
    person_list = list(tree.persons.values())
    for i in range(len(person_list)):
        p1 = person_list[i]
        gn1 = _norm_text(p1.given_names)
        surnames1 = {s for s in (_norm_text(p1.surname), _norm_text(p1.birth_name)) if s}
        if not gn1 or not surnames1:
            continue
        by1 = _birth_year(p1)
        for j in range(i + 1, len(person_list)):
            p2 = person_list[j]
            gn2 = _norm_text(p2.given_names)
            if gn1 != gn2:
                continue
            surnames2 = {s for s in (_norm_text(p2.surname), _norm_text(p2.birth_name)) if s}
            if not (surnames1 & surnames2):
                continue
            by2 = _birth_year(p2)
            if by1 is None or by2 is None or by1 == by2:
                add(
                    "warning",
                    [p1.id, p2.id],
                    f"Mögliches Duplikat: {p1.full_name()} (* {p1.birth_date or '?'}) und {p2.full_name()} (* {p2.birth_date or '?'}).",
                )

    # 4. Isolierte Personen (nur bei mehr als 1 Person im Stammbaum)
    if len(tree.persons) > 1:
        connected: set[str] = set()
        for fam in tree.families.values():
            members = [pid for pid in fam.partner_ids + fam.child_ids if pid in tree.persons]
            if len(set(members)) > 1:
                connected.update(members)
        for p in tree.persons.values():
            if p.id not in connected:
                add(
                    "info",
                    [p.id],
                    f"{p.full_name()} hat keine familiären Verbindungen im Stammbaum.",
                )

    issues.sort(key=lambda item: _SEVERITY_ORDER.get(item["severity"], 99))
    return issues


# ---------------------------------------------------------------------------
# 3. Geburtstags- & Jubiläumskalender
# ---------------------------------------------------------------------------

def upcoming_calendar(
    tree: FamilyTree, today: date | None = None, limit: int = 30
) -> list[dict]:
    """Ermittelt bevorstehende Geburtstage (lebende Personen) und Hochzeitstage (aktive Paare).

    Sortiert nach days_until aufsteigend.
    """
    ref = today or date.today()
    entries: list[dict] = []

    # Geburtstage lebender Personen
    for p in tree.persons.values():
        if p.death_date:
            continue
        year, month, day = _parse_date_parts(p.birth_date)
        if month is None or day is None:
            continue
        nxt = _next_occurrence(ref, month, day)
        if nxt is None:
            continue
        days_until = (nxt - ref).days
        years = (nxt.year - year) if year is not None and nxt.year >= year else None
        subtitle = (
            f"wird {years} Jahre alt (* {p.birth_date})"
            if years is not None
            else f"* {p.birth_date}"
        )
        entries.append({
            "days_until": days_until,
            "date_str": p.birth_date,
            "next_date": nxt.strftime("%d.%m.%Y"),
            "kind": "birthday",
            "years": years,
            "title": f"Geburtstag: {p.full_name()}",
            "subtitle": subtitle,
            "person_ids": [p.id],
        })

    # Hochzeitstage aktiver Ehen / Partnerschaften
    for fam in tree.families.values():
        if not fam.marriage_date or fam.divorce_date:
            continue
        rel = getattr(fam, "relation_type", "married")
        if rel not in ("married", "partnership"):
            continue
        partners = [tree.persons[pid] for pid in fam.partner_ids if pid in tree.persons]
        if not partners or any(p.death_date for p in partners):
            continue
        year, month, day = _parse_date_parts(fam.marriage_date)
        if month is None or day is None:
            continue
        nxt = _next_occurrence(ref, month, day)
        if nxt is None:
            continue
        days_until = (nxt - ref).days
        years = (nxt.year - year) if year is not None and nxt.year >= year else None
        names = " & ".join(p.full_name() for p in partners)
        anniv_name = ANNIVERSARY_NAMES.get(years) if years is not None else None
        if rel == "partnership":
            title = f"Jahrestag: {names}"
            if years is not None:
                subtitle = f"{years}. Jahrestag (seit {fam.marriage_date})"
            else:
                subtitle = f"seit {fam.marriage_date}"
        else:
            title = f"Hochzeitstag: {names}"
            if years is not None and anniv_name:
                subtitle = f"{years}. Hochzeitstag – {anniv_name} (oo {fam.marriage_date})"
            elif years is not None:
                subtitle = f"{years}. Hochzeitstag (oo {fam.marriage_date})"
            else:
                subtitle = f"oo {fam.marriage_date}"
        entries.append({
            "days_until": days_until,
            "date_str": fam.marriage_date,
            "next_date": nxt.strftime("%d.%m.%Y"),
            "kind": "anniversary",
            "years": years,
            "title": title,
            "subtitle": subtitle,
            "person_ids": [p.id for p in partners],
        })

    entries.sort(key=lambda e: (e["days_until"], e["title"]))
    if limit is not None:
        return entries[: max(0, limit)]
    return entries


def monthly_birthday_list(
    tree: FamilyTree,
    include_deceased: bool = False,
    reference_year: int | None = None,
) -> list[dict]:
    """Erstellt eine nach Monaten (Januar–Dezember) gruppierte Geburtstagsliste.

    Liefert immer alle 12 Monate in Reihenfolge 1..12:
    ``[{"month": 1..12, "month_name": str, "entries": [...]}]``.
    Jeder Eintrag enthält ``person_id``, ``name``, ``day``, ``month``, ``birth_year``,
    ``birth_date``, ``age``, ``deceased``, ``death_date`` und ist nach
    ``(day, birth_year or 9999, name)`` sortiert.
    """
    ref_year = reference_year if reference_year is not None else date.today().year
    by_month: dict[int, list[dict]] = {m: [] for m in range(1, 13)}

    for p in tree.persons.values():
        deceased = bool(p.death_date.strip())
        if deceased and not include_deceased:
            continue
        year, month, day = _parse_date_parts(p.birth_date)
        if month is None or day is None:
            continue

        age: int | None = None
        if year is not None:
            if deceased:
                dy = _death_year(p)
                if dy is not None and dy >= year:
                    age = dy - year
            elif ref_year >= year:
                age = ref_year - year

        by_month[month].append({
            "person_id": p.id,
            "name": p.full_name(),
            "day": day,
            "month": month,
            "birth_year": year,
            "birth_date": p.birth_date,
            "age": age,
            "deceased": deceased,
            "death_date": p.death_date,
        })

    result: list[dict] = []
    for m in range(1, 13):
        entries = sorted(
            by_month[m],
            key=lambda e: (
                e["day"],
                e["birth_year"] if e["birth_year"] is not None else 9999,
                e["name"].lower(),
            ),
        )
        result.append({
            "month": m,
            "month_name": GERMAN_MONTHS[m - 1],
            "entries": entries,
        })
    return result


def _collect_monthly_anniversaries(
    tree: FamilyTree,
    include_deceased: bool = False,
    reference_year: int | None = None,
) -> dict[int, list[dict]]:
    """Sammelt aktive Hochzeits-/Jahrestage gruppiert nach Monat 1..12."""
    ref_year = reference_year if reference_year is not None else date.today().year
    by_month: dict[int, list[dict]] = {m: [] for m in range(1, 13)}

    for fam in tree.families.values():
        if not fam.marriage_date or fam.divorce_date:
            continue
        rel = getattr(fam, "relation_type", "married")
        if rel not in ("married", "partnership"):
            continue
        partners = [tree.persons[pid] for pid in fam.partner_ids if pid in tree.persons]
        if not partners:
            continue
        if not include_deceased and any(p.death_date.strip() for p in partners):
            continue
        year, month, day = _parse_date_parts(fam.marriage_date)
        if month is None or day is None:
            continue

        years = (ref_year - year) if (year is not None and ref_year >= year) else None
        names = " & ".join(p.full_name() for p in partners)
        anniv_name = ANNIVERSARY_NAMES.get(years) if (years is not None and rel == "married") else None
        by_month[month].append({
            "family_id": fam.id,
            "names": names,
            "day": day,
            "month": month,
            "marriage_year": year,
            "marriage_date": fam.marriage_date,
            "marriage_place": fam.marriage_place,
            "years": years,
            "anniversary_name": anniv_name,
            "relation_type": rel,
        })

    for m in range(1, 13):
        by_month[m].sort(
            key=lambda e: (
                e["day"],
                e["marriage_year"] if e["marriage_year"] is not None else 9999,
                e["names"].lower(),
            )
        )
    return by_month


def _ics_escape(text: str) -> str:
    return (
        (text or "")
        .replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def _ics_fold_line(line: str) -> str:
    """Faltet eine iCalendar-Zeile gemäß RFC 5545 auf maximal 75 Oktette."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    chunks: list[str] = []
    cur = ""
    limit = 75
    for ch in line:
        cand = cur + ch
        if len(cand.encode("utf-8")) > limit:
            chunks.append(cur)
            cur = " " + ch
            limit = 75
        else:
            cur = cand
    if cur:
        chunks.append(cur)
    return "\r\n".join(chunks)


def export_birthdays_ics(
    tree: FamilyTree,
    path: str | Path,
    include_deceased: bool = False,
    include_anniversaries: bool = True,
) -> Path:
    """Exportiert Geburtstage (und optional Hochzeitstage) als RFC-5545-iCalendar (.ics)."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    today = date.today()
    dtstamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Gideon's Stammbaum//Geburtstagskalender//DE",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Geburtstagskalender",
    ]

    months = monthly_birthday_list(tree, include_deceased=include_deceased, reference_year=today.year)
    for m_block in months:
        for entry in m_block["entries"]:
            start_year = entry["birth_year"] if entry["birth_year"] is not None and entry["birth_year"] >= 1 else today.year
            start_dt = _safe_date(start_year, entry["month"], entry["day"])
            if start_dt is None:
                continue
            end_dt = start_dt + timedelta(days=1)

            summary = f"Geburtstag: {entry['name']}"
            desc_parts = [f"* {entry['birth_date']}"]
            if entry["deceased"]:
                desc_parts.append(f"† {entry['death_date']}")
            description = " · ".join(desc_parts)

            lines.extend([
                "BEGIN:VEVENT",
                f"UID:birthday-{entry['person_id']}@gideons-stammbaum",
                f"DTSTAMP:{dtstamp}",
                f"DTSTART;VALUE=DATE:{start_dt.strftime('%Y%m%d')}",
                f"DTEND;VALUE=DATE:{end_dt.strftime('%Y%m%d')}",
                "RRULE:FREQ=YEARLY",
                f"SUMMARY:{_ics_escape(summary)}",
                f"DESCRIPTION:{_ics_escape(description)}",
                "CATEGORIES:Geburtstag",
                "TRANSP:TRANSPARENT",
                "END:VEVENT",
            ])

    if include_anniversaries:
        anniv_by_month = _collect_monthly_anniversaries(
            tree, include_deceased=include_deceased, reference_year=today.year
        )
        for m in range(1, 13):
            for anniv in anniv_by_month[m]:
                start_year = (
                    anniv["marriage_year"]
                    if anniv["marriage_year"] is not None and anniv["marriage_year"] >= 1
                    else today.year
                )
                start_dt = _safe_date(start_year, anniv["month"], anniv["day"])
                if start_dt is None:
                    continue
                end_dt = start_dt + timedelta(days=1)
                prefix = "Jahrestag" if anniv["relation_type"] == "partnership" else "Hochzeitstag"
                summary = f"{prefix}: {anniv['names']}"
                desc = f"oo {anniv['marriage_date']}"
                if anniv["marriage_place"]:
                    desc += f" in {anniv['marriage_place']}"

                lines.extend([
                    "BEGIN:VEVENT",
                    f"UID:anniversary-{anniv['family_id']}@gideons-stammbaum",
                    f"DTSTAMP:{dtstamp}",
                    f"DTSTART;VALUE=DATE:{start_dt.strftime('%Y%m%d')}",
                    f"DTEND;VALUE=DATE:{end_dt.strftime('%Y%m%d')}",
                    "RRULE:FREQ=YEARLY",
                    f"SUMMARY:{_ics_escape(summary)}",
                    f"DESCRIPTION:{_ics_escape(desc)}",
                    f"CATEGORIES:{prefix}",
                    "TRANSP:TRANSPARENT",
                    "END:VEVENT",
                ])

    lines.append("END:VCALENDAR")
    folded = "\r\n".join(_ics_fold_line(line) for line in lines) + "\r\n"
    out_path.write_bytes(folded.encode("utf-8"))
    return out_path


def export_birthday_calendar_html(
    tree: FamilyTree,
    path: str | Path,
    theme_name: str = "Klassisch",
    include_deceased: bool = False,
    include_anniversaries: bool = True,
    title: str = "Geburtstagskalender",
) -> Path:
    """Erzeugt einen druckfertigen HTML-Jahres-Wandkalender (3×4-Raster Jan–Dez) im gewählten Theme."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    theme = get_theme(theme_name)
    today = date.today()
    ref_year = today.year
    months = monthly_birthday_list(tree, include_deceased=include_deceased, reference_year=ref_year)
    anniv_by_month = (
        _collect_monthly_anniversaries(tree, include_deceased=include_deceased, reference_year=ref_year)
        if include_anniversaries
        else {m: [] for m in range(1, 13)}
    )

    total_birthdays = sum(len(m["entries"]) for m in months)
    total_anniversaries = sum(len(anniv_by_month[m]) for m in range(1, 13))

    month_cards_html: list[str] = []
    for m_block in months:
        m = m_block["month"]
        m_name = m_block["month_name"]

        combined: list[tuple[int, int, str, str]] = []
        for entry in m_block["entries"]:
            day_str = f"{entry['day']:02d}."
            year_bit = f"* {entry['birth_year']}" if entry["birth_year"] is not None else f"* {entry['birth_date']}"
            if entry["deceased"]:
                meta = f"{year_bit} · † {entry['death_date']}"
                row_cls = "cal-item is-deceased"
            else:
                age_bit = f" ({entry['age']} J.)" if entry["age"] is not None else ""
                meta = f"{year_bit}{age_bit}"
                row_cls = "cal-item is-birthday"
            item_html = (
                f'<li class="{row_cls}">'
                f'<span class="cal-day">{day_str}</span>'
                f'<span class="cal-main">'
                f'<span class="cal-name">{html.escape(entry["name"])}</span>'
                f'<span class="cal-meta">{html.escape(meta)}</span>'
                f'</span>'
                f'</li>'
            )
            combined.append((entry["day"], 0, entry["name"].lower(), item_html))

        for anniv in anniv_by_month[m]:
            day_str = f"{anniv['day']:02d}."
            meta_parts: list[str] = []
            if anniv["marriage_year"] is not None:
                meta_parts.append(f"seit {anniv['marriage_year']}")
            if anniv["years"] is not None:
                yr_txt = f"{anniv['years']}. " + (
                    anniv["anniversary_name"] if anniv["anniversary_name"] else "Hochzeitstag"
                )
                meta_parts.append(yr_txt)
            meta = " · ".join(meta_parts) if meta_parts else anniv["marriage_date"]
            item_html = (
                f'<li class="cal-item is-anniversary">'
                f'<span class="cal-day">{day_str}</span>'
                f'<span class="cal-main">'
                f'<span class="cal-name"><span class="anniv-sym">oo</span> {html.escape(anniv["names"])}</span>'
                f'<span class="cal-meta">{html.escape(meta)}</span>'
                f'</span>'
                f'</li>'
            )
            combined.append((anniv["day"], 1, anniv["names"].lower(), item_html))

        combined.sort(key=lambda t: (t[0], t[1], t[2]))
        count = len(combined)
        if combined:
            list_html = '<ul class="cal-list">' + "".join(t[3] for t in combined) + "</ul>"
        else:
            list_html = '<div class="cal-empty">Keine Einträge</div>'

        month_cards_html.append(
            f'<section class="month-card">'
            f'<header class="month-head">'
            f'<h2>{html.escape(m_name)}</h2>'
            f'<span class="month-count">{count}</span>'
            f'</header>'
            f'{list_html}'
            f'</section>'
        )

    subtitle_parts = [f"Jahr {ref_year}", f"{total_birthdays} Geburtstage"]
    if include_anniversaries:
        subtitle_parts.append(f"{total_anniversaries} Hochzeitstage (oo)")
    subtitle = " · ".join(subtitle_parts)

    doc_html = f"""<!DOCTYPE html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(title)}</title>
  <style>
    :root {{
      --bg: {theme["bg"]};
      --box-fill: {theme["box_fill"]};
      --box-outline: {theme["box_outline"]};
      --box-shadow: {theme["box_shadow"]};
      --text: {theme["text"]};
      --subtext: {theme["subtext"]};
      --line: {theme["line"]};
      --accent: {theme["accent"]};
      --header-bg: {theme.get("header_bg", theme["box_fill"])};
      --couple-color: {theme.get("couple_married", theme["accent"])};
    }}

    * {{
      box-sizing: border-box;
    }}

    body {{
      margin: 0;
      padding: 24px;
      background: var(--bg);
      color: var(--text);
      font-family: Georgia, "Palatino Linotype", "Book Antiqua", "Times New Roman", serif;
      line-height: 1.4;
    }}

    .wall-calendar {{
      max-width: 1280px;
      margin: 0 auto;
    }}

    .cal-header {{
      background: var(--box-fill);
      border: 2px solid var(--box-outline);
      border-radius: 12px;
      padding: 22px 28px;
      margin-bottom: 22px;
      text-align: center;
      box-shadow: 0 6px 20px rgba(0, 0, 0, 0.06);
    }}

    .cal-kicker {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.74rem;
      text-transform: uppercase;
      letter-spacing: 0.2em;
      color: var(--accent);
      margin-bottom: 6px;
    }}

    .cal-header h1 {{
      margin: 0 0 6px;
      font-size: 2rem;
      color: var(--text);
    }}

    .cal-sub {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.9rem;
      color: var(--subtext);
    }}

    .months-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 16px;
    }}

    .month-card {{
      background: var(--box-fill);
      border: 1px solid var(--box-outline);
      border-top: 4px solid var(--accent);
      border-radius: 10px;
      padding: 14px 16px;
      box-shadow: 0 3px 10px rgba(0, 0, 0, 0.04);
      break-inside: avoid;
      page-break-inside: avoid;
      display: flex;
      flex-direction: column;
    }}

    .month-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-bottom: 8px;
      margin-bottom: 8px;
      border-bottom: 1px solid var(--box-shadow);
    }}

    .month-head h2 {{
      margin: 0;
      font-size: 1.15rem;
      color: var(--text);
    }}

    .month-count {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.75rem;
      font-weight: 600;
      padding: 2px 8px;
      border-radius: 999px;
      background: var(--bg);
      border: 1px solid var(--box-shadow);
      color: var(--subtext);
    }}

    .cal-list {{
      list-style: none;
      margin: 0;
      padding: 0;
    }}

    .cal-item {{
      display: grid;
      grid-template-columns: 32px 1fr;
      gap: 8px;
      align-items: baseline;
      padding: 5px 0;
      border-bottom: 1px dotted var(--box-shadow);
      font-size: 0.9rem;
    }}

    .cal-item:last-child {{
      border-bottom: none;
    }}

    .cal-day {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-weight: 700;
      font-size: 0.84rem;
      color: var(--accent);
      text-align: right;
    }}

    .cal-main {{
      display: flex;
      flex-direction: column;
      min-width: 0;
    }}

    .cal-name {{
      font-weight: 600;
      color: var(--text);
    }}

    .cal-meta {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.78rem;
      color: var(--subtext);
    }}

    .is-anniversary .cal-day,
    .anniv-sym {{
      color: var(--couple-color);
      font-weight: 700;
    }}

    .is-deceased .cal-name {{
      opacity: 0.78;
    }}

    .cal-empty {{
      font-style: italic;
      font-size: 0.85rem;
      color: var(--subtext);
      padding: 10px 0;
      text-align: center;
      opacity: 0.75;
    }}

    .cal-footer {{
      margin-top: 20px;
      text-align: center;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.8rem;
      color: var(--subtext);
    }}

    @media (max-width: 900px) {{
      .months-grid {{
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }}
    }}

    @media (max-width: 600px) {{
      .months-grid {{
        grid-template-columns: 1fr;
      }}
    }}

    @media print {{
      @page {{
        size: A4 landscape;
        margin: 10mm;
      }}
      body {{
        padding: 0;
        background: #ffffff;
        font-size: 9.5pt;
        -webkit-print-color-adjust: exact;
        print-color-adjust: exact;
      }}
      .wall-calendar {{
        max-width: none;
      }}
      .cal-header {{
        padding: 10px 16px;
        margin-bottom: 10px;
        box-shadow: none;
      }}
      .cal-header h1 {{
        font-size: 1.45rem;
      }}
      .months-grid {{
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 8px;
      }}
      .month-card {{
        padding: 8px 10px;
        box-shadow: none;
      }}
      .cal-item {{
        padding: 3px 0;
        font-size: 8.5pt;
      }}
    }}
  </style>
</head>
<body>
  <main class="wall-calendar">
    <header class="cal-header">
      <div class="cal-kicker">Gideon&rsquo;s Stammbaum &middot; Jahres-Wandkalender</div>
      <h1>{html.escape(title)}</h1>
      <div class="cal-sub">{html.escape(subtitle)}</div>
    </header>
    <div class="months-grid">
      {"".join(month_cards_html)}
    </div>
    <footer class="cal-footer">
      Erstellt mit Gideon&rsquo;s Stammbaum am {today.strftime("%d.%m.%Y")} &middot; Theme: {html.escape(theme_name)}
    </footer>
  </main>
</body>
</html>
"""
    out_path.write_text(doc_html, encoding="utf-8")
    return out_path

