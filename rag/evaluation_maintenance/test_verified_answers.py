"""Questions reformulées et propositions de modèle délibérément inexactes."""

import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from analytics_assistant import _cached_plan
from evaluation_maintenance.fixture import create_database
from maintenance_assistant import Question, ask_maintenance


class Verification(unittest.TestCase):
    def setUp(self):
        base = self.enterContext(tempfile.TemporaryDirectory())
        self.db = create_database(Path(base) / "test.db")
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "MAINTENANCE_DB_PATH": str(self.db),
                    "ROTORWATCH_MODE": "hybrid",
                },
            )
        )
        self.http = self.enterContext(
            patch("analytics_assistant.urlopen", side_effect=AssertionError)
        )
        _cached_plan.cache_clear()
        self.addCleanup(_cached_plan.cache_clear)

    def ask(self, question):
        return ask_maintenance(Question(question=question, selected_machine="M003"))

    def model(self, **payload):
        self.http.side_effect = None
        self.http.return_value = io.BytesIO(
            json.dumps({"message": {"content": json.dumps(payload)}}).encode()
        )

    def same(self, expected, paraphrases):
        for q in paraphrases:
            with self.subTest(question=q):
                result = self.ask(q)
                self.assertEqual([list(r.values()) for r in result["evidence"]["rows"]], expected)
                self.assertNotIn("incident", result["answer"].lower())

    def test_ranking(self):
        self.same(
            [["M002", 2]],
            [
                "Qui détient le record de pannes ?",
                "Quel équipement subit le plus de défaillances ?",
                "MACHINE A PLUS DES PANNES ?",
                "Quelle machine est tombée le plus souvent en panne ?",
                "Quelle machine a le plus grand nombre de pannes ?",
            ],
        )

    def test_latest(self):
        self.same(
            [[1]],
            [
                "Nb de machines actuellement HS ?",
                "Combien de machines sont en panne ?",
                "Nombre de machines hors service au dernier relevé",
            ],
        )
        self.same([["M002"]], ["Qui est hors service ?", "Quelles machines sont en panne ?"])

    def test_past(self):
        self.same(
            [[2]],
            [
                "Sur combien d'équipements a-t-on constaté des pannes ?",
                "Combien de machines ont été touchées par une panne ?",
                "Combien de machines sont déjà tombées en panne ?",
            ],
        )
        self.same(
            [["M002"], ["M003"]],
            [
                "Quelles machines ont subi une panne ?",
                "Cite les machines concernées par une panne sur la session",
            ],
        )

    def test_negative(self):
        self.same(
            [[1]],
            [
                "Combien de machines n'ont jamais eu de panne ?",
                "Combien de machines sans panne sur la session ?",
            ],
        )
        self.same([["M001"]], ["Quelles machines n'ont connu aucune panne ?"])

    def test_totals(self):
        self.same(
            [[3]],
            [
                "Combien y a-t-il eu de pannes sur cette simulation ?",
                "Nombre total de pannes pendant la session",
                "Combien de pannes avec récidives ?",
            ],
        )

    def test_means(self):
        self.same(
            [[65]],
            [
                "Quelle est la moyenne du couple de M2 ?",
                "En moyenne, quel couple développe la machine 2 ?",
                "Couple moyen de m-002",
            ],
        )
        self.same(
            [["M002", 65]],
            [
                "Qui a le record de couple moyen ?",
                "La plus forte moyenne de couple revient à quelle machine ?",
            ],
        )

    def test_unknown_limit(self):
        result = self.ask("Nombre de mesures hors de la plage normale selon mon filtre")
        self.assertEqual(result["mode"], "clarification")
        self.assertNotIn("evidence", result)
        self.http.assert_not_called()

    def test_absence_never_interpreted_as_zero(self):
        for question in ("Combien de pannes pour M999 ?", "Qui est en panne le 21/07/2024 ?"):
            self.assertIn("indisponible", self.ask(question)["answer"])

    def test_ranking_changes_with_data(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("UPDATE events SET machine_id='M003' WHERE event_id=2")
            conn.commit()
        self.same([["M003", 2]], ["Qui détient le record de pannes ?"])

    def test_future(self):
        self.assertTrue(self.ask("Quelle machine va lâcher en premier ?")["blocked"])

    def test_median_without_model(self):
        for q in (
            "Quelle est l’usure médiane de M003 ?",
            "USURE MEDIANE DE M3",
            "Médiane de l'usure de l'outil de m-003 le 15/01/2026",
            "Usure médiane de cette machine",
            "M3 usure mediane",
        ):
            with self.subTest(question=q):
                result = self.ask(q)
                self.assertEqual(result["engine"], "local")
                self.assertIn("(min) : 60 (3 mesures)", result["answer"])
                self.assertEqual(result["evidence"]["rows"], [{"wear_min": 60, "effectif": 3}])
        self.http.assert_not_called()

    def test_even_median_missing_score(self):
        result = self.ask("Score médian de M2")
        self.assertEqual([r["probability"] for r in result["evidence"]["rows"]], [0.15, 0.2])
        self.assertIn("0,175 ", result["answer"])
        self.http.assert_not_called()

    def test_median_field_and_scope(self):
        for q, expected in (
            ("Couple médian de M1", "(Nm) : 50"),
            ("Vitesse médiane de M2", "(tr/min) : 1390"),
            ("Température médiane de l'air de M2", "(K) : 300"),
            ("Température médiane du processus de M1", "(K) : 310"),
            ("Usure médiane du parc", "(min) : 105"),
            ("Usure médiane de M3 le 16/01/2026", "Aucune donnée"),
            ("Usure médiane de M999", "Aucune donnée"),
        ):
            with self.subTest(question=q):
                self.assertIn(expected, self.ask(q)["answer"])
        for q in (
            "Temperature mediane de M1",
            "Usure médiane de M1 et M2",
            "Usure médiane de M3 hors maintenance",
        ):
            self.assertEqual(self.ask(q)["mode"], "clarification")
        self.http.assert_not_called()

    def test_median_long_run(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.executemany(
                "INSERT INTO measurements SELECT ?, run_id, machine_id, measured_at, scenario, "
                "simulated_state, ? FROM measurements WHERE measurement_id='M003-0'",
                [(f"extra-{i}", json.dumps({"Tool wear [min]": i})) for i in range(401)],
            )
            db.commit()
        result = self.ask("Usure médiane de M003")
        self.assertIn("(min) : 198,5 (404 mesures)", result["answer"])
        self.assertFalse(result["evidence"]["truncated"])
        self.http.assert_not_called()

    def test_conditional_median(self):
        self.model(action="median", field="wear_min", group="none")
        result = self.ask("Usure médiane de M3 si la vitesse dépasse 1580")
        self.assertIn("(min) : 55 (2 mesures)", result["answer"])
        self.http.assert_called_once()

    def test_disallowed_sql(self):
        self.model(action="median", field="wear_min", group="none", sql="SELECT 42")
        result = self.ask("Usure médiane de M3 si la vitesse dépasse 1580")
        self.assertNotIn("evidence", result)
        self.assertNotIn("42", result["answer"])

    def test_wrong_metric(self):
        self.model(action="median", field="torque_nm", group="none")
        result = self.ask("Usure médiane de M3 si la vitesse dépasse 1580")
        self.assertEqual(result["mode"], "clarification")
        self.assertNotIn("evidence", result)

    def test_lost_group(self):
        self.model(action="median", field="rpm", group="none")
        self.assertEqual(self.ask("Vitesse médiane par type")["mode"], "clarification")

    def test_wrong_operation(self):
        self.model(action="mean", field="wear_min", group="none")
        self.assertEqual(
            self.ask("Usure médiane de M3 si la vitesse dépasse 1580")["mode"], "clarification"
        )

    def test_conditional_mean(self):
        self.model(action="mean", field="torque_nm", group="none")
        self.same([[45]], ["Couple moyen de M1 si la vitesse dépasse 1480"])
        sent = json.loads(self.http.call_args.args[0].data)
        self.assertEqual(sent["options"]["temperature"], 0)
        self.assertEqual(sent["options"]["seed"], 42)
        self.assertNotIn("sql", sent["format"]["properties"])

    def test_medians(self):
        self.model(action="median", field="rpm", group="type")
        answer = self.ask("Vitesse médiane par type")["answer"]
        for n in ("1490", "1390", "1590"):
            self.assertIn(n, answer)

    def test_absent_source(self):
        self.model(action="knowledge", field="none", group="none")
        store = Mock()
        store.similarity_search.return_value = [
            SimpleNamespace(
                page_content="La puissance de réglage est de 777 watts.",
                metadata={"source": "maintenance/knowledge/platform.md"},
            )
        ]
        with patch.dict(sys.modules, {"business_rag": SimpleNamespace(get_store=lambda: store)}):
            answer = self.ask("Comment déterminer la puissance de réglage ?")
        self.assertNotIn("777", answer["answer"])
        self.assertNotIn("sources", answer)

    def test_unknown_filter(self):
        self.model(action="mean", field="torque_nm", group="none")
        self.assertEqual(
            self.ask("Couple moyen de M1 sauf le premier cycle")["mode"], "clarification"
        )
