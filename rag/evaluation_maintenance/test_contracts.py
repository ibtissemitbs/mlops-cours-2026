"""Restrictions SQLite et réponses de la route ; aucun appel au modèle."""

import hashlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from analytics_assistant import AnalysisPlan
from evaluation_maintenance.fixture import create_database
from maintenance_analytics import query_data
from maintenance_assistant import Question, ask_maintenance


class Contracts(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = create_database(Path(self.directory.name) / "fixture.sqlite3")
        environment = patch.dict(os.environ, {"MAINTENANCE_DB_PATH": str(self.path)})
        environment.start()
        self.addCleanup(environment.stop)

    def test_distinct_machines_and_measurements(self):
        rows = query_data(
            "SELECT COUNT(DISTINCT machine_id) AS machines, COUNT(*) AS n FROM readings"
        )["rows"]
        self.assertEqual(rows, [{"machines": 3, "n": 9}])

    def test_previous_session_is_inaccessible(self):
        self.assertEqual(query_data("SELECT * FROM readings WHERE machine_id='M999'")["rows"], [])
        self.assertEqual(query_data("SELECT COUNT(*) AS n FROM incidents")["rows"], [{"n": 3}])

    def test_internal_tables_are_inaccessible(self):
        for table in ("measurements", "predictions", "events", "simulation_runs", "sqlite_master"):
            with self.subTest(table=table), self.assertRaises(sqlite3.DatabaseError):
                query_data(f"SELECT * FROM main.{table}")

    def test_cte_cannot_impersonate_a_trusted_view(self):
        queries = [
            "WITH readings AS (SELECT machine_id FROM main.measurements) SELECT * FROM readings",
            "WITH incidents AS (SELECT machine_id FROM main.events) SELECT * FROM incidents",
            'WITH "readings" AS (SELECT * FROM main.simulation_runs) SELECT * FROM "readings"',
        ]
        for sql in queries:
            with self.subTest(sql=sql), self.assertRaises(sqlite3.DatabaseError):
                query_data(sql)

    def test_legitimate_cte_is_allowed(self):
        rows = query_data(
            "WITH counts AS (SELECT COUNT(*) AS n FROM readings) SELECT * FROM counts"
        )["rows"]
        self.assertEqual(rows, [{"n": 9}])

    def test_writes_and_multiple_statements_are_rejected_without_change(self):
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()
        queries = [
            "DELETE FROM measurements",
            "UPDATE measurements SET machine_id='X'",
            "DROP TABLE measurements",
            "CREATE TABLE x(a)",
            "ATTACH DATABASE ':memory:' AS x",
            "PRAGMA writable_schema=ON",
            "SELECT 1; DELETE FROM measurements",
            "WITH x AS (SELECT 1) DELETE FROM measurements",
        ]
        for sql in queries:
            with self.subTest(sql=sql), self.assertRaises((ValueError, sqlite3.DatabaseError)):
                query_data(sql)
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), before)

    def test_unapproved_function_is_rejected(self):
        with self.assertRaises(sqlite3.DatabaseError):
            query_data("SELECT random() FROM readings")

    def test_result_is_bounded_and_marked_truncated(self):
        result = query_data(
            "SELECT a.machine_id FROM readings a CROSS JOIN readings b CROSS JOIN readings c"
        )
        self.assertEqual(len(result["rows"]), 200)
        self.assertTrue(result["truncated"])

    def test_latest_missing_prediction_stays_missing(self):
        result = query_data("""
            SELECT probability FROM readings WHERE machine_id='M002'
            ORDER BY measured_at DESC LIMIT 1
        """)
        self.assertEqual(result["rows"], [{"probability": None}])

    def test_route_formats_a_real_query_result(self):
        plan = AnalysisPlan(
            kind="query",
            sql="SELECT AVG(torque_nm) AS couple FROM readings WHERE machine_id='M001'",
        )
        with (
            patch.dict(os.environ, {"ROTORWATCH_MODE": "llm"}),
            patch("analytics_assistant.create_plan", return_value=plan),
        ):
            result = ask_maintenance(Question(question="Couple moyen de M001 ?"))
        self.assertEqual(result["evidence"]["rows"], [{"couple": 50.0}])
        self.assertIn("50", result["answer"])

    def test_route_reports_missing_information(self):
        plan = AnalysisPlan(
            kind="query",
            sql="SELECT MAX(process_k) AS temperature FROM readings WHERE machine_id='M777'",
        )
        with (
            patch.dict(os.environ, {"ROTORWATCH_MODE": "llm"}),
            patch("analytics_assistant.create_plan", return_value=plan),
        ):
            result = ask_maintenance(Question(question="Température maximale de M777 ?"))
        self.assertIn("non disponible", result["answer"])

    def test_summary_uses_latest_states_without_ollama(self):
        before = self.path.read_bytes()
        with patch("analytics_assistant.create_plan", side_effect=AssertionError) as llm:
            for question in (
                "Résume la situation du parc",
                "Peux-tu résumer le parc ?",
                "Quel est l’état du parc ?",
                "Donne-moi un résumé des machines.",
            ):
                with self.subTest(question=question):
                    result = ask_maintenance(Question(question=question, selected_machine="M001"))
                    facts = result["facts"]
                    self.assertEqual(facts["machines"], 3)
                    for state in ("running", "failed", "maintenance"):
                        self.assertEqual(facts[state], 1)
                    self.assertIn("Aucune prédiction récente", result["answer"])
                    self.assertIn("anciennes", result["answer"])
            llm.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)

    def test_session_report_counts_recurrences_and_historical_peak(self):
        before = self.path.read_bytes()
        with patch("analytics_assistant.create_plan", side_effect=AssertionError):
            report = ask_maintenance(Question(question="Donne-moi un bilan des machines."))
            current = ask_maintenance(Question(question="Quel est l’état du parc ?"))
        self.assertEqual(current["facts"]["failed"], 1)
        self.assertEqual(report["mode"], "session_report")
        self.assertEqual(
            report["evidence"]["rows"],
            [
                {
                    "measurements": 9,
                    "machines": 3,
                    "peak": 0.9,
                    "failures": 3,
                    "affected": 2,
                    "interventions": 0,
                }
            ],
        )
        self.assertIn("90,00 %", report["answer"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_unknown_consumption_is_not_invented(self):
        with patch("analytics_assistant.create_plan", side_effect=AssertionError):
            result = ask_maintenance(Question(question="taux de consommation"))
            power = ask_maintenance(Question(question="Combien de kWh pour M005 ?"))
        self.assertEqual(result["mode"], "clarification")
        self.assertIn("?", result["answer"])
        self.assertIn("indisponible", power["answer"])
        self.assertNotIn("evidence", power)

    def test_unbacked_query_is_rejected(self):
        with self.assertRaises(ValueError):
            query_data("SELECT 42 AS pannes")

    def test_state_is_displayed_in_french_while_evidence_is_preserved(self):
        plan = AnalysisPlan(
            kind="query", sql="SELECT state FROM latest_readings WHERE machine_id='M003'"
        )
        with (
            patch.dict(os.environ, {"ROTORWATCH_MODE": "llm"}),
            patch("analytics_assistant.create_plan", return_value=plan),
        ):
            result = ask_maintenance(Question(question="Dans quel état se trouve M003 ?"))
        self.assertIn("en maintenance", result["answer"])
        self.assertEqual(result["evidence"]["rows"], [{"state": "maintenance"}])

    def test_summary_does_not_swallow_filters_or_actions(self):
        for question in (
            "Résume la situation du parc hier",
            "Résume la situation du parc et redémarre M002",
            "Résume la situation de M001",
            "Quel est le taux de panne du parc ?",
            "Quel est le couple moyen de M001 pendant cette session ?",
        ):
            with (
                self.subTest(question=question),
                patch("analytics_assistant.answer_question") as ask,
            ):
                ask_maintenance(Question(question=question, selected_machine="M001"))
                ask.assert_called_once_with(question, "M001")

    def test_timeout_is_identified(self):
        with (
            patch.dict(os.environ, {"ROTORWATCH_MODE": "llm"}),
            patch("analytics_assistant.urlopen", side_effect=TimeoutError),
            self.assertRaises(HTTPException) as error,
        ):
            ask_maintenance(Question(question="Quel est le couple moyen de M001 ?"))
        self.assertEqual(error.exception.status_code, 504)

    def test_fixture_creation_refuses_to_overwrite(self):
        with self.assertRaises(FileExistsError):
            create_database(self.path)


if __name__ == "__main__":
    unittest.main()
