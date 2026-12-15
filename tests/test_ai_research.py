"""Unit-Tests für stammbaum.ai_research (Lücken-Scanner, Prompt, KI-Recherche, Import & Archiv-Links)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from stammbaum.ai_assistant import AIConfig
from stammbaum.ai_research import (
    RESEARCH_LLM_TIMEOUT,
    RESEARCH_MAX_TOKENS,
    EventSuggestion,
    FieldSuggestion,
    RelativeSuggestion,
    ResearchProposal,
    apply_research_proposal,
    build_archive_search_urls,
    build_research_prompt,
    find_missing_fields,
    parse_research_response,
    rank_research_candidates,
    run_ai_research,
)
from stammbaum.model import Event, FamilyTree, Person


def _build_sample_tree() -> tuple[FamilyTree, dict[str, str]]:
    """Erstellt einen kleinen Test-Stammbaum mit bekannten und fehlenden Daten."""
    tree = FamilyTree()

    father = tree.add_person(
        Person(
            given_names="Johann",
            birth_name="Schäfer",
            surname="Schäfer",
            gender="m",
            birth_date="1862",
            birth_place="Stuttgart",
            death_date="1930",
            death_place="Stuttgart",
            events=[Event(kind="Beruf", note="Bäckermeister")],
        )
    )
    mother = tree.add_person(
        Person(
            given_names="Maria",
            birth_name="Weber",
            surname="Schäfer",
            gender="f",
            birth_date="1865",
            birth_place="Esslingen",
            death_date="1941",
            death_place="Stuttgart",
        )
    )
    # Zielperson mit mehreren Lücken (kein Geburtsort, kein Sterbedatum/-ort trotz Geburt 1890, kein Beruf)
    target = tree.add_person(
        Person(
            given_names="Karl",
            surname="Schäfer",
            gender="m",
            birth_date="12.04.1890",
            events=[Event(kind="Taufe", date="20.04.1890", place="Stuttgart", note="Stiftskirche")],
        )
    )
    sibling = tree.add_person(
        Person(
            given_names="Anna",
            birth_name="Schäfer",
            surname="Schäfer",
            gender="f",
            birth_date="1893",
        )
    )
    partner = tree.add_person(
        Person(
            given_names="Frieda",
            birth_name="Müller",
            surname="Schäfer",
            gender="f",
            birth_date="1892",
            birth_place="Ulm",
        )
    )
    child = tree.add_person(
        Person(
            given_names="Wilhelm",
            birth_name="Schäfer",
            surname="Schäfer",
            gender="m",
            birth_date="1920",
            birth_place="München",
        )
    )
    # Sehr unvollständige historische Person ohne Eltern
    incomplete = tree.add_person(
        Person(
            given_names="Heinrich",
            surname="Unbekannt",
            gender="m",
            birth_date="1810",
        )
    )

    pfam = tree.link_partners(father.id, mother.id, relation_type="married")
    pfam.marriage_date = "1888"
    pfam.marriage_place = "Stuttgart"
    pfam.child_ids.extend([target.id, sibling.id])

    tfam = tree.link_partners(target.id, partner.id, relation_type="married")
    tfam.marriage_date = "1918"
    tfam.marriage_place = "Ulm"
    tfam.child_ids.append(child.id)

    ids = {
        "father": father.id,
        "mother": mother.id,
        "target": target.id,
        "sibling": sibling.id,
        "partner": partner.id,
        "child": child.id,
        "incomplete": incomplete.id,
    }
    return tree, ids


class TestGapScanner(unittest.TestCase):
    def test_find_missing_fields_detects_vital_and_bio_gaps(self):
        tree, ids = _build_sample_tree()
        missing = find_missing_fields(tree, ids["target"])
        fields = {m["field"]: m for m in missing}

        self.assertNotIn("birth_date", fields)
        self.assertIn("birth_place", fields)
        self.assertEqual(fields["birth_place"]["priority"], 3)
        # Geboren 1890 -> wahrscheinlich verstorben -> Sterbedaten vital
        self.assertIn("death_date", fields)
        self.assertEqual(fields["death_date"]["priority"], 3)
        self.assertIn("death_place", fields)
        self.assertIn("birth_name", fields)
        self.assertIn("occupation", fields)
        # Hat beide Eltern und Partner
        self.assertNotIn("parents", fields)
        self.assertNotIn("partners", fields)

    def test_find_missing_fields_unknown_person_returns_empty(self):
        tree, _ = _build_sample_tree()
        self.assertEqual(find_missing_fields(tree, "does-not-exist"), [])

    def test_find_missing_fields_living_person_low_death_priority(self):
        tree = FamilyTree()
        living = tree.add_person(
            Person(
                given_names="Lena",
                birth_name="Test",
                surname="Test",
                birth_date="15.05.2005",
                birth_place="Berlin",
            )
        )
        missing = {m["field"]: m for m in find_missing_fields(tree, living.id)}
        self.assertIn("death_date", missing)
        self.assertEqual(missing["death_date"]["priority"], 1)
        self.assertNotIn("death_place", missing)

    def test_rank_research_candidates_orders_by_missing_vital_fields(self):
        tree, ids = _build_sample_tree()
        ranked = rank_research_candidates(tree, limit=5)
        self.assertLessEqual(len(ranked), 5)
        self.assertGreater(len(ranked), 0)
        # Heinrich (geb. 1810, ohne Eltern/Geburtsort/Sterbedaten/Partner/Beruf) sollte ganz oben stehen
        self.assertEqual(ranked[0]["person_id"], ids["incomplete"])
        self.assertGreater(ranked[0]["score"], ranked[-1]["score"])
        self.assertIn("missing_labels", ranked[0])
        self.assertIn("Eltern", ranked[0]["missing_labels"])


class TestPromptGeneration(unittest.TestCase):
    def test_build_research_prompt_includes_facts_context_rules_and_schema(self):
        tree, ids = _build_sample_tree()
        prompt = build_research_prompt(
            tree,
            ids["target"],
            custom_hint="Region Württemberg, evangelisch",
            include_relatives=True,
            include_events=True,
        )
        # Bekannte Fakten
        self.assertIn("Karl Schäfer", prompt)
        self.assertIn("12.04.1890", prompt)
        # Familienkontext
        self.assertIn("Johann Schäfer", prompt)
        self.assertIn("Maria Schäfer", prompt)
        self.assertIn("Frieda Schäfer", prompt)
        self.assertIn("Wilhelm Schäfer", prompt)
        self.assertIn("Anna Schäfer", prompt)
        self.assertIn("1918 Ulm", prompt)
        # Ereignisse
        self.assertIn("Stiftskirche", prompt)
        # Zusatzhinweis
        self.assertIn("Region Württemberg, evangelisch", prompt)
        # Lücken
        self.assertIn("birth_place", prompt)
        self.assertIn("death_date", prompt)
        # Anti-Halluzination & JSON-Schema
        self.assertIn("Keine Daten erfinden", prompt)
        self.assertIn('"archive_tips"', prompt)
        self.assertIn('"relatives"', prompt)
        self.assertIn('"confidence"', prompt)

    def test_build_research_prompt_respects_flags_and_focus_fields(self):
        tree, ids = _build_sample_tree()
        prompt = build_research_prompt(
            tree,
            ids["target"],
            focus_fields=["birth_place", "occupation"],
            include_relatives=False,
            include_events=False,
        )
        self.assertNotIn("Familienkontext", prompt)
        self.assertNotIn("Stiftskirche", prompt)
        self.assertIn("Geburtsort (birth_place)", prompt)
        self.assertIn("Beruf (occupation)", prompt)

    def test_build_research_prompt_invalid_person_raises(self):
        tree, _ = _build_sample_tree()
        with self.assertRaises(ValueError):
            build_research_prompt(tree, "missing-id")


class TestRunAIResearch(unittest.TestCase):
    def test_run_ai_research_calls_llm_and_parses_proposal(self):
        tree, ids = _build_sample_tree()
        cfg = AIConfig(provider="mistral", api_key="test-key")
        fake_json = json.dumps(
            {
                "summary": "Geburtsort und Beruf aus Kirchenbuch ermittelt.",
                "fields": [
                    {
                        "field": "birth_place",
                        "value": "Stuttgart",
                        "confidence": "high",
                        "source": "Kirchenbuch Stiftskirche Stuttgart 1890",
                    },
                    {
                        "field": "occupation",
                        "value": "Schreinermeister",
                        "confidence": "medium",
                        "source": "Adressbuch Stuttgart 1922",
                    },
                ],
                "events": [],
                "relatives": [],
                "archive_tips": ["Landeskirchliches Archiv Stuttgart (Archion)"],
            },
            ensure_ascii=False,
        )

        with mock.patch("stammbaum.ai_research.call_llm", return_value=fake_json) as mocked:
            proposal = run_ai_research(
                tree,
                ids["target"],
                cfg,
                custom_hint="evangelisch",
            )

        mocked.assert_called_once()
        kwargs = mocked.call_args.kwargs
        self.assertTrue(kwargs["json_mode"])
        self.assertEqual(kwargs["timeout"], RESEARCH_LLM_TIMEOUT)
        self.assertEqual(kwargs["max_tokens"], RESEARCH_MAX_TOKENS)
        self.assertIn("evangelisch", kwargs["user_prompt"])

        self.assertIsInstance(proposal, ResearchProposal)
        self.assertEqual(proposal.person_id, ids["target"])
        self.assertEqual(len(proposal.field_suggestions), 2)
        self.assertEqual(proposal.archive_tips, ["Landeskirchliches Archiv Stuttgart (Archion)"])


class TestParseResearchResponse(unittest.TestCase):
    def test_parse_messy_markdown_and_prose_with_overwrite_protection(self):
        tree, ids = _build_sample_tree()
        raw = (
            "Hier sind die Ergebnisse meiner Recherche {Hinweis: nur Entwurf}:\n\n"
            "```text\nkein json hier\n```\n\n"
            "```json\n"
            "{\n"
            '  "summary": "Einige Daten gefunden.",\n'
            '  "fields": [\n'
            '    {"field": "birth_date", "value": "13.04.1890", "confidence": "high", "source": "Standesamt"},\n'
            '    {"field": "birth_place", "value": "Stuttgart", "confidence": "high", "source": "Kirchenbuch"},\n'
            '    {"field": "death_date", "value": "ca. 1960", "confidence": "low", "source": "Vermutung"},\n'
            '    {"field": "surname", "value": "Schäfer", "confidence": "high", "source": "Identisch"}\n'
            "  ],\n"
            '  "events": [\n'
            '    {"kind": "Taufe", "date": "20.04.1890", "place": "Stuttgart", "note": "Stiftskirche", "confidence": "high"},\n'
            '    {"kind": "baptism", "date": "21.04.1890", "place": "Stuttgart", "note": "Neuer Eintrag", "confidence": "medium", "source": "Archion"},\n'
            '    {"kind": "Umzug", "date": "1919", "place": "München", "note": "Zuzug", "confidence": "low"}\n'
            "  ],\n"
            '  "relatives": [\n'
            '    {"relation": "Vater", "first_name": "Johann", "last_name": "Schäfer", "confidence": "high"},\n'
            '    {"relation": "Bruder", "first_name": "Otto", "last_name": "Schäfer", "birth_date": "1895", "confidence": "medium", "source": "Standesamt"}\n'
            "  ],\n"
            '  "archive_tips": ["Stadtarchiv Stuttgart prüfen"]\n'
            "}\n"
            "```\n\n"
            "Viel Erfolg bei der weiteren Forschung!"
        )

        proposal = parse_research_response(raw, tree, ids["target"])

        # Identisches Feld (surname == Schäfer) wird herausgefiltert -> 3 Vorschläge
        self.assertEqual(len(proposal.field_suggestions), 3)
        by_field = {s.field: s for s in proposal.field_suggestions}

        # Überschreibschutz: birth_date existiert bereits ("12.04.1890") -> default_selected=False!
        self.assertTrue(by_field["birth_date"].would_overwrite)
        self.assertFalse(by_field["birth_date"].default_selected)

        # Leeres Feld + confidence="high" -> default_selected=True
        self.assertFalse(by_field["birth_place"].would_overwrite)
        self.assertTrue(by_field["birth_place"].default_selected)

        # Leeres Feld + confidence="low" -> default_selected=False
        self.assertFalse(by_field["death_date"].would_overwrite)
        self.assertFalse(by_field["death_date"].default_selected)

        # Duplikat-Ereignis (Taufe 20.04.1890 Stiftskirche) herausgefiltert -> 2 neue Ereignisse
        self.assertEqual(len(proposal.event_suggestions), 2)
        self.assertEqual(proposal.event_suggestions[0].kind, "Taufe")
        self.assertTrue(proposal.event_suggestions[0].default_selected)
        self.assertEqual(proposal.event_suggestions[1].kind, "Umzug")
        self.assertFalse(proposal.event_suggestions[1].default_selected)

        # Verwandte: Johann (bereits als Vater verknüpft) -> default_selected=False; Otto (neu) -> True
        self.assertEqual(len(proposal.relative_suggestions), 2)
        by_rel_name = {r.first_name: r for r in proposal.relative_suggestions}
        self.assertFalse(by_rel_name["Johann"].default_selected)
        self.assertTrue(by_rel_name["Otto"].default_selected)
        self.assertEqual(by_rel_name["Otto"].relation, "sibling")

        self.assertEqual(proposal.archive_tips, ["Stadtarchiv Stuttgart prüfen"])

    def test_parse_embedded_json_without_fences_and_dict_fields(self):
        tree, ids = _build_sample_tree()
        raw = (
            'Ergebnis: {"summary": "Kurzfassung", '
            '"fields": {"birth_place": {"value": "Esslingen", "confidence": "sicher", "source": "GEDBAS"}, '
            '"birth_name": "Schäfer"}, '
            '"archive_tips": [{"archive": "Archion", "tip": "Kirchenbuch Esslingen"}]} Ende.'
        )
        proposal = parse_research_response(raw, tree, ids["target"])
        by_field = {s.field: s for s in proposal.field_suggestions}
        self.assertEqual(by_field["birth_place"].proposed_value, "Esslingen")
        self.assertEqual(by_field["birth_place"].confidence, "high")
        self.assertTrue(by_field["birth_place"].default_selected)
        self.assertEqual(by_field["birth_name"].proposed_value, "Schäfer")
        self.assertEqual(proposal.archive_tips, ["Archion: Kirchenbuch Esslingen"])

    def test_parse_invalid_text_raises_value_error(self):
        tree, ids = _build_sample_tree()
        with self.assertRaises(ValueError):
            parse_research_response("Leider habe ich keine Daten gefunden.", tree, ids["target"])
        with self.assertRaises(ValueError):
            parse_research_response("", tree, ids["target"])


class TestApplyResearchProposal(unittest.TestCase):
    def test_apply_defaults_respects_overwrite_protection_and_records_sources(self):
        tree, ids = _build_sample_tree()
        proposal = ResearchProposal(
            person_id=ids["target"],
            person_name="Karl Schäfer",
            field_suggestions=[
                FieldSuggestion(
                    field="birth_date",
                    label="Geburtsdatum",
                    current_value="12.04.1890",
                    proposed_value="13.04.1890",
                    confidence="high",
                    source="Abweichende Quelle",
                    default_selected=False,
                ),
                FieldSuggestion(
                    field="birth_place",
                    label="Geburtsort",
                    current_value="",
                    proposed_value="Stuttgart",
                    confidence="high",
                    source="Kirchenbuch Stuttgart",
                    default_selected=True,
                ),
                FieldSuggestion(
                    field="occupation",
                    label="Beruf",
                    current_value="",
                    proposed_value="Schreiner",
                    confidence="medium",
                    source="Adressbuch 1922",
                    default_selected=True,
                ),
                FieldSuggestion(
                    field="death_date",
                    label="Sterbedatum",
                    current_value="",
                    proposed_value="1960",
                    confidence="low",
                    source="Unsicher",
                    default_selected=False,
                ),
            ],
            event_suggestions=[
                EventSuggestion(
                    kind="Umzug",
                    date="1919",
                    place="München",
                    note="Wohnortwechsel",
                    source="Meldekarte",
                    confidence="high",
                    default_selected=True,
                )
            ],
            relative_suggestions=[
                RelativeSuggestion(
                    relation="sibling",
                    first_name="Otto",
                    last_name="Schäfer",
                    birth_date="1895",
                    gender="m",
                    source="Standesamt Stuttgart",
                    confidence="high",
                    default_selected=True,
                )
            ],
        )

        result = apply_research_proposal(tree, ids["target"], proposal)
        target = tree.get_person(ids["target"])
        assert target is not None

        # Bestehendes birth_date blieb unangetastet, low-confidence death_date ebenfalls
        self.assertEqual(target.birth_date, "12.04.1890")
        self.assertEqual(target.death_date, "")
        # Default-selektierte Felder wurden übernommen
        self.assertEqual(target.birth_place, "Stuttgart")
        self.assertEqual(result["updated_fields"], ["birth_place", "occupation"])
        # Beruf + Umzug = 2 neue Ereignisse
        self.assertEqual(result["added_events"], 2)
        self.assertTrue(any(e.kind == "Beruf" and e.note == "Schreiner" for e in target.events))
        self.assertTrue(any(e.kind == "Umzug" and e.place == "München" for e in target.events))
        # Bruder Otto wurde in der Elternfamilie ergänzt
        self.assertEqual(len(result["added_relatives"]), 1)
        parent_fam = tree.parent_families(ids["target"])[0]
        sibling_names = [tree.persons[cid].full_name() for cid in parent_fam.child_ids]
        self.assertIn("Otto Schäfer", sibling_names)
        # Quellenhinweise in Notizen
        self.assertGreaterEqual(result["sources_recorded"], 3)
        self.assertIn("[KI-Recherche] Quelle: Geburtsort: Kirchenbuch Stuttgart", target.notes)
        self.assertIn("übernommen", result["summary_text"])

    def test_apply_explicit_selection_and_all_relative_types(self):
        tree = FamilyTree()
        p = tree.add_person(Person(given_names="Max", surname="Mustermann", birth_date="1900"))
        proposal = ResearchProposal(
            person_id=p.id,
            person_name=p.full_name(),
            field_suggestions=[
                FieldSuggestion(
                    field="birth_date",
                    label="Geburtsdatum",
                    current_value="1900",
                    proposed_value="01.01.1900",
                    confidence="high",
                    source="Standesamt",
                    default_selected=False,
                ),
            ],
            relative_suggestions=[
                RelativeSuggestion(relation="father", first_name="Hans", last_name="Mustermann", confidence="high", default_selected=True),
                RelativeSuggestion(relation="mother", first_name="Greta", last_name="Klein", confidence="high", default_selected=True),
                RelativeSuggestion(relation="partner", first_name="Clara", last_name="Berger", confidence="high", default_selected=True),
                RelativeSuggestion(relation="child", first_name="Paul", last_name="Mustermann", confidence="high", default_selected=True),
                RelativeSuggestion(relation="sibling", first_name="Else", last_name="Mustermann", confidence="high", default_selected=True),
            ],
        )

        # Nutzer wählt explizit das Überschreiben von birth_date (Index 0) und alle 5 Verwandten, ohne Notiz-Quellen
        res = apply_research_proposal(
            tree,
            p.id,
            proposal,
            selected_fields=[0],
            selected_events=[],
            selected_relatives=[0, 1, 2, 3, 4],
            append_sources_to_notes=False,
        )
        self.assertEqual(p.birth_date, "01.01.1900")
        self.assertEqual(p.notes, "")
        self.assertEqual(res["sources_recorded"], 0)
        self.assertEqual(len(res["added_relatives"]), 5)

        parent_names = {x.given_names for x in tree.parents(p.id)}
        self.assertEqual(parent_names, {"Hans", "Greta"})
        # Geschlechter wurden für Vater/Mutter automatisch gesetzt
        parents_by_name = {x.given_names: x for x in tree.parents(p.id)}
        self.assertEqual(parents_by_name["Hans"].gender, "m")
        self.assertEqual(parents_by_name["Greta"].gender, "f")

        self.assertEqual({x.given_names for x in tree.spouses(p.id)}, {"Clara"})
        self.assertEqual({x.given_names for x in tree.children(p.id)}, {"Paul"})
        parent_fam = tree.parent_families(p.id)[0]
        self.assertIn("Else", {tree.persons[cid].given_names for cid in parent_fam.child_ids})


class TestArchiveSearchUrls(unittest.TestCase):
    def test_build_archive_search_urls_contains_all_archives_and_encodes_umlauts(self):
        person = Person(
            given_names="Jürgen",
            birth_name="Schäfer",
            surname="Schäfer",
            birth_date="14.07.1895",
            birth_place="München",
        )
        links = build_archive_search_urls(person)
        ids = [item["id"] for item in links]
        self.assertEqual(
            ids,
            ["familysearch", "compgen", "matricula", "archion", "findagrave", "wikipedia"],
        )

        by_id = {item["id"]: item for item in links}
        # FamilySearch mit Name, Ort und Jahresbereich (1893..1897)
        self.assertIn("q.givenName=J%C3%BCrgen", by_id["familysearch"]["url"])
        self.assertIn("q.surname=Sch%C3%A4fer", by_id["familysearch"]["url"])
        self.assertIn("q.birthLikePlace=M%C3%BCnchen", by_id["familysearch"]["url"])
        self.assertIn("q.birthLikeDate.from=1893", by_id["familysearch"]["url"])
        self.assertIn("q.birthLikeDate.to=1897", by_id["familysearch"]["url"])

        # CompGen / GEDBAS
        self.assertIn("lastname=Sch%C3%A4fer", by_id["compgen"]["url"])
        self.assertIn("firstname=J%C3%BCrgen", by_id["compgen"]["url"])
        self.assertIn("placename=M%C3%BCnchen", by_id["compgen"]["url"])

        # Matricula & Archion nutzen Ort
        self.assertIn("M%C3%BCnchen", by_id["matricula"]["url"])
        self.assertIn("M%C3%BCnchen", by_id["archion"]["url"])

        # Find a Grave mit Geburtsjahr
        self.assertIn("birthyear=1895", by_id["findagrave"]["url"])

        # Wikipedia DE
        self.assertIn("de.wikipedia.org", by_id["wikipedia"]["url"])
        self.assertIn("Sch%C3%A4fer", by_id["wikipedia"]["url"])


if __name__ == "__main__":
    unittest.main()
