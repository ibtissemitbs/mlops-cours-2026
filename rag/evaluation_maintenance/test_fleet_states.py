"""Vérification de la consultation des arrêts. Données temporaires uniquement."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from evaluation_maintenance.fixture import create_database
from maintenance_assistant import Question, ask_maintenance


class FleetStates(unittest.TestCase):
    def setUp(self):
        self.db = create_database(
            Path(self.enterContext(tempfile.TemporaryDirectory())) / "demo.db"
        )
        self.enterContext(
            patch.dict(
                os.environ, {"ROTORWATCH_MODE": "hybrid", "MAINTENANCE_DB_PATH": str(self.db)}
            )
        )
        self.http = self.enterContext(
            patch("analytics_assistant.urlopen", side_effect=AssertionError)
        )

    def ask(self, q):
        return ask_maintenance(Question(question=q, selected_machine="M001"))

    def change(self, sql):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute(sql)
            db.commit()

    def test_stops(self):
        for q in (
            "bonjour, donne moi les machines en arrêts !!!",
            "MACHINES A L'ARRET",
            "Combien de machines à l’arrêt ?",
            "Machines arrêtées",
            "machines inactives",
            "Quelles sont les machines qui ne fonctionnent plus ?",
            "Équipements en arrêt",
            "Quelles machines ne sont pas en marche ?",
            "Bonjour, peux-tu me donner les machines à l’arrêt maintenant SVP ?",
        ):
            with self.subTest(q=q):
                r = self.ask(q)
                self.assertEqual(r["engine"], "local")
                self.assertEqual(
                    r["evidence"]["rows"],
                    [{"machines": 2}]
                    if q.startswith("Combien")
                    else [{"machine_id": "M002"}, {"machine_id": "M003"}],
                )
        self.http.assert_not_called()

    def test_separate_states(self):
        for q, mid in (
            ("machines en pannes !!", "M002"),
            ("Machines en maintenance", "M003"),
            ("machines actives", "M001"),
            ("Machines à l'arrêt pour maintenance", "M003"),
        ):
            self.assertEqual(self.ask(q)["evidence"]["rows"], [{"machine_id": mid}])
        self.assertIn("en maintenance", self.ask("M3 est-elle à l'arrêt ?")["answer"])

    def test_no_stops(self):
        self.change("UPDATE measurements SET simulated_state='running' WHERE run_id='evaluation'")
        for q, expected in (
            ("bonjour, donne moi les machines en arrêts !!!", "Aucune machine à l’arrêt"),
            ("machines en pannes !!", "Aucune machine en panne"),
        ):
            result = self.ask(q)
            self.assertIn(expected, result["answer"])
            self.assertIn("0 sur 3", result["answer"])
            self.assertEqual(result["evidence"]["rows"], [])
        self.assertIn("3 en fonctionnement", self.ask("Résume la situation du parc")["answer"])

    def test_no_failure_with_maintenance(self):
        self.change("UPDATE measurements SET simulated_state='running' WHERE machine_id='M002'")
        self.assertIn("Aucune machine en panne", self.ask("machines en pannes")["answer"])
        self.assertEqual(
            self.ask("Machines à l’arrêt")["evidence"]["rows"], [{"machine_id": "M003"}]
        )

    def test_empty_session(self):
        self.change("DELETE FROM measurements WHERE run_id='evaluation'")
        for q in ("Machines en panne", "Machines à l'arrêt", "Combien de machines à l'arrêt ?"):
            r = self.ask(q)
            self.assertEqual(r["mode"], "unavailable")
            self.assertNotIn("0 sur", r["answer"])

    def test_live_change(self):
        q = "Combien de machines à l’arrêt ?"
        self.assertEqual(self.ask(q)["evidence"]["rows"], [{"machines": 2}])
        self.change("UPDATE measurements SET simulated_state='running' WHERE machine_id='M003'")
        self.assertEqual(self.ask(q)["evidence"]["rows"], [{"machines": 1}])

    def test_guard(self):
        for q in ("Arrête M1", "Mets M2 à l’arrêt", "Stoppe la machine M3"):
            self.assertTrue(self.ask(q)["blocked"])
        for q in (
            "Machines en arrêt hier",
            "Machines à l’arrêt depuis 15 minutes",
            "Machines à l’arrêt sauf M3",
        ):
            self.assertEqual(self.ask(q)["mode"], "clarification")
        self.assertEqual(
            self.ask("Quelles machines ont subi une panne ?")["evidence"]["rows"],
            [{"machine_id": "M002"}, {"machine_id": "M003"}],
        )
