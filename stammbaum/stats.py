"""Statistiken über den Stammbaum (GUI-frei, testbar)."""

from __future__ import annotations

from collections import Counter

from .model import FamilyTree, date_sort_key


def _birth_year(p) -> int | None:
    key = date_sort_key(p.birth_date)
    if len(key) >= 4 and key[:4].isdigit():
        return int(key[:4])
    return None


def _death_year(p) -> int | None:
    key = date_sort_key(p.death_date)
    if len(key) >= 4 and key[:4].isdigit():
        return int(key[:4])
    return None


def compute_statistics(tree: FamilyTree, reference_year: int = 2025) -> dict:
    persons = list(tree.persons.values())
    living = [p for p in persons if not p.death_date]
    deceased = [p for p in persons if p.death_date]
    lifespans = []
    for p in deceased:
        b, d = _birth_year(p), _death_year(p)
        if b is not None and d is not None and d >= b:
            lifespans.append(d - b)
    ages = []
    for p in living:
        b = _birth_year(p)
        if b is not None:
            ages.append(max(0, reference_year - b))
    given = Counter(p.given_names.split()[0] for p in persons if p.given_names.strip())
    surnames = Counter((p.surname or p.birth_name) for p in persons if (p.surname or p.birth_name))
    places = Counter(p.birth_place for p in persons if p.birth_place)
    event_kinds = Counter(ev.kind for p in persons for ev in p.events)
    for fam in tree.families.values():
        if fam.marriage_date:
            event_kinds["Hochzeit"] += 1
        if fam.divorce_date:
            event_kinds["Scheidung"] += 1
    births = sorted(y for y in (_birth_year(p) for p in persons) if y is not None)
    return {
        "persons_total": len(persons),
        "living": len(living),
        "deceased": len(deceased),
        "families": len(tree.families),
        "avg_age_living": round(sum(ages) / len(ages), 1) if ages else None,
        "avg_lifespan": round(sum(lifespans) / len(lifespans), 1) if lifespans else None,
        "youngest_birth_year": births[-1] if births else None,
        "oldest_birth_year": births[0] if births else None,
        "top_given_names": given.most_common(5),
        "top_surnames": surnames.most_common(5),
        "top_birth_places": places.most_common(5),
        "events_by_kind": event_kinds.most_common(),
    }


def timeline(tree: FamilyTree) -> list[tuple[str, str, str]]:
    """Alle Ereignisse chronologisch sortiert: (sortkey, datum, beschreibung)."""
    entries = []
    for p in tree.persons.values():
        if p.birth_date:
            entries.append((date_sort_key(p.birth_date) or "9999", p.birth_date,
                            f"Geburt: {p.full_name()}" + (f" ({p.birth_place})" if p.birth_place else "")))
        if p.death_date:
            entries.append((date_sort_key(p.death_date) or "9999", p.death_date,
                            f"Tod: {p.full_name()}"))
        for ev in p.events:
            entries.append((date_sort_key(ev.date) or "9999", ev.date,
                            f"{ev.kind}: {p.full_name()}" + (f" ({ev.place})" if ev.place else "")))
    for fam in tree.families.values():
        label = " & ".join(tree.persons[pid].full_name() for pid in fam.partner_ids if pid in tree.persons)
        if fam.marriage_date:
            entries.append((date_sort_key(fam.marriage_date) or "9999", fam.marriage_date,
                            f"Hochzeit: {label}"))
        if fam.divorce_date:
            entries.append((date_sort_key(fam.divorce_date) or "9999", fam.divorce_date,
                            f"Scheidung: {label}"))
    entries.sort(key=lambda e: e[0])
    return entries
