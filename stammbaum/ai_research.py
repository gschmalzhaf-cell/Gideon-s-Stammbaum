"""KI-gestützte Ahnenforschung (Lücken-Scanner, Prompt-Generator, Live-Recherche, Import & Archiv-Links).

Verwendet ausschließlich die Python-Standardbibliothek (keine externen Pakete).
Unterstützt sowohl die Nutzung mit beliebigen externen KI-Tools (Copy-&-Paste-Prompt + JSON-Import)
als auch die direkte Recherche über die angebundene KI (`AIConfig` / `call_llm`).
"""

from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .ai_assistant import (
    AIConfig,
    _norm_str,
    _normalize_gender,
    _normalize_name,
    _person_name_keys,
    _split_free_name,
    call_llm,
)
from .model import (
    EVENT_KINDS,
    GENDER_LABELS,
    Event,
    FamilyTree,
    Person,
    date_sort_key,
)

# ---------------------------------------------------------------------------
# Konstanten & Metadaten
# ---------------------------------------------------------------------------

RESEARCH_LLM_TIMEOUT = 90
RESEARCH_MAX_TOKENS = 1600

CONFIDENCE_LEVELS: tuple[str, ...] = ("high", "medium", "low")

CONFIDENCE_LABELS: dict[str, str] = {
    "high": "sicher",
    "medium": "wahrscheinlich",
    "low": "unsicher",
}

CONFIDENCE_BADGES: dict[str, str] = {
    "high": "🟢 sicher",
    "medium": "🟡 wahrscheinlich",
    "low": "🔴 unsicher",
}

VALID_RESEARCH_RELATIONS: tuple[str, ...] = (
    "father",
    "mother",
    "partner",
    "child",
    "sibling",
)

RELATION_LABELS: dict[str, str] = {
    "father": "Vater",
    "mother": "Mutter",
    "partner": "Partner/in",
    "child": "Kind",
    "sibling": "Geschwister",
}

FIELD_LABELS: dict[str, str] = {
    "given_names": "Vorname",
    "middle_names": "Weitere Vornamen",
    "birth_given_names": "Geburtsvorname",
    "birth_name": "Geburtsname",
    "surname": "Familienname",
    "gender": "Geschlecht",
    "title": "Titel",
    "nickname": "Spitzname",
    "birth_date": "Geburtsdatum",
    "birth_place": "Geburtsort",
    "death_date": "Sterbedatum",
    "death_place": "Sterbeort",
    "occupation": "Beruf",
    "notes": "Notizen",
    "parents": "Eltern",
    "partners": "Partner/in",
}

DIRECT_PERSON_FIELDS: tuple[str, ...] = (
    "given_names",
    "middle_names",
    "birth_given_names",
    "birth_name",
    "surname",
    "title",
    "nickname",
    "birth_date",
    "birth_place",
    "death_date",
    "death_place",
)

_FIELD_ALIASES: dict[str, str] = {
    "given_name": "given_names",
    "first_name": "given_names",
    "vorname": "given_names",
    "vornamen": "given_names",
    "middle_name": "middle_names",
    "weitere_vornamen": "middle_names",
    "birth_given_name": "birth_given_names",
    "geburtsvorname": "birth_given_names",
    "maiden_name": "birth_name",
    "geburtsname": "birth_name",
    "last_name": "surname",
    "nachname": "surname",
    "familienname": "surname",
    "geschlecht": "gender",
    "titel": "title",
    "spitzname": "nickname",
    "geburtsdatum": "birth_date",
    "geburtsort": "birth_place",
    "sterbedatum": "death_date",
    "todesdatum": "death_date",
    "sterbeort": "death_place",
    "todesort": "death_place",
    "beruf": "occupation",
    "profession": "occupation",
    "notizen": "notes",
    "note": "notes",
}

_EVENT_KIND_ALIASES: dict[str, str] = {
    "birth": "Geburt",
    "geburt": "Geburt",
    "death": "Tod",
    "tod": "Tod",
    "sterbefall": "Tod",
    "beerdigung": "Tod",
    "burial": "Tod",
    "marriage": "Hochzeit",
    "hochzeit": "Hochzeit",
    "heirat": "Hochzeit",
    "eheschließung": "Hochzeit",
    "eheschliessung": "Hochzeit",
    "divorce": "Scheidung",
    "scheidung": "Scheidung",
    "adoption": "Adoption",
    "engagement": "Verlobung",
    "verlobung": "Verlobung",
    "residence": "Umzug",
    "move": "Umzug",
    "umzug": "Umzug",
    "wohnort": "Umzug",
    "emigration": "Umzug",
    "auswanderung": "Umzug",
    "baptism": "Taufe",
    "christening": "Taufe",
    "taufe": "Taufe",
    "confirmation": "Konfirmation",
    "konfirmation": "Konfirmation",
    "kommunion": "Konfirmation",
    "occupation": "Beruf",
    "profession": "Beruf",
    "beruf": "Beruf",
    "lebensweisheit": "Lebensweisheit",
    "other": "Sonstiges",
    "sonstiges": "Sonstiges",
}

_RELATION_ALIASES: dict[str, str] = {
    "father": "father",
    "vater": "father",
    "papa": "father",
    "mother": "mother",
    "mutter": "mother",
    "mama": "mother",
    "partner": "partner",
    "spouse": "partner",
    "husband": "partner",
    "wife": "partner",
    "ehepartner": "partner",
    "ehepartnerin": "partner",
    "ehemann": "partner",
    "ehefrau": "partner",
    "partnerin": "partner",
    "child": "child",
    "son": "child",
    "daughter": "child",
    "kind": "child",
    "sohn": "child",
    "tochter": "child",
    "sibling": "sibling",
    "brother": "sibling",
    "sister": "sibling",
    "geschwister": "sibling",
    "bruder": "sibling",
    "schwester": "sibling",
}


# ---------------------------------------------------------------------------
# Datenklassen für Recherche-Vorschläge
# ---------------------------------------------------------------------------


