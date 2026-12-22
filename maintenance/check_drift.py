"""Compare la référence au plateau dégradé d'une session de 60 cycles."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import yaml

from src.detect_drift import column_drift

ROOT = Path(__file__).resolve().parents[1]

# Seuils pédagogiques, exprimés dans l'unité de chaque variable.
MINIMUM_CHANGES = {
    "Air temperature [K]": 1.0,
    "Process temperature [K]": 1.0,
    "Rotational speed [rpm]": 20.0,
    "Torque [Nm]": 5.0,
    "Tool wear [min]": 10.0,
}


def compare_windows(reference, current, alpha, psi_threshold):
    """Associe les statistiques du socle à un changement moyen minimal."""
    if len(reference) < 12 or len(current) < 12:
        raise ValueError("Au moins 12 mesures sont nécessaires par fenêtre.")

    ref = pd.DataFrame(reference)
    cur = pd.DataFrame(current)
    results = []

    for column, minimum in MINIMUM_CHANGES.items():
        statistics = column_drift(ref[column], cur[column], numeric=True)
        difference = float(cur[column].mean() - ref[column].mean())
        statistical_signal = statistics["p_value"] < alpha and statistics["psi"] >= psi_threshold
        material_change = abs(difference) >= minimum

        results.append(
            {
                "column": column,
                "reference_mean": float(ref[column].mean()),
                "current_mean": float(cur[column].mean()),
                "mean_difference": difference,
                **statistics,
                "minimum_mean_change": minimum,
                "statistical_signal": bool(statistical_signal),
                "material_change": bool(material_change),
                "demo_alert": bool(statistical_signal and material_change),
            }
        )

    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()

    database = ROOT / "maintenance/data/simulation.sqlite3"
    settings = yaml.safe_load((ROOT / "params.yaml").read_text(encoding="utf-8"))["drift"]

    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        run = connection.execute(
            "SELECT * FROM simulation_runs WHERE run_id = ?",
            (args.run_id,),
        ).fetchone()
        if run is None or run["status"] != "completed":
            raise SystemExit("Une session terminée est nécessaire.")

        records = connection.execute(
            """
            SELECT machine_id, features_json
            FROM measurements WHERE run_id = ?
            ORDER BY machine_id, measured_at
            """,
            (args.run_id,),
        ).fetchall()

    results = []
    for machine_id in ("M001", "M009", "M010"):
        rows = [
            json.loads(row["features_json"]) for row in records if row["machine_id"] == machine_id
        ]
        if len(rows) != 60:
            raise SystemExit(f"{machine_id} : attendu exactement 60 mesures.")

        comparisons = compare_windows(
            rows[:12],
            rows[36:48],
            settings["ks_alpha"],
            settings["psi_threshold"],
        )
        for item in comparisons:
            results.append({"machine_id": machine_id, **item})

        alerts = [item["column"] for item in comparisons if item["demo_alert"]]
        print(f"{machine_id} : {len(alerts)} changement(s) signalé(s)")
        for column in alerts:
            print(f"  - {column}")

    report = {
        "run_id": args.run_id,
        "seed": run["seed"],
        "source_sha256": run["source_sha256"],
        "data_origin": "simulation",
        "reference_cycles": [1, 12],
        "current_cycles": [37, 48],
        "thresholds": {
            "ks_alpha": settings["ks_alpha"],
            "psi_threshold": settings["psi_threshold"],
            "minimum_mean_changes": MINIMUM_CHANGES,
        },
        "limitations": [
            "Fenêtres courtes et mesures temporellement dépendantes.",
            "Statistiques exploratoires, sans garantie de calibration.",
            "Seuils pédagogiques, sans valeur de limites industrielles.",
            "Aucune mesure de performance du modèle en conditions réelles.",
        ],
        "results": results,
    }

    # Identifiant provenant de la base, utilisé seulement comme nom de fichier.
    filename = f"drift_demo_{run['run_id']}.json"
    output = ROOT / "maintenance/reports" / filename
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(f"Rapport : {output}")


if __name__ == "__main__":
    main()
