"""Documente l'applicabilité de l'audit d'équité pour AI4I."""

import json
from pathlib import Path

from mlflow import MlflowClient

from src.dataset_config import load_config
from src.promote import MODEL_NAME


def main():
    cfg = load_config()
    if cfg.sensitive:
        raise SystemExit(
            "Des attributs sensibles sont définis : une analyse par groupe est requise."
        )

    client = MlflowClient()
    version = client.get_model_version_by_alias(MODEL_NAME, "champion")
    run = client.get_run(version.run_id)

    report = {
        "status": "not_applicable",
        "reason": (
            "dataset.yaml ne définit aucun attribut sensible personnel. "
            "Les données AI4I décrivent des machines. "
            "Aucune conclusion d'équité entre groupes humains n'est établie."
        ),
        "model_name": MODEL_NAME,
        "model_version": str(version.version),
        "run_id": version.run_id,
        "decision_threshold": float(run.data.params["decision_threshold"]),
        "attributes": {},
    }
    path = Path("reports/fairness_baseline.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