@dataclass
class FieldSuggestion:
    """Einzelner Feld-Vorschlag aus einer KI-Recherche."""

    field: str
    label: str
    current_value: str
    proposed_value: str
    confidence: str = "medium"
    source: str = ""
    note: str = ""
    default_selected: bool = False

    @property
    def would_overwrite(self) -> bool:
        return bool(self.current_value.strip()) and (
            self.current_value.strip() != self.proposed_value.strip()
        )

    @property
    def confidence_badge(self) -> str:
        return CONFIDENCE_BADGES.get(self.confidence, CONFIDENCE_BADGES["medium"])


@dataclass
class EventSuggestion:
    """Vorgeschlagenes Lebensereignis aus einer KI-Recherche."""

    kind: str
    date: str = ""
    place: str = ""
    note: str = ""
    source: str = ""
    confidence: str = "medium"
    default_selected: bool = False

    @property
    def confidence_badge(self) -> str:
        return CONFIDENCE_BADGES.get(self.confidence, CONFIDENCE_BADGES["medium"])


@dataclass
class RelativeSuggestion:
    """Vorgeschlagene verwandte Person aus einer KI-Recherche."""

    relation: str  # "father" | "mother" | "partner" | "child" | "sibling"
    first_name: str = ""
    last_name: str = ""
    birth_date: str = ""
    birth_place: str = ""
    death_date: str = ""
    death_place: str = ""
    gender: str = "d"
    source: str = ""
    confidence: str = "medium"
    default_selected: bool = False

    @property
    def relation_label(self) -> str:
        return RELATION_LABELS.get(self.relation, self.relation)

    @property
    def full_name(self) -> str:
        return (
            " ".join(p for p in (self.first_name.strip(), self.last_name.strip()) if p)
            or "(unbenannt)"
        )

    @property
    def confidence_badge(self) -> str:
        return CONFIDENCE_BADGES.get(self.confidence, CONFIDENCE_BADGES["medium"])


@dataclass
class ResearchProposal:
    """Strukturiertes Gesamtergebnis einer KI-Recherche für eine Person."""

    person_id: str
    person_name: str = ""
    summary: str = ""
    field_suggestions: list[FieldSuggestion] = field(default_factory=list)
    event_suggestions: list[EventSuggestion] = field(default_factory=list)
    relative_suggestions: list[RelativeSuggestion] = field(default_factory=list)
    archive_tips: list[str] = field(default_factory=list)
    raw_response: str = ""

    @property
    def total_suggestions(self) -> int:
        return (
            len(self.field_suggestions)
            + len(self.event_suggestions)
            + len(self.relative_suggestions)
        )


# ---------------------------------------------------------------------------
# Interne Hilfsfunktionen
# ---------------------------------------------------------------------------


def _extract_year(date_text: str) -> int | None:
    key = date_sort_key(date_text)
    if key and len(key) >= 4 and key[:4].isdigit():
        return int(key[:4])
    m = re.search(r"\b(\d{4})\b", date_text or "")
    if m:
        year = int(m.group(1))
        if 1 <= year <= 9999:
            return year
    return None


def _is_likely_deceased(person: Person) -> bool:
    """Heuristik, ob Sterbedaten für eine Person wahrscheinlich relevant sind."""
    if person.death_date.strip() or person.death_place.strip():
        return True
    birth_year = _extract_year(person.birth_date)
    if birth_year is not None:
        return (date.today().year - birth_year) >= 100
    return False


def _person_occupations(person: Person) -> list[str]:
    result: list[str] = []
    for ev in person.events:
        if ev.kind == "Beruf":
            text = _norm_str(ev.note) or _norm_str(ev.place) or _norm_str(ev.date)
            if text:
                result.append(text)
    return result


def _siblings_of(tree: FamilyTree, person_id: str) -> list[Person]:
    result: list[Person] = []
    seen: set[str] = {person_id}
    for fam in tree.parent_families(person_id):
        for cid in fam.child_ids:
            if cid not in seen and cid in tree.persons:
                seen.add(cid)
                result.append(tree.persons[cid])
    return result


def _normalize_confidence(raw: Any) -> str:
    txt = _norm_str(raw).lower()
    if txt in ("high", "hoch", "sicher", "sehr hoch", "certain", "verified", "belegt"):
        return "high"
    if txt in ("low", "niedrig", "gering", "unsicher", "uncertain", "speculative", "vermutung"):
        return "low"
    return "medium"


def _normalize_field_name(raw: Any) -> str:
    key = _norm_str(raw).lower().replace("-", "_").replace(" ", "_")
    if key in FIELD_LABELS and key not in ("parents", "partners"):
        return key
    return _FIELD_ALIASES.get(key, "")


def _normalize_event_kind(raw: Any) -> str:
    txt = _norm_str(raw)
    if txt in EVENT_KINDS:
        return txt
    return _EVENT_KIND_ALIASES.get(txt.lower(), "Sonstiges")


def _normalize_relation(raw: Any) -> str:
    txt = _norm_str(raw).lower()
    return _RELATION_ALIASES.get(txt, "")


