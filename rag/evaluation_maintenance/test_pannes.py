"""Régressions du classement des pannes de RotorWatch."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from analytics_assistant import display_field
from evaluation_maintenance.fixture import create_database
from maintenance_assistant import Question, ask_maintenance


class FailureRanking(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.db = create_database(Path(folder) / "machines.sqlite3")
        self.enterContext(
            patch.dict(
                os.environ, {"MAINTENANCE_DB_PATH": str(self.db), "ROTORWATCH_MODE": "hybrid"}
            )
        )
        self.enterContext(patch("analytics_assistant.create_plan", side_effect=AssertionError))

    def ask(self, question):
        return ask_maintenance(Question(question=question, selected_machine="M001"))

    def test_spelling_and_recurrence(self):
        before = self.db.read_bytes()
        for question in (
            "machine a plus des pannes ?",
            "QUELLE MACHINE A EU LE PLUS DE PANNES ?",
            "La machine qui tombe le plus souvent en panne",
            "Quelle machine a le plus de défaillances ?",
            "Qui est tombé en panne le plus souvent ?",
            "Machine avec le plus grand nombre de pannes",
        ):
            with self.subTest(question=question):
                result = self.ask(question)
                self.assertEqual(result["evidence"]["rows"], [{"machine_id": "M002", "pannes": 2}])
                self.assertIn("2 pannes", result["answer"])
                self.assertNotIn("incident", result["answer"].lower())
        self.assertEqual(self.db.read_bytes(), before)

    def test_all_tied_in_utc_day(self):
        result = self.ask("Quelle machine a le plus de pannes le 15/01/2026 ?")
        self.assertEqual([x["machine_id"] for x in result["evidence"]["rows"]], ["M002", "M003"])
        self.assertIn("à égalité", result["answer"])
        self.assertIn("1 panne chacune", result["answer"])

    def test_empty_day(self):
        self.assertIn(
            "Aucune machine mesurée", self.ask("Machine a plus des pannes le 16/01/2026")["answer"]
        )

    def test_other_events_excluded(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute(
                "UPDATE events SET event_type='simulated_maintenance' WHERE run_id='evaluation'"
            )
            db.commit()
        self.assertIn("Aucune panne simulée", self.ask("machine a plus des pannes ?")["answer"])

    def test_complete_list(self):
        result = self.ask("Nombre de pannes par machine")
        self.assertEqual([x["pannes"] for x in result["evidence"]["rows"]], [2, 1, 0])

    def test_french_labels(self):
        self.assertIn("Machines distinctes", display_field("unique_machines", 4))
        self.assertIn("Événements", display_field("total_incidents", 2))
