"""Importe les observations AI4I dans une base locale de démonstration."""

import csv
import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/raw/dataset.csv"
DATABASE = ROOT / "maintenance/data/maintenance.sqlite3"

NUMERIC = [
    "Air temperature [K]",
    "Process temperature [K]",
    "Rotational speed [rpm]",
    "Torque [Nm]",
    "Tool wear [min]",
]


def main():
    fingerprint = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    observations = []

    with SOURCE.open(encoding="utf-8", newline="") as file:
        for number, row in enumerate(csv.DictReader(file), start=1):
            features = {name: float(row[name]) for name in NUMERIC}
            features["Type"] = row["Type"]
            failure = int(row["Machine failure"])
            if failure not in (0, 1):
                raise ValueError(f"Cible invalide à la ligne {number}")
            observations.append(
                (
                    f"OBS-{number:05d}",
                    number,
                    json.dumps(features, ensure_ascii=False, allow_nan=False),
                    failure,
                )
            )

    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DATABASE) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS dataset_info "
            "(name TEXT PRIMARY KEY, sha256 TEXT NOT NULL)"
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS observations (
                observation_id TEXT PRIMARY KEY,
                source_row INTEGER NOT NULL UNIQUE,
                features_json TEXT NOT NULL,
                observed_failure INTEGER NOT NULL CHECK(observed_failure IN (0, 1))
            )"""
        )
        previous = connection.execute(
            "SELECT sha256 FROM dataset_info WHERE name = ?", ("ai4i",)
        ).fetchone()

        if previous and previous[0] != fingerprint:
            raise SystemExit(
                "Le dataset a changé : import interrompu pour préserver les références."
            )

        if not previous:
            connection.executemany(
                "INSERT INTO observations VALUES (?, ?, ?, ?)", observations
            )
            connection.execute(
                "INSERT INTO dataset_info VALUES (?, ?)", ("ai4i", fingerprint)
            )

        total, failures = connection.execute(
            "SELECT COUNT(*), SUM(observed_failure) FROM observations"
        ).fetchone()

    print("Base :", DATABASE)
    print("Observations :", total)
    print("Pannes étiquetées dans le dataset :", failures)
    print("Taux de panne du dataset :", f"{failures / total:.2%}")
    print("Références : OBS-00001, OBS-00002…")
    print("Ces références désignent des observations, pas des machines suivies.")
    print("Aucune prédiction du modèle n'a encore été enregistrée dans cette base.")


if __name__ == "__main__":
    main()
