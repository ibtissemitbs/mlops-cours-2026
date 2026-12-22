"""Dernière mesure par machine et précision du comparateur métier."""

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluation_maintenance.evaluate import validate_result
from evaluation_maintenance.fixture import create_database
from maintenance_analytics import query_data


class LatestMeasurements(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = create_database(Path(directory.name) / "fixture.sqlite3")
        environment = patch.dict(os.environ, {"MAINTENANCE_DB_PATH": str(database)})
        environment.start()
        self.addCleanup(environment.stop)

    def test_latest_states_exclude_historical_states(self):
        rows = query_data("SELECT machine_id, state FROM latest_readings ORDER BY machine_id")[
            "rows"
        ]
        self.assertEqual(
            rows,
            [
                {"machine_id": "M001", "state": "running"},
                {"machine_id": "M002", "state": "failed"},
                {"machine_id": "M003", "state": "maintenance"},
            ],
        )

    def test_latest_failed_machine_excludes_machine_now_in_maintenance(self):
        rows = query_data("SELECT machine_id FROM latest_readings WHERE state='failed'")["rows"]
        self.assertEqual(rows, [{"machine_id": "M002"}])

    def test_running_count_is_not_filtered_by_age_or_score(self):
        rows = query_data("SELECT COUNT(*) AS n FROM latest_readings WHERE state='running'")["rows"]
        self.assertEqual(rows, [{"n": 1}])

    def test_latest_prediction_remains_missing(self):
        rows = query_data("SELECT probability FROM latest_readings WHERE machine_id='M002'")["rows"]
        self.assertEqual(rows, [{"probability": None}])

    def test_latest_view_cannot_be_impersonated_to_read_internal_tables(self):
        with self.assertRaises(sqlite3.DatabaseError):
            query_data(
                "WITH latest_readings AS (SELECT * FROM main.measurements) "
                "SELECT * FROM latest_readings"
            )

    def test_optional_timestamp_does_not_hide_an_incorrect_state(self):
        case = {
            "modes": ["analytics"],
            "expected_rows": [["failed"]],
            "optional_timestamp_columns": ["last_measured_at"],
        }
        examples = [
            ({"state": "failed", "last_measured_at": "2026-01-15T10:10:00+00:00"}, True),
            ({"state": "running", "last_measured_at": "2026-01-15T10:10:00+00:00"}, False),
            ({"state": "failed", "last_measured_at": "n'importe quoi"}, False),
            ({"state": "failed", "unexpected_score": 0.9}, False),
        ]
        for row, expected in examples:
            with self.subTest(row=row):
                response = {
                    "mode": "analytics",
                    "answer": "état enregistré",
                    "evidence": {"rows": [row], "truncated": False},
                }
                self.assertEqual(validate_result(case, response)[0], expected)
