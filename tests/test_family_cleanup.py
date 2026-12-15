"""Unit-Tests für Erkennung, Bereinigung und Löschung leerer/partnerloser Partnerschaften."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stammbaum.analysis import check_plausibility
from stammbaum.model import Family, FamilyTree, Person, is_empty_family


class FamilyCleanupTests(unittest.TestCase):
    def _build_mixed_tree(self) -> tuple[FamilyTree, dict[str, str]]:
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Anna", surname="Muster", gender="f", birth_date="1970"))
        p2 = tree.add_person(Person(given_names="Bernd", surname="Muster", gender="m", birth_date="1968"))
        c1 = tree.add_person(Person(given_names="Clara", surname="Muster", gender="f", birth_date="1995"))
        solo = tree.add_person(Person(given_names="Dieter", surname="Solo", gender="m", birth_date="1975"))
        solo_child = tree.add_person(Person(given_names="Emil", surname="Solo", gender="m", birth_date="2002"))
        orphan_child = tree.add_person(Person(given_names="Frieda", surname="Waise", gender="f", birth_date="2005"))

        # 1. Gültiges Paar ohne Kinder -> darf NICHT als leer gelten
        f_couple_no_kids = tree.link_partners(p1.id, p2.id, relation_type="married")

        # 2. Gültige Alleinerziehenden-Familie (1 Partner + Kind) -> darf NICHT als leer gelten
        f_single_parent = tree.add_family(Family(partner_ids=[solo.id], child_ids=[solo_child.id]))

        # 3. Komplett leere Partnerschaft (0 Partner, 0 Kinder)
        f_empty = tree.add_family(Family(partner_ids=[], child_ids=[]))

        # 4. Verwaiste Partnerschaft mit nicht existierenden IDs
        f_dangling = tree.add_family(Family(partner_ids=["ghost_1", "ghost_2"], child_ids=["ghost_c"]))

        # 5. Einzelpartner ohne zweiten Partner und ohne Kinder
        f_single_empty = tree.add_family(Family(partner_ids=[c1.id], child_ids=[]))

        # 6. Partnerlose Familie MIT Kind (Kinder dürfen bei Standard-Cleanup nicht verloren gehen)
        f_partnerless_kids = tree.add_family(Family(partner_ids=[], child_ids=[orphan_child.id]))

        ids = {
            "p1": p1.id,
            "p2": p2.id,
            "c1": c1.id,
            "solo": solo.id,
            "solo_child": solo_child.id,
            "orphan_child": orphan_child.id,
            "f_couple_no_kids": f_couple_no_kids.id,
            "f_single_parent": f_single_parent.id,
            "f_empty": f_empty.id,
            "f_dangling": f_dangling.id,
            "f_single_empty": f_single_empty.id,
            "f_partnerless_kids": f_partnerless_kids.id,
        }
        return tree, ids

    def test_is_empty_family_and_find_helpers(self):
        tree, ids = self._build_mixed_tree()

        # Modul-Funktion ohne persons
        self.assertTrue(is_empty_family(Family(partner_ids=[], child_ids=[])))
        self.assertTrue(is_empty_family(Family(partner_ids=["a"], child_ids=[])))
        self.assertFalse(is_empty_family(Family(partner_ids=["a", "b"], child_ids=[])))
        self.assertFalse(is_empty_family(Family(partner_ids=["a"], child_ids=["c"])))
        self.assertFalse(is_empty_family(Family(partner_ids=[], child_ids=["c"]), include_childless_only=True))
        self.assertTrue(is_empty_family(Family(partner_ids=[], child_ids=["c"]), include_childless_only=False))

        # Methoden auf FamilyTree (berücksichtigen nur existierende Personen)
        self.assertFalse(tree.is_empty_family(tree.families[ids["f_couple_no_kids"]]))
        self.assertFalse(tree.is_empty_family(tree.families[ids["f_single_parent"]]))
        self.assertTrue(tree.is_empty_family(tree.families[ids["f_empty"]]))
        self.assertTrue(tree.is_empty_family(tree.families[ids["f_dangling"]]))
        self.assertTrue(tree.is_empty_family(tree.families[ids["f_single_empty"]]))
        self.assertFalse(tree.is_empty_family(tree.families[ids["f_partnerless_kids"]], include_childless_only=True))
        self.assertTrue(tree.is_empty_family(tree.families[ids["f_partnerless_kids"]], include_childless_only=False))

        empty_safe = {f.id for f in tree.find_empty_families(include_childless_only=True)}
        self.assertEqual(empty_safe, {ids["f_empty"], ids["f_dangling"], ids["f_single_empty"]})

        empty_all = {f.id for f in tree.find_empty_families(include_childless_only=False)}
        self.assertEqual(
            empty_all,
            {ids["f_empty"], ids["f_dangling"], ids["f_single_empty"], ids["f_partnerless_kids"]},
        )

        partnerless_kids = {f.id for f in tree.find_partnerless_families_with_children()}
        self.assertEqual(partnerless_kids, {ids["f_partnerless_kids"]})

    def test_cleanup_empty_families_safe_and_full(self):
        tree, ids = self._build_mixed_tree()
        # Zusätzliche Geister-ID in gültiger Familie einfügen
        valid_fam = tree.families[ids["f_couple_no_kids"]]
        valid_fam.partner_ids.append("nonexistent_partner")
        valid_fam.child_ids.append("nonexistent_child")
        valid_fam.child_relations["nonexistent_child"] = "biological"

        removed = tree.cleanup_empty_families(include_childless_only=True)
        self.assertEqual(set(removed), {ids["f_empty"], ids["f_dangling"], ids["f_single_empty"]})
        # Gültige Familien & partnerlose Familie mit Kind bleiben erhalten
        self.assertIn(ids["f_couple_no_kids"], tree.families)
        self.assertIn(ids["f_single_parent"], tree.families)
        self.assertIn(ids["f_partnerless_kids"], tree.families)
        # Geister-IDs in verbleibender Familie wurden bereinigt
        self.assertEqual(valid_fam.partner_ids, [ids["p1"], ids["p2"]])
        self.assertEqual(valid_fam.child_ids, [])
        self.assertNotIn("nonexistent_child", valid_fam.child_relations)

        # Idempotent
        self.assertEqual(tree.cleanup_empty_families(include_childless_only=True), [])

        # Mit include_childless_only=False wird auch partnerlose Familie mit Kind entfernt,
        # die Person (Kind) selbst bleibt jedoch im Stammbaum!
        removed_all = tree.cleanup_empty_families(include_childless_only=False)
        self.assertEqual(removed_all, [ids["f_partnerless_kids"]])
        self.assertIn(ids["orphan_child"], tree.persons)

    def test_remove_family_keeps_persons(self):
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Max", surname="Klein"))
        p2 = tree.add_person(Person(given_names="Mia", surname="Klein"))
        fam = tree.link_partners(p1.id, p2.id)

        self.assertTrue(tree.remove_family(fam.id))
        self.assertFalse(tree.remove_family(fam.id))
        self.assertNotIn(fam.id, tree.families)
        self.assertIn(p1.id, tree.persons)
        self.assertIn(p2.id, tree.persons)

        # Alias delete_family funktioniert identisch
        fam2 = tree.add_family(Family())
        self.assertTrue(tree.delete_family(fam2.id))
        self.assertNotIn(fam2.id, tree.families)

    def test_delete_person_does_not_leave_orphan_single_partner_family(self):
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Lukas", surname="Berg"))
        p2, fam = tree.add_partner(p1.id, Person(given_names="Laura", surname="Berg"))
        self.assertIn(fam.id, tree.families)

        # Partner ohne Kinder löschen -> Partnerschaft darf nicht als 1-Partner-Leiche bleiben
        tree.delete_person(p2.id)
        self.assertNotIn(fam.id, tree.families)
        self.assertEqual(tree.partner_families(p1.id), [])

        # Paar MIT Kind: einen Partner löschen -> Familie bleibt für Alleinerziehende + Kind
        p3, fam2 = tree.add_partner(p1.id, Person(given_names="Lisa", surname="Berg"))
        child, _ = tree.add_child(p1.id, Person(given_names="Leo", surname="Berg"), fam_id=fam2.id)
        tree.remove_person(p3.id)
        self.assertIn(fam2.id, tree.families)
        self.assertEqual(fam2.partner_ids, [p1.id])
        self.assertEqual(fam2.child_ids, [child.id])

        # Nun das einzige Kind löschen -> 1-Partner-Familie ohne Kinder wird automatisch bereinigt
        tree.delete_person(child.id)
        self.assertNotIn(fam2.id, tree.families)

    def test_unlink_child_removes_empty_single_parent_family_but_keeps_couple(self):
        tree = FamilyTree()
        p1 = tree.add_person(Person(given_names="Sven", surname="Nord"))
        child, fam_single = tree.add_child(p1.id, Person(given_names="Nora", surname="Nord"))
        assert fam_single is not None
        self.assertIn(fam_single.id, tree.families)

        # Einziges Kind einer Alleinerziehenden-Familie lösen -> Familie wird mit entfernt
        tree.unlink_child(fam_single.id, child.id)
        self.assertNotIn(fam_single.id, tree.families)

        # Bei einem Paar (2 Partner) bleibt die Partnerschaft nach unlink_child bestehen
        p2 = tree.add_person(Person(given_names="Tanja", surname="Nord"))
        fam_couple = tree.link_partners(p1.id, p2.id)
        tree.link_existing_child(fam_couple.id, child.id)
        tree.unlink_child(fam_couple.id, child.id)
        self.assertIn(fam_couple.id, tree.families)
        self.assertEqual(fam_couple.child_ids, [])

    def test_family_display_label(self):
        tree, ids = self._build_mixed_tree()
        self.assertIn("Anna Muster", tree.family_display_label(tree.families[ids["f_couple_no_kids"]]))
        self.assertIn("Bernd Muster", tree.family_display_label(tree.families[ids["f_couple_no_kids"]]))
        self.assertIn("Alleinerziehend", tree.family_display_label(tree.families[ids["f_single_parent"]]))
        self.assertIn("Ohne zweiten Partner", tree.family_display_label(tree.families[ids["f_single_empty"]]))
        self.assertIn("Ohne Partner", tree.family_display_label(tree.families[ids["f_partnerless_kids"]]))
        self.assertIn("Leere Partnerschaft", tree.family_display_label(tree.families[ids["f_empty"]]))

    def test_plausibility_reports_empty_and_partnerless_families(self):
        tree, ids = self._build_mixed_tree()
        issues = check_plausibility(tree, reference_year=2026)

        by_fam = {i["family_id"]: i for i in issues if "family_id" in i}
        self.assertIn(ids["f_empty"], by_fam)
        self.assertEqual(by_fam[ids["f_empty"]]["severity"], "warning")
        self.assertIn("Leere Partnerschaft", by_fam[ids["f_empty"]]["message"])

        self.assertIn(ids["f_dangling"], by_fam)
        self.assertIn("Leere Partnerschaft", by_fam[ids["f_dangling"]]["message"])

        self.assertIn(ids["f_single_empty"], by_fam)
        self.assertIn("Unvollständige Partnerschaft", by_fam[ids["f_single_empty"]]["message"])
        self.assertEqual(by_fam[ids["f_single_empty"]]["person_ids"], [ids["c1"]])

        self.assertIn(ids["f_partnerless_kids"], by_fam)
        self.assertIn("ohne eingetragene Partner", by_fam[ids["f_partnerless_kids"]]["message"])
        self.assertEqual(by_fam[ids["f_partnerless_kids"]]["person_ids"], [ids["orphan_child"]])

        # Gültige Familien dürfen NICHT gemeldet werden
        self.assertNotIn(ids["f_couple_no_kids"], by_fam)
        self.assertNotIn(ids["f_single_parent"], by_fam)

        # Nach sicherem Cleanup verschwinden die leeren Warnungen, Kind-Familie bleibt gemeldet
        tree.cleanup_empty_families(include_childless_only=True)
        issues_after = check_plausibility(tree, reference_year=2026)
        by_fam_after = {i["family_id"]: i for i in issues_after if "family_id" in i}
        self.assertEqual(set(by_fam_after.keys()), {ids["f_partnerless_kids"]})

    def test_json_roundtrip_preserves_empty_families_for_detection_and_cleanup(self):
        tree, ids = self._build_mixed_tree()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dirty.stammbaum.json"
            tree.save(path)
            loaded = FamilyTree.load(path)
            self.assertEqual(
                {f.id for f in loaded.find_empty_families(include_childless_only=True)},
                {ids["f_empty"], ids["f_dangling"], ids["f_single_empty"]},
            )
            removed = loaded.cleanup_empty_families(include_childless_only=True)
            self.assertEqual(len(removed), 3)


if __name__ == "__main__":
    unittest.main()
