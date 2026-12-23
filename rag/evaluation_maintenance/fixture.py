"""Base jetable connue : 3 machines, 9 mesures et deux sessions isolées."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path


def create_database(path):
    """Créer uniquement un nouveau fichier, sans écraser une base existante."""
    path = Path(path)
    with path.open("xb"):
        pass
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE simulation_runs (
                run_id TEXT PRIMARY KEY, started_at TEXT, source_sha256 TEXT,
                seed INTEGER, interval_seconds REAL, status TEXT
            );
            CREATE TABLE measurements (
                measurement_id TEXT PRIMARY KEY, run_id TEXT, machine_id TEXT,
                measured_at TEXT, scenario TEXT, simulated_state TEXT,
                features_json TEXT
            );
            CREATE TABLE predictions (
                measurement_id TEXT PRIMARY KEY, scored_at TEXT,
                model_version TEXT, probability REAL, prediction INTEGER,
                threshold REAL
            );
            CREATE TABLE events (
                event_id INTEGER PRIMARY KEY, run_id TEXT, machine_id TEXT,
                occurred_at TEXT, event_type TEXT, details TEXT
            );
        """)
        db.executemany(
            "INSERT INTO simulation_runs VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("old", "2025-01-01T00:00:00+00:00", "fixture", 0, 5, "completed"),
                ("evaluation", "2026-01-15T09:00:00+00:00", "fixture", 42, 5, "completed"),
            ],
        )
        values = {
            "M001": [
                (298, 308, 1500, 40, 100, "L", "running", 0.9),
                (299, 310, 1490, 50, 105, "L", "running", 0.3),
                (300, 312, 1480, 60, 110, "L", "running", 0.1),
            ],
            "M002": [
                (299, 309, 1400, 55, 150, "M", "running", 0.2),
                (300, 313, 1390, 65, 160, "M", "running", 0.15),
                (301, 316, 1380, 75, 170, "M", "failed", None),
            ],
            "M003": [
                (297, 307, 1600, 30, 50, "H", "running", 0.05),
                (298, 308, 1590, 35, 60, "H", "failed", None),
                (299, 309, 1580, 40, 70, "H", "maintenance", None),
            ],
        }
        columns = [
            "Air temperature [K]",
            "Process temperature [K]",
            "Rotational speed [rpm]",
            "Torque [Nm]",
            "Tool wear [min]",
            "Type",
        ]
        for machine, history in values.items():
            for index, item in enumerate(history):
                timestamp = f"2026-01-15T10:{index * 5:02d}:00+00:00"
                measurement_id = f"{machine}-{index}"
                features = dict(zip(columns, item[:6], strict=True))
                db.execute(
                    "INSERT INTO measurements VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        measurement_id,
                        "evaluation",
                        machine,
                        timestamp,
                        "fixture",
                        item[6],
                        json.dumps(features),
                    ),
                )
                probability = item[7]
                if probability is not None:
                    db.execute(
                        "INSERT INTO predictions VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            measurement_id,
                            timestamp,
                            "18",
                            probability,
                            int(probability >= 0.1667),
                            0.1667,
                        ),
                    )
        db.execute(
            "INSERT INTO measurements VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "hidden",
                "old",
                "M999",
                "2025-01-01T00:00:00+00:00",
                "fixture",
                "running",
                json.dumps(dict(zip(columns, [999, 999, 999, 999, 999, "L"], strict=True))),
            ),
        )
        db.executemany(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    1,
                    "evaluation",
                    "M002",
                    "2026-01-14T20:00:00+00:00",
                    "simulated_failed",
                    "fixture",
                ),
                (
                    2,
                    "evaluation",
                    "M002",
                    "2026-01-15T10:10:00+00:00",
                    "simulated_failed",
                    "fixture",
                ),
                (
                    3,
                    "evaluation",
                    "M003",
                    "2026-01-15T10:05:00+00:00",
                    "simulated_failed",
                    "fixture",
                ),
                (4, "old", "M999", "2025-01-01T00:00:00+00:00", "simulated_failed", "excluded"),
            ],
        )
        db.commit()
    return path
