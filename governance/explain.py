"""Explications SHAP globales du champion AI4I."""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import mlflow.sklearn
import numpy as np
import pandas as pd
import shap
from mlflow import MlflowClient

from src.dataset_config import load_config
from src.promote import MODEL_NAME
from src.train import TEST_CSV

REPORTS = Path("reports")


def load_champion():
    client = MlflowClient()
    version = client.get_model_version_by_alias(MODEL_NAME, "champion")
    run = client.get_run(version.run_id)
    model = mlflow.sklearn.load_model(f"models:/{MODEL_NAME}/{version.version}")
    threshold = float(run.data.params["decision_threshold"])
    return model, str(version.version), threshold


def explain(model, X, features):
    preprocess = model.named_steps["preprocess"]
    estimator = model.named_steps["model"]
    transformed = preprocess.transform(X)
    if hasattr(transformed, "toarray"):
        transformed = transformed.toarray()
    names = list(preprocess.get_feature_names_out())
    data = pd.DataFrame(transformed, columns=names)

    explainer = shap.TreeExplainer(estimator, model_output="raw")
    values = explainer(data)

    # Pour ce GradientBoosting binaire, les contributions sont en log-odds.
    reconstructed = values.base_values + values.values.sum(axis=1)
    if not np.allclose(reconstructed, model.decision_function(X), atol=1e-5):
        raise ValueError("La reconstruction SHAP ne correspond pas au modèle.")

    origins = []
    for name in names:
        short = name.split("__", 1)[-1]
        matches = [f for f in features if short == f or short.startswith(f + "_")]
        if not matches:
            raise ValueError(f"Variable d'origine inconnue : {name}")
        origins.append(max(matches, key=len))

    mapping = np.array(
        [[origin == feature for feature in features] for origin in origins],
        dtype=float,
    )
    grouped = shap.Explanation(
        values=values.values @ mapping,
        base_values=values.base_values,
        feature_names=features,
    )
    return values, grouped


def main():
    REPORTS.mkdir(parents=True, exist_ok=True)
    cfg = load_config()
    model, version, threshold = load_champion()
    X = pd.read_csv(TEST_CSV)[cfg.features]
    X = X.sample(n=min(300, len(X)), random_state=42)
    values, grouped = explain(model, X, cfg.features)

    shap.plots.bar(grouped, max_display=len(cfg.features), show=False)
    plt.tight_layout()
    plt.savefig(REPORTS / "shap_summary_bar.png", dpi=160, bbox_inches="tight")
    plt.close()

    # Le beeswarm conserve les colonnes encodées, dont les modalités de Type.
    shap.plots.beeswarm(values, max_display=15, show=False)
    plt.tight_layout()
    plt.savefig(REPORTS / "shap_beeswarm.png", dpi=160, bbox_inches="tight")
    plt.close()

    importance = dict(
        zip(
            cfg.features,
            np.abs(grouped.values).mean(axis=0).tolist(),
            strict=True,
        )
    )
    report = {
        "model_version": version,
        "decision_threshold": threshold,
        "sample_size": len(X),
        "output_space": "log-odds",
        "importance": importance,
        "sensitive_ranks": {
            attr.column: sorted(importance, key=importance.get, reverse=True).index(attr.column) + 1
            for attr in cfg.sensitive
        },
    }
    (REPORTS / "shap_importance.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Modèle {version} — {len(X)} observations expliquées")
    for feature, score in sorted(importance.items(), key=lambda item: item[1], reverse=True):
        print(f"{feature}: {score:.4f}")
    print("Graphiques : reports/shap_summary_bar.png et reports/shap_beeswarm.png")


if __name__ == "__main__":
    main()
