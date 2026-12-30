"""Simule un parc de machines et enregistre les prédictions réelles de l'API."""

import argparse
import fcntl
import threading
import csv
import hashlib
import json
import math
import os
import random
import sqlite3
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/raw/dataset.csv"
DATABASE = ROOT / "maintenance/data/simulation.sqlite3"

NUMERIC = [
    "Air temperature [K]",
    "Process temperature [K]",
    "Rotational speed [rpm]",
    "Torque [Nm]",
    "Tool wear [min]",
]


def now():
    return datetime.now(UTC).isoformat()


def initialize(connection):
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS simulation_runs (
            run_id TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            seed INTEGER NOT NULL,
            interval_seconds REAL NOT NULL,
            status TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS measurements (
            measurement_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES simulation_runs(run_id),
            machine_id TEXT NOT NULL,
            measured_at TEXT NOT NULL,
            scenario TEXT NOT NULL,
            simulated_state TEXT NOT NULL,
            features_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS predictions (
            measurement_id TEXT PRIMARY KEY REFERENCES measurements(measurement_id),
            scored_at TEXT NOT NULL,
            model_version TEXT NOT NULL,
            probability REAL NOT NULL,
            prediction INTEGER NOT NULL,
            threshold REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events (
            event_id INTEGER PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES simulation_runs(run_id),
            machine_id TEXT,
            occurred_at TEXT NOT NULL,
            event_type TEXT NOT NULL,
            details TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS measurements_machine_time
            ON measurements(run_id, machine_id, measured_at);
    """)


def record_event(connection, run_id, machine_id, event_type, details):
    connection.execute(
        """INSERT INTO events
           (run_id, machine_id, occurred_at, event_type, details)
           VALUES (?, ?, ?, ?, ?)""",
        (run_id, machine_id, now(), event_type, details),
    )


def generate(base, index, step, rng, all_drift=False):
    """Cycle pédagogique de 60 pas ; les pannes sont imposées, pas prédites."""
    features = dict(base)
    # Two machines per group of ten, staggered by six samples per group.
    delay = (index // 10) * 6
    phase = max(0, step-delay) % 60
    degrading = index % 10 >= 8 and step >= delay
    state = "running"
    scenario = "stable"

    # Petites variations continues autour des valeurs initiales.
    # L'usure reste constante hors du scénario de dégradation.
    for name in NUMERIC:
        if name == "Tool wear [min]":
            continue
        scale = 0.08 if "temperature" in name else 0.3
        wave = math.sin(0.25 * step + index)
        features[name] = round(max(0, base[name] + scale * wave), 2)

    if degrading:
        # 12 pas normaux, 24 pas de progression, puis plateau.
        progress = max(0.0, min(1.0, (phase - 11) / 24))
        scenario = "reference" if phase < 12 else "progressive_drift"

        offsets = {
            "Air temperature [K]": 3.0,
            "Process temperature [K]": 3.0,
            "Torque [Nm]": 20.0,
            "Tool wear [min]": 70.0,
        }
        for name, amplitude in offsets.items():
            features[name] = round(features[name] + amplitude * progress, 2)

        if 48 <= phase < 54:
            state = "failed"
            scenario = "failure_demo"
        elif phase >= 54:
            state = "maintenance"
            scenario = "maintenance_reset"
            features = dict(base)

    if all_drift and index % 10 < 8:
        # Same reference and plateau as the existing check. No forced failure here.
        phase = step % 60
        start = 11 + index % 7
        progress = max(0, min(1, (phase-start)/(35-start), (59-phase)/12))
        scenario = "reference" if phase < 12 else ("progressive_drift" if phase < 48 else "recovery")
        offsets = [("Air temperature [K]", 2.5), ("Process temperature [K]", 2.5),
                   ("Torque [Nm]", 12)]
        for j,(name,amplitude) in enumerate(offsets):
            if (index+j)%4 != 0:
                features[name] = round(features[name]+amplitude*progress,2)
    return features, scenario, state


def score(instances):
    base_url = os.getenv("SCORING_API_URL", "http://localhost:30080").rstrip("/")
    host = os.getenv("SCORING_API_HOST", "scoring-model-predictor.scoring.example.com")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if host:
        headers["Host"] = host
    request = Request(
        f"{base_url}/predict",
        data=json.dumps({"instances": instances}, allow_nan=False).encode(),
        headers=headers,
        method="POST",
    )
    with urlopen(request, timeout=30) as response:
        result = json.load(response)

    threshold = float(result["threshold"])
    predictions = result["predictions"]
    if not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("Seuil invalide")
    if len(predictions) != len(instances) or not result["model_version"]:
        raise ValueError("Réponse de prédiction incomplète")

    for prediction in predictions:
        probability = float(prediction["probability"])
        decision = prediction["prediction"]
        if not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ValueError("Probabilité invalide")
        if decision not in (0, 1) or decision != int(probability >= threshold):
            raise ValueError("Décision incohérente")
    return result


def acquire():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    handle = DATABASE.with_suffix(".sim.lock").open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise
    return handle


def main(argv=None, stop=None, ready=None):
    stop = stop or threading.Event()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--steps", type=int, default=0, help="0 = continu")
    parser.add_argument("--interval", type=float, default=5)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--machines", type=int, choices=(10, 20, 50), default=10)
    parser.add_argument("--all-drift", action="store_true")
    args = parser.parse_args(argv)
    if args.steps < 0 or not math.isfinite(args.interval) or args.interval <= 0:
        parser.error("steps doit être positif ou nul ; interval doit être positif.")

    rng = random.Random(args.seed)
    with SOURCE.open(encoding="utf-8", newline="") as file:
        rows = [row for row in csv.DictReader(file) if row["Machine failure"] == "0"]
    selected = rng.sample(rows, args.machines)
    bases = [
        {**{name: float(row[name]) for name in NUMERIC}, "Type": row["Type"]} for row in selected
    ]

    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE, timeout=10)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    initialize(connection)

    run_id = str(uuid.uuid4())
    with connection:
        connection.execute(
            "INSERT INTO simulation_runs VALUES (?, ?, ?, ?, ?, ?)",
            (
                run_id,
                now(),
                hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
                args.seed,
                args.interval,
                "running",
            ),
        )
        record_event(
            connection,
            run_id,
            None,
            "simulation_started",
            f"{args.machines} machines fictives ; scénarios pédagogiques accélérés. Dérive générale = {args.all_drift}",
        )

    print(f"Simulation : {run_id}", flush=True)
    print("Données simulées ; les scores proviennent de l'API déployée.", flush=True)
    print("Les pannes du scénario ne sont pas déduites des scores.", flush=True)
    previous_states = {}
    step = 0
    final_status = "completed"

    try:
        while args.steps == 0 or step < args.steps:
            if stop.is_set():
                final_status = "stopped"
                break
            started = time.monotonic()
            measured_at = now()
            records = []
            active = []

            with connection:
                for index, base in enumerate(bases):
                    machine_id = f"M{index + 1:03d}"
                    features, scenario, state = generate(base, index, step, rng, args.all_drift)
                    measurement_id = str(uuid.uuid4())
                    connection.execute(
                        "INSERT INTO measurements VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            measurement_id,
                            run_id,
                            machine_id,
                            measured_at,
                            scenario,
                            state,
                            json.dumps(features, allow_nan=False),
                        ),
                    )
                    if previous_states.get(machine_id, "running") != state:
                        record_event(
                            connection,
                            run_id,
                            machine_id,
                            f"simulated_{state}",
                            "Transition imposée par le scénario de démonstration.",
                        )
                    previous_states[machine_id] = state
                    if state == "running":
                        active.append(features)
                        records.append((measurement_id, machine_id))

            if step == 0 and ready:
                ready()
            if active:
                try:
                    result = score(active)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    with connection:
                        record_event(
                            connection,
                            run_id,
                            None,
                            "scoring_error",
                            f"{type(exc).__name__}: {str(exc)[:300]}",
                        )
                    print(f"Cycle {step + 1} : scoring indisponible : {exc}", flush=True)
                else:
                    scored_at = now()
                    with connection:
                        for (measurement_id, _), prediction in zip(
                            records, result["predictions"], strict=True
                        ):
                            connection.execute(
                                "INSERT INTO predictions VALUES (?, ?, ?, ?, ?, ?)",
                                (
                                    measurement_id,
                                    scored_at,
                                    str(result["model_version"]),
                                    float(prediction["probability"]),
                                    prediction["prediction"],
                                    result["threshold"],
                                ),
                            )
                    alerts = sum(p["prediction"] for p in result["predictions"])
                    print(
                        f"Cycle {step + 1} : {args.machines} mesures | {len(active)} prédictions "
                        f"| {alerts} au-dessus du seuil "
                        f"| modèle {result['model_version']}",
                        flush=True,
                    )

            step += 1
            if args.steps == 0 or step < args.steps:
                stop.wait(max(0, args.interval - (time.monotonic() - started)))
    except KeyboardInterrupt:
        final_status = "stopped"
        print("\nArrêt demandé.", flush=True)
    except Exception:
        final_status = "error"
        raise
    finally:
        with connection:
            connection.execute(
                "UPDATE simulation_runs SET status = ? WHERE run_id = ?",
                (final_status, run_id),
            )
        connection.close()
        print(f"Base enregistrée : {DATABASE}", flush=True)


if __name__ == "__main__":
    with acquire():
        main()