def _current_field_value(person: Person, field_name: str) -> str:
    if field_name in DIRECT_PERSON_FIELDS:
        return _norm_str(getattr(person, field_name, ""))
    if field_name == "gender":
        if person.gender in ("m", "f"):
            return GENDER_LABELS[person.gender]
        return ""
    if field_name == "occupation":
        occs = _person_occupations(person)
        return ", ".join(occs)
    if field_name == "notes":
        return _norm_str(person.notes)
    return ""


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extrahiert robust das erste gültige JSON-Objekt aus Rohtext, Markdown-Blöcken oder Prosa."""
    if not raw_text or not raw_text.strip():
        raise ValueError("Die Antwort ist leer und enthält keine JSON-Daten.")

    text = raw_text.strip()

    # 1. Direkt als JSON versuchen
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 2. Alle Markdown-Codeblöcke (```json ... ``` oder ``` ... ```) prüfen
    for match in re.finditer(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE):
        block = match.group(1).strip()
        try:
            parsed = json.loads(block)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    # 3. Balancierte JSON-Objekte im Fließtext via raw_decode suchen
    decoder = json.JSONDecoder()
    idx = 0
    while idx < len(text):
        brace_pos = text.find("{", idx)
        if brace_pos == -1:
            break
        try:
            parsed, _end = decoder.raw_decode(text, brace_pos)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        idx = brace_pos + 1

    raise ValueError(
        "In der Antwort konnte kein gültiges JSON-Objekt gefunden werden. "
        "Bitte prüfen, ob die KI im geforderten JSON-Format geantwortet hat."
    )


def _format_person_brief(person: Person) -> str:
    parts = [person.full_name()]
    if person.has_changed_surname():
        parts.append(f"(geb. {person.birth_name.strip()})")
    life: list[str] = []
    if person.birth_date or person.birth_place:
        life.append(
            f"* {' '.join(x for x in (person.birth_date.strip(), person.birth_place.strip()) if x)}"
        )
    if person.death_date or person.death_place:
        life.append(
            f"† {' '.join(x for x in (person.death_date.strip(), person.death_place.strip()) if x)}"
        )
    if life:
        parts.append("[" + ", ".join(life) + "]")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Lücken-Scanner
# ---------------------------------------------------------------------------


def find_missing_fields(tree: FamilyTree, person_id: str) -> list[dict[str, Any]]:
    """Erkennt fehlende genealogische Daten für eine Person.

    Gibt eine priorisierte Liste von Dictionaries zurück:
    ``{"field", "label", "category", "priority", "reason"}``.
    """
    person = tree.get_person(person_id)
    if person is None:
        return []

    missing: list[dict[str, Any]] = []
    likely_deceased = _is_likely_deceased(person)

    if not person.birth_date.strip():
        missing.append(
            {
                "field": "birth_date",
                "label": FIELD_LABELS["birth_date"],
                "category": "vital",
                "priority": 3,
                "reason": "Geburtsdatum fehlt",
            }
        )
    if not person.birth_place.strip():
        missing.append(
            {
                "field": "birth_place",
                "label": FIELD_LABELS["birth_place"],
                "category": "vital",
                "priority": 3,
                "reason": "Geburtsort fehlt",
            }
        )

    if not person.death_date.strip():
        missing.append(
            {
                "field": "death_date",
                "label": FIELD_LABELS["death_date"],
                "category": "vital" if likely_deceased else "optional",
                "priority": 3 if likely_deceased else 1,
                "reason": (
                    "Sterbedatum fehlt"
                    if likely_deceased
                    else "Sterbedatum fehlt (falls verstorben)"
                ),
            }
        )
    if not person.death_place.strip():
        if likely_deceased or person.death_date.strip():
            missing.append(
                {
                    "field": "death_place",
                    "label": FIELD_LABELS["death_place"],
                    "category": "vital",
                    "priority": 3 if person.death_date.strip() else 2,
                    "reason": "Sterbeort fehlt",
                }
            )

    if not person.birth_name.strip():
        missing.append(
            {
                "field": "birth_name",
                "label": FIELD_LABELS["birth_name"],
                "category": "bio",
                "priority": 2,
                "reason": "Geburtsname nicht hinterlegt",
            }
        )

    if not _person_occupations(person):
        missing.append(
            {
                "field": "occupation",
                "label": FIELD_LABELS["occupation"],
                "category": "bio",
                "priority": 2,
                "reason": "Kein Beruf eingetragen",
            }
        )

    parents = tree.parents(person_id)
    if len(parents) < 2:
        missing.append(
            {
                "field": "parents",
                "label": FIELD_LABELS["parents"],
                "category": "family",
                "priority": 3,
                "reason": "Beide Eltern fehlen" if len(parents) == 0 else "Ein Elternteil fehlt",
            }
        )

    spouses = tree.spouses(person_id)
    if not spouses:
        missing.append(
            {
                "field": "partners",
                "label": FIELD_LABELS["partners"],
                "category": "family",
                "priority": 1,
                "reason": "Kein Partner / keine Ehe hinterlegt",
            }
        )

    missing.sort(key=lambda item: (-item["priority"], item["label"]))
    return missing


def rank_research_candidates(tree: FamilyTree, limit: int = 20) -> list[dict[str, Any]]:
    """Bewertet und sortiert Personen nach ihren wichtigsten Datenlücken.

    Personen mit fehlenden Vitaldaten (Geburt, Eltern, ggf. Tod) stehen ganz oben.
    """
    candidates: list[dict[str, Any]] = []
    for pid, person in tree.persons.items():
        missing = find_missing_fields(tree, pid)
        if not missing:
            continue
        score = sum(int(item["priority"]) for item in missing)
        vital_count = sum(1 for item in missing if item["category"] == "vital" or item["field"] == "parents")
        candidates.append(
            {
                "person_id": pid,
                "name": person.full_name(),
                "life_span": person.life_span(),
                "missing_count": len(missing),
                "vital_missing_count": vital_count,
                "score": score,
                "missing_fields": missing,
                "missing_labels": [item["label"] for item in missing],
            }
        )

    candidates.sort(
        key=lambda c: (-c["score"], -c["vital_missing_count"], -c["missing_count"], c["name"].lower())
    )
    if limit is not None and limit > 0:
        return candidates[:limit]
    return candidates


# ---------------------------------------------------------------------------
# 1a — Prompt-Generator für beliebige KI
# ---------------------------------------------------------------------------


def build_research_prompt(
    tree: FamilyTree,
    person_id: str,
    focus_fields: list[str] | None = None,
    custom_hint: str = "",
    include_relatives: bool = True,
    include_events: bool = True,
) -> str:
    """Erstellt einen kopierfertigen deutschen Ahnenforschungs-Prompt für beliebige KIs.

    Enthält alle bekannten Fakten, optional den Familienkontext, explizite Datenlücken,
    strenge Anti-Halluzinations- & Quellenregeln sowie ein kompaktes JSON-Antwortschema.
    """
    person = tree.get_person(person_id)
    if person is None:
        raise ValueError(f"Person nicht gefunden: {person_id}")

    missing = find_missing_fields(tree, person_id)
    if focus_fields:
        focus_set = {f.strip() for f in focus_fields if f and f.strip()}
        selected_missing = [m for m in missing if m["field"] in focus_set]
        # Falls der Nutzer Felder fokussiert, die nicht in missing waren, trotzdem auflisten
        known_fields = {m["field"] for m in selected_missing}
        for fname in focus_fields:
            norm_f = fname.strip()
            if norm_f and norm_f not in known_fields:
                selected_missing.append(
                    {
                        "field": norm_f,
                        "label": FIELD_LABELS.get(norm_f, norm_f),
                        "reason": f"Gezielt angefragt ({FIELD_LABELS.get(norm_f, norm_f)})",
                    }
                )
    else:
        selected_missing = missing

    lines: list[str] = [
        "Du bist ein sorgfältiger, quellenorientierter Ahnenforscher und Genealoge.",
        "Bitte recherchiere fehlende biografische und genealogische Daten zu folgender Person "
        "aus einem Stammbaum und liefere deine Ergebnisse im unten vorgegebenen JSON-Format.",
        "",
        "## Bekannte Daten zur Zielperson",
        f"- Vollständiger Name: {person.full_name()}",
    ]
    if person.given_names.strip():
        lines.append(f"- Vorname(n): {person.all_given_names()}")
    if person.birth_given_names.strip():
        lines.append(f"- Geburtsvorname: {person.birth_given_names.strip()}")
    if person.birth_name.strip():
        lines.append(f"- Geburtsname: {person.birth_name.strip()}")
    if person.surname.strip():
        lines.append(f"- Familienname: {person.surname.strip()}")
    if person.gender in ("m", "f"):
        lines.append(f"- Geschlecht: {GENDER_LABELS[person.gender]}")
    if person.birth_date.strip():
        lines.append(f"- Geburtsdatum: {person.birth_date.strip()}")
    if person.birth_place.strip():
        lines.append(f"- Geburtsort: {person.birth_place.strip()}")
    if person.death_date.strip():
        lines.append(f"- Sterbedatum: {person.death_date.strip()}")
    if person.death_place.strip():
        lines.append(f"- Sterbeort: {person.death_place.strip()}")
    occs = _person_occupations(person)
    if occs:
        lines.append(f"- Bekannter Beruf: {', '.join(occs)}")
    if person.notes.strip():
        snippet = person.notes.strip().replace("\n", " | ")[:400]
        lines.append(f"- Notizen: {snippet}")

    if include_events and person.events:
        lines.append("")
        lines.append("## Bekannte Ereignisse der Person")
        for ev in person.events:
            ev_parts = [ev.kind]
            if ev.date.strip():
                ev_parts.append(f"Datum: {ev.date.strip()}")
            if ev.place.strip():
                ev_parts.append(f"Ort: {ev.place.strip()}")
            if ev.note.strip():
                ev_parts.append(f"Hinweis: {ev.note.strip()}")
            lines.append("- " + " | ".join(ev_parts))

    if include_relatives:
        parents = tree.parents(person_id)
        spouses = tree.spouses(person_id)
        children = tree.children(person_id)
        siblings = _siblings_of(tree, person_id)
        partner_fams = tree.partner_families(person_id)

        rel_lines: list[str] = []
        if parents:
            rel_lines.append("- Eltern: " + "; ".join(_format_person_brief(p) for p in parents))
        if spouses:
            rel_lines.append("- Partner/in: " + "; ".join(_format_person_brief(p) for p in spouses))
        for fam in partner_fams:
            if fam.marriage_date.strip() or fam.marriage_place.strip():
                m_info = " ".join(
                    x for x in (fam.marriage_date.strip(), fam.marriage_place.strip()) if x
                )
                rel_lines.append(f"- Eheschließung: {m_info}")
        if children:
            rel_lines.append("- Kinder: " + "; ".join(_format_person_brief(c) for c in children))
        if siblings:
            rel_lines.append("- Geschwister: " + "; ".join(_format_person_brief(s) for s in siblings))

        if rel_lines:
            lines.append("")
            lines.append("## Familienkontext")
            lines.extend(rel_lines)

    lines.append("")
    lines.append("## Gesuchte / fehlende Daten")
    if selected_missing:
        for item in selected_missing:
            lines.append(f"- {item['label']} ({item['field']}): {item['reason']}")
    else:
        lines.append(
            "- Ergänzende Lebensereignisse (z. B. Taufe, Hochzeit, Beruf, Wohnorte), "
            "Quellenbelege und weitere Verwandte"
        )

    if custom_hint and custom_hint.strip():
        lines.append("")
        lines.append("## Zusätzliche Hinweise des Nutzers")
        lines.append(custom_hint.strip())

    allowed_events = ", ".join(EVENT_KINDS)
    lines.extend(
        [
            "",
            "## Wichtige Regeln (Anti-Halluzination & Quellenpflicht)",
            "1. Keine Daten erfinden oder raten! Wenn zu einem Feld keine belastbaren Angaben "
            "vorliegen, lasse es weg statt zu spekulieren.",
            "2. Markiere jede Angabe ehrlich mit einer Konfidenz: "
            "\"high\" (sicher belegt), \"medium\" (wahrscheinlich/plausibel) oder "
            "\"low\" (unsicher/nur Vermutung).",
            "3. Nenne zu jedem Vorschlag möglichst eine konkrete Quelle, ein Archiv oder eine "
            "Fundstelle (z. B. Kirchenbuch, Standesamt, FamilySearch, CompGen/GEDBAS, Matricula, "
            "Archion, Wikipedia, Adressbuch).",
            "4. Überschreibe bekannte Fakten nur, wenn ein klarer Quellenbeleg dagegen spricht, "
            "und begründe dies im Feld \"note\".",
            "5. Falls du keine gesicherten Daten findest, liefere leere Listen für fields/events/relatives "
            "und gib stattdessen konkrete, hilfreiche Archiv- und Recherchetipps in \"archive_tips\".",
            "",
            "## Erwartetes Antwortformat (JSON)",
            "Antworte bitte mit genau einem gültigen JSON-Objekt (gern in einem ```json ... ``` Block):",
            "```json",
            "{",
            '  "summary": "Kurze Zusammenfassung der Recherche auf Deutsch",',
            '  "fields": [',
            "    {",
            '      "field": "birth_date | birth_place | death_date | death_place | birth_name | surname | given_names | middle_names | title | nickname | gender | occupation",',
            '      "value": "Vorgeschlagener Wert",',
            '      "confidence": "high | medium | low",',
            '      "source": "Konkrete Quelle oder Archiv",',
            '      "note": "Optionaler Hinweis zur Einordnung"',
            "    }",
            "  ],",
            '  "events": [',
            "    {",
            f'      "kind": "einer von: {allowed_events}",',
            '      "date": "TT.MM.JJJJ oder JJJJ",',
            '      "place": "Ort",',
            '      "note": "Beschreibung",',
            '      "confidence": "high | medium | low",',
            '      "source": "Quelle"',
            "    }",
            "  ],",
            '  "relatives": [',
            "    {",
            '      "relation": "father | mother | partner | child | sibling",',
            '      "first_name": "Vorname(n)",',
            '      "last_name": "Nachname / Geburtsname",',
            '      "birth_date": "",',
            '      "birth_place": "",',
            '      "death_date": "",',
            '      "death_place": "",',
            '      "gender": "m | f | d",',
            '      "confidence": "high | medium | low",',
            '      "source": "Quelle"',
            "    }",
            "  ],",
            '  "archive_tips": [',
            '    "Konkreter Tipp zu passenden Archiven, Kirchenbüchern, Standesämtern oder Datenbanken"',
            "  ]",
            "}",
            "```",
        ]
    )

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 1b — Live-Recherche über angebundene KI
# ---------------------------------------------------------------------------


def run_ai_research(
    tree: FamilyTree,
    person_id: str,
    config: AIConfig,
    focus_fields: list[str] | None = None,
    custom_hint: str = "",
    include_relatives: bool = True,
    include_events: bool = True,
    timeout: int = RESEARCH_LLM_TIMEOUT,
) -> ResearchProposal:
    """Führt eine KI-Recherche über den konfigurierten Anbieter (`AIConfig`) durch.

    Nutzt `call_llm` mit `json_mode=True` (inkl. automatischem Fallback für Endpunkte
    ohne `response_format`), `max_tokens=1600` und `timeout=90`.
    """
    user_prompt = build_research_prompt(
        tree=tree,
        person_id=person_id,
        focus_fields=focus_fields,
        custom_hint=custom_hint,
        include_relatives=include_relatives,
        include_events=include_events,
    )
    system_prompt = (
        "Du bist ein präziser, quellenorientierter deutscher Genealoge und Ahnenforscher. "
        "Erfinde niemals Lebensdaten, Orte oder Verwandte. "
        "Markiere Unsicherheiten ehrlich mit confidence=\"low\" und gib hilfreiche Archiv-Tipps. "
        "Antworte AUSSCHLIESSLICH mit einem gültigen JSON-Objekt gemäß dem vorgegebenen Schema."
    )

    raw_reply = call_llm(
        config=config,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        json_mode=True,
        timeout=timeout,
        max_tokens=RESEARCH_MAX_TOKENS,
    )
    return parse_research_response(raw_reply, tree, person_id)


# ---------------------------------------------------------------------------
# 1c — Import-Parser & selektive Übernahme
# ---------------------------------------------------------------------------


def _existing_relative_keys(tree: FamilyTree, person_id: str) -> dict[str, set[str]]:
    by_rel: dict[str, set[str]] = {rel: set() for rel in VALID_RESEARCH_RELATIONS}
    for p in tree.parents(person_id):
        for k in _person_name_keys(p):
            by_rel["father"].add(k)
            by_rel["mother"].add(k)
    for p in tree.spouses(person_id):
        for k in _person_name_keys(p):
            by_rel["partner"].add(k)
    for c in tree.children(person_id):
        for k in _person_name_keys(c):
            by_rel["child"].add(k)
    for s in _siblings_of(tree, person_id):
        for k in _person_name_keys(s):
            by_rel["sibling"].add(k)
    return by_rel


def parse_research_response(
    raw_text: str,
    tree: FamilyTree,
    person_id: str,
) -> ResearchProposal:
    """Parst die Antwort einer beliebigen KI (JSON, Markdown-Codeblock oder Prosa + JSON).

    Erzeugt ein strukturiertes `ResearchProposal` mit Überschreibschutz:
    `default_selected=True` gilt bei Feldern NUR, wenn der aktuelle Wert leer ist
    UND `confidence != "low"`.
    """
    person = tree.get_person(person_id)
    if person is None:
        raise ValueError(f"Person nicht gefunden: {person_id}")

    data = _extract_json_object(raw_text)

    summary = _norm_str(data.get("summary") or data.get("zusammenfassung"))

    # --- 1. Feld-Vorschläge ---
    raw_fields = data.get("fields")
    if raw_fields is None:
        raw_fields = data.get("field_suggestions")
    field_items: list[dict[str, Any]] = []
    if isinstance(raw_fields, list):
        field_items = [item for item in raw_fields if isinstance(item, dict)]
    elif isinstance(raw_fields, dict):
        for k, v in raw_fields.items():
            if isinstance(v, dict):
                entry = dict(v)
                entry.setdefault("field", k)
                field_items.append(entry)
            elif v is not None:
                field_items.append({"field": k, "value": v})

    field_suggestions: list[FieldSuggestion] = []
    seen_fields: set[tuple[str, str]] = set()
    for item in field_items:
        fname = _normalize_field_name(item.get("field") or item.get("name") or item.get("key"))
        if not fname:
            continue
        raw_val = (
            item.get("value")
            if item.get("value") is not None
            else item.get("proposed_value", item.get("wert"))
        )
        proposed_val = _norm_str(raw_val)
        if not proposed_val:
            continue
        if fname == "gender":
            norm_g = _normalize_gender(proposed_val)
            if norm_g not in ("m", "f", "d"):
                continue
            proposed_val = GENDER_LABELS[norm_g]

        current_val = _current_field_value(person, fname)
        if current_val.strip().lower() == proposed_val.strip().lower():
            continue

        dedup_key = (fname, proposed_val.lower())
        if dedup_key in seen_fields:
            continue
        seen_fields.add(dedup_key)

        confidence = _normalize_confidence(item.get("confidence") or item.get("konfidenz"))
        source = _norm_str(item.get("source") or item.get("quelle"))
        note = _norm_str(item.get("note") or item.get("hinweis"))
        default_sel = (not bool(current_val.strip())) and (confidence != "low")

        field_suggestions.append(
            FieldSuggestion(
                field=fname,
                label=FIELD_LABELS.get(fname, fname),
                current_value=current_val,
                proposed_value=proposed_val,
                confidence=confidence,
                source=source,
                note=note,
                default_selected=default_sel,
            )
        )

    # --- 2. Ereignis-Vorschläge (dedupliziert gegen bestehende Ereignisse) ---
    raw_events = data.get("events")
    if raw_events is None:
        raw_events = data.get("event_suggestions")
    existing_ev_sigs: set[tuple[str, str, str, str]] = {
        (
            e.kind.strip().lower(),
            e.date.strip().lower(),
            e.place.strip().lower(),
            e.note.strip().lower(),
        )
        for e in person.events
    }
    event_suggestions: list[EventSuggestion] = []
    if isinstance(raw_events, list):
        for item in raw_events:
            if not isinstance(item, dict):
                continue
            kind = _normalize_event_kind(item.get("kind") or item.get("type") or item.get("typ"))
            ev_date = _norm_str(item.get("date") or item.get("datum"))
            ev_place = _norm_str(item.get("place") or item.get("ort"))
            ev_note = _norm_str(item.get("note") or item.get("description") or item.get("hinweis"))
            if not (ev_date or ev_place or ev_note):
                continue
            sig = (kind.lower(), ev_date.lower(), ev_place.lower(), ev_note.lower())
            if sig in existing_ev_sigs:
                continue
            existing_ev_sigs.add(sig)

            confidence = _normalize_confidence(item.get("confidence") or item.get("konfidenz"))
            source = _norm_str(item.get("source") or item.get("quelle"))
            event_suggestions.append(
                EventSuggestion(
                    kind=kind,
                    date=ev_date,
                    place=ev_place,
                    note=ev_note,
                    source=source,
                    confidence=confidence,
                    default_selected=(confidence != "low"),
                )
            )

    # --- 3. Verwandten-Vorschläge ---
    raw_relatives = data.get("relatives")
    if raw_relatives is None:
        raw_relatives = data.get("relative_suggestions")
    existing_rels = _existing_relative_keys(tree, person_id)
    seen_rel_sigs: set[tuple[str, str]] = set()
    relative_suggestions: list[RelativeSuggestion] = []

    if isinstance(raw_relatives, list):
        for item in raw_relatives:
            if not isinstance(item, dict):
                continue
            relation = _normalize_relation(item.get("relation") or item.get("beziehung"))
            if relation not in VALID_RESEARCH_RELATIONS:
                continue

            first_name = _norm_str(
                item.get("first_name") or item.get("given_names") or item.get("vorname")
            )
            last_name = _norm_str(
                item.get("last_name")
                or item.get("surname")
                or item.get("birth_name")
                or item.get("nachname")
            )
            if not first_name and not last_name:
                combined = _norm_str(item.get("name") or item.get("full_name"))
                if combined:
                    first_name, last_name = _split_free_name(combined)
            if not first_name and not last_name:
                continue

            norm_full = _normalize_name(f"{first_name} {last_name}".strip())
            if not norm_full:
                continue
            if (relation, norm_full) in seen_rel_sigs:
                continue
            seen_rel_sigs.add((relation, norm_full))

            gender_raw = item.get("gender") or item.get("geschlecht")
            gender = _normalize_gender(gender_raw) if gender_raw else "d"
            if gender == "d":
                if relation == "father":
                    gender = "m"
                elif relation == "mother":
                    gender = "f"

            confidence = _normalize_confidence(item.get("confidence") or item.get("konfidenz"))
            source = _norm_str(item.get("source") or item.get("quelle"))
            already_linked = norm_full in existing_rels.get(relation, set())

            relative_suggestions.append(
                RelativeSuggestion(
                    relation=relation,
                    first_name=first_name,
                    last_name=last_name,
                    birth_date=_norm_str(item.get("birth_date") or item.get("geburtsdatum")),
                    birth_place=_norm_str(item.get("birth_place") or item.get("geburtsort")),
                    death_date=_norm_str(item.get("death_date") or item.get("sterbedatum")),
                    death_place=_norm_str(item.get("death_place") or item.get("sterbeort")),
                    gender=gender,
                    source=source,
                    confidence=confidence,
                    default_selected=(confidence != "low") and (not already_linked),
                )
            )

    # --- 4. Archiv- & Recherchetipps ---
    raw_tips = data.get("archive_tips")
    if raw_tips is None:
        raw_tips = data.get("research_tips") or data.get("tips") or data.get("tipps")
    archive_tips: list[str] = []
    if isinstance(raw_tips, list):
        for tip in raw_tips:
            if isinstance(tip, str):
                cleaned = tip.strip()
                if cleaned and cleaned not in archive_tips:
                    archive_tips.append(cleaned)
            elif isinstance(tip, dict):
                parts = [
                    _norm_str(tip.get("title") or tip.get("archive")),
                    _norm_str(tip.get("tip") or tip.get("text") or tip.get("note")),
                ]
                cleaned = ": ".join(p for p in parts if p)
                if cleaned and cleaned not in archive_tips:
                    archive_tips.append(cleaned)

    return ResearchProposal(
        person_id=person_id,
        person_name=person.full_name(),
        summary=summary,
        field_suggestions=field_suggestions,
        event_suggestions=event_suggestions,
        relative_suggestions=relative_suggestions,
        archive_tips=archive_tips,
        raw_response=raw_text,
    )


def _select_indices(
    items: list[Any],
    selection: list[int] | set[int] | list[str] | set[str] | None,
    *,
    allow_field_names: bool = False,
) -> list[int]:
    if selection is None:
        return [i for i, item in enumerate(items) if getattr(item, "default_selected", False)]
    selected: list[int] = []
    if allow_field_names and any(isinstance(x, str) for x in selection):
        wanted_names = {str(x).strip() for x in selection if isinstance(x, str)}
        for i, item in enumerate(items):
            if getattr(item, "field", None) in wanted_names:
                selected.append(i)
    for x in selection:
        if isinstance(x, int) and not isinstance(x, bool) and 0 <= x < len(items):
            if x not in selected:
                selected.append(x)
    return selected


def apply_research_proposal(
    tree: FamilyTree,
    person_id: str,
    proposal: ResearchProposal,
    selected_fields: list[int] | set[int] | list[str] | set[str] | None = None,
    selected_events: list[int] | set[int] | None = None,
    selected_relatives: list[int] | set[int] | None = None,
    append_sources_to_notes: bool = True,
) -> dict[str, Any]:
    """Übernimmt ausschließlich die ausgewählten Recherche-Vorschläge sicher in den Stammbaum.

    Gibt ein strukturiertes Ergebnis-Dictionary zurück:
    ``{"updated_fields", "added_events", "added_relatives", "sources_recorded", "summary_text"}``.
    """
    person = tree.get_person(person_id)
    if person is None:
        raise ValueError(f"Person nicht gefunden: {person_id}")

    field_idxs = _select_indices(
        proposal.field_suggestions, selected_fields, allow_field_names=True
    )
    event_idxs = _select_indices(proposal.event_suggestions, selected_events)
    relative_idxs = _select_indices(proposal.relative_suggestions, selected_relatives)

    updated_fields: list[str] = []
    added_events = 0
    added_relatives: list[str] = []
    accepted_sources: list[str] = []

    existing_ev_sigs: set[tuple[str, str, str, str]] = {
        (
            e.kind.strip().lower(),
            e.date.strip().lower(),
            e.place.strip().lower(),
            e.note.strip().lower(),
        )
        for e in person.events
    }

    # --- 1. Felder übernehmen ---
    for idx in field_idxs:
        sug = proposal.field_suggestions[idx]
        val = sug.proposed_value.strip()
        if not val:
            continue

        if sug.field in DIRECT_PERSON_FIELDS:
            setattr(person, sug.field, val)
            updated_fields.append(sug.field)
        elif sug.field == "gender":
            person.gender = _normalize_gender(val)
            updated_fields.append("gender")
        elif sug.field == "occupation":
            sig = ("beruf", "", "", val.lower())
            if sig not in existing_ev_sigs:
                person.events.append(Event(kind="Beruf", note=val))
                existing_ev_sigs.add(sig)
                added_events += 1
            updated_fields.append("occupation")
        elif sug.field == "notes":
            if not person.notes.strip():
                person.notes = val
            elif val not in person.notes:
                person.notes = f"{person.notes.rstrip()}\n{val}"
            updated_fields.append("notes")

        if sug.source.strip():
            accepted_sources.append(f"{sug.label}: {sug.source.strip()}")

    # --- 2. Ereignisse übernehmen ---
    for idx in event_idxs:
        ev_sug = proposal.event_suggestions[idx]
        kind = _normalize_event_kind(ev_sug.kind)
        sig = (
            kind.lower(),
            ev_sug.date.strip().lower(),
            ev_sug.place.strip().lower(),
            ev_sug.note.strip().lower(),
        )
        if sig in existing_ev_sigs:
            continue
        person.events.append(
            Event(
                kind=kind,
                date=ev_sug.date.strip(),
                place=ev_sug.place.strip(),
                note=ev_sug.note.strip(),
            )
        )
        existing_ev_sigs.add(sig)
        added_events += 1
        if ev_sug.source.strip():
            accepted_sources.append(f"Ereignis {kind}: {ev_sug.source.strip()}")

    # --- 3. Verwandte anlegen & verknüpfen ---
    for idx in relative_idxs:
        rel = proposal.relative_suggestions[idx]
        gender = _normalize_gender(rel.gender)
        if gender == "d":
            if rel.relation == "father":
                gender = "m"
            elif rel.relation == "mother":
                gender = "f"

        rel_notes = f"[KI-Recherche] Quelle: {rel.source.strip()}" if (append_sources_to_notes and rel.source.strip()) else ""
        new_person = Person(
            given_names=rel.first_name.strip(),
            birth_name=rel.last_name.strip(),
            surname=rel.last_name.strip(),
            gender=gender,
            birth_date=rel.birth_date.strip(),
            birth_place=rel.birth_place.strip(),
            death_date=rel.death_date.strip(),
            death_place=rel.death_place.strip(),
            notes=rel_notes,
        )

        if rel.relation in ("father", "mother"):
            tree.add_parent(person_id, new_person)
        elif rel.relation == "partner":
            tree.add_partner(person_id, new_person)
        elif rel.relation == "child":
            tree.add_child(person_id, new_person)
        elif rel.relation == "sibling":
            tree.add_person(new_person)
            parent_fams = tree.parent_families(person_id)
            if parent_fams:
                fam = parent_fams[0]
                if new_person.id not in fam.child_ids:
                    fam.child_ids.append(new_person.id)
            else:
                fam = tree.add_family()
                fam.child_ids = [person_id, new_person.id]
        else:
            continue

        added_relatives.append(f"{rel.relation_label}: {new_person.full_name()}")
        if rel.source.strip():
            accepted_sources.append(
                f"{rel.relation_label} ({new_person.full_name()}): {rel.source.strip()}"
            )

    # --- 4. Quellenhinweise in Notizen sichern ---
    sources_recorded = 0
    if append_sources_to_notes and accepted_sources:
        unique_sources = list(dict.fromkeys(accepted_sources))
        new_lines: list[str] = []
        for src in unique_sources:
            line = f"[KI-Recherche] Quelle: {src}"
            if line not in person.notes:
                new_lines.append(line)
        if new_lines:
            block = "\n".join(new_lines)
            if person.notes.strip():
                person.notes = f"{person.notes.rstrip()}\n\n{block}"
            else:
                person.notes = block
            sources_recorded = len(new_lines)

    # --- 5. Deutsche Zusammenfassung ---
    summary_parts: list[str] = []
    if updated_fields:
        summary_parts.append(f"{len(updated_fields)} Feld(er) aktualisiert")
    if added_events:
        summary_parts.append(f"{added_events} Ereignis(se) hinzugefügt")
    if added_relatives:
        summary_parts.append(f"{len(added_relatives)} Verwandte(r) verknüpft")
    if sources_recorded:
        summary_parts.append(f"{sources_recorded} Quellenhinweis(e) in Notizen gespeichert")

    if summary_parts:
        summary_text = f"Für {person.full_name()} übernommen: " + ", ".join(summary_parts) + "."
    else:
        summary_text = f"Keine Änderungen für {person.full_name()} übernommen."

    return {
        "updated_fields": updated_fields,
        "added_events": added_events,
        "added_relatives": added_relatives,
        "sources_recorded": sources_recorded,
        "summary_text": summary_text,
    }


# ---------------------------------------------------------------------------
# 1d — Bonus: Direkt-Suchlinks für Genealogie-Archive
# ---------------------------------------------------------------------------


def build_archive_search_urls(person: Person) -> list[dict[str, str]]:
    """Erstellt vorausgefüllte Direkt-Suchlinks für deutsche & internationale Genealogie-Archive."""
    given = person.given_names.strip()
    surname = (person.birth_name.strip() or person.effective_surname()).strip()
    place = person.birth_place.strip() or person.death_place.strip()
    birth_year = _extract_year(person.birth_date)
    full_query = " ".join(p for p in (given, surname) if p).strip() or person.full_name()
    full_with_place = " ".join(p for p in (given, surname, place) if p).strip() or full_query

    q_given = urllib.parse.quote_plus(given)
    q_surname = urllib.parse.quote_plus(surname)
    q_place = urllib.parse.quote_plus(place)
    q_full = urllib.parse.quote_plus(full_query)
    q_full_place = urllib.parse.quote_plus(full_with_place)

    # FamilySearch
    fs_params: list[str] = []
    if given:
        fs_params.append(f"q.givenName={q_given}")
    if surname:
        fs_params.append(f"q.surname={q_surname}")
    if place:
        fs_params.append(f"q.birthLikePlace={q_place}")
    if birth_year is not None:
        fs_params.append(f"q.birthLikeDate.from={birth_year - 2}")
        fs_params.append(f"q.birthLikeDate.to={birth_year + 2}")
    fs_url = "https://www.familysearch.org/search/record/results"
    if fs_params:
        fs_url += "?" + "&".join(fs_params)

    # CompGen / GEDBAS
    gedbas_params: list[str] = []
    if surname:
        gedbas_params.append(f"lastname={q_surname}")
    if given:
        gedbas_params.append(f"firstname={q_given}")
    if place:
        gedbas_params.append(f"placename={q_place}")
    gedbas_url = "https://gedbas.genealogy.net/search/simple"
    if gedbas_params:
        gedbas_url += "?" + "&".join(gedbas_params)

    # Matricula Online (Kirchenbücher nach Ort)
    matricula_query = q_place if place else q_full
    matricula_url = f"https://data.matricula-online.eu/de/suchen/?place={matricula_query}"

    # Archion (Evangelische Kirchenbücher nach Ort)
    archion_query = q_place if place else q_full
    archion_url = f"https://www.archion.de/de/suche?tx_archion_search%5Bquery%5D={archion_query}"

    # Find a Grave
    fag_params: list[str] = []
    if given:
        fag_params.append(f"firstname={q_given}")
    if surname:
        fag_params.append(f"lastname={q_surname}")
    if birth_year is not None:
        fag_params.append(f"birthyear={birth_year}")
    fag_url = "https://www.findagrave.com/memorial/search"
    if fag_params:
        fag_url += "?" + "&".join(fag_params)

    # Wikipedia (DE)
    wiki_url = f"https://de.wikipedia.org/w/index.php?search={q_full_place}"

    return [
        {
            "id": "familysearch",
            "name": "FamilySearch",
            "description": "Internationale Kirchenbücher, Zensus- und Standesamtsregister",
            "url": fs_url,
        },
        {
            "id": "compgen",
            "name": "CompGen / GEDBAS",
            "description": "Deutsche Genealogie-Datenbank des Vereins für Computergenealogie",
            "url": gedbas_url,
        },
        {
            "id": "matricula",
            "name": "Matricula Online",
            "description": "Kostenlose katholische Kirchenbücher (DE/AT/Europa) nach Ort",
            "url": matricula_url,
        },
        {
            "id": "archion",
            "name": "Archion",
            "description": "Evangelische Kirchenbücher in Deutschland nach Ort",
            "url": archion_url,
        },
        {
            "id": "findagrave",
            "name": "Find a Grave",
            "description": "Grabsteine und Friedhofsregister weltweit",
            "url": fag_url,
        },
        {
            "id": "wikipedia",
            "name": "Wikipedia (DE)",
            "description": "Biografische Einträge und historische Ortsartikel",
            "url": wiki_url,
        },
    ]
