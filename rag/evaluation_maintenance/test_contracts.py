"""Restrictions SQLite et réponses de la route ; aucun appel au modèle."""

import hashlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
        with patch("analytics_assistant.create_plan", return_value=plan):
            result = ask_maintenance(Question(question="Couple moyen de M001 ?"))
        self.assertEqual(result["evidence"]["rows"], [{"couple": 50.0}])
        self.assertIn("50", result["answer"])

    def test_route_reports_missing_information(self):
        plan = AnalysisPlan(
            kind="query",
            sql="SELECT MAX(process_k) AS temperature FROM readings WHERE machine_id='M777'",
        )
        with patch("analytics_assistant.create_plan", return_value=plan):
            result = ask_maintenance(Question(question="Température maximale de M777 ?"))
        self.assertIn("non disponible", result["answer"])

    def test_fixture_creation_refuses_to_overwrite(self):
        with self.assertRaises(FileExistsError):
            create_database(self.path)


if __name__ == "__main__":
    unittest.main()
