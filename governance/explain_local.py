"""Explique trois demandes à forte probabilité de panne."""

import json

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import shap

from governance.explain import REPORTS, explain, load_champion
from src.dataset_config import load_config
from src.train import TEST_CSV


def main():
    REPORTS.mkdir(parents=True, exist_ok=True)
    cfg = load_config()
    model, version, threshold = load_champion()
    X = pd.read_csv(TEST_CSV)[cfg.features]
    probabilities = model.predict_proba(X)[:, 1]

    selected = np.argsort(-probabilities, kind="stable")[:3]
    cases = X.iloc[selected]
    values, grouped = explain(model, cases, cfg.features)

    lines = [
        "# Explications locales — AI4I",
        "",
        f"Modèle {version}, seuil de décision : {threshold}.",
        "Trois observations sélectionnées pour leur forte probabilité de panne ; "
        "elles ne constituent pas un échantillon représentatif.",
        "",
        "Les contributions SHAP sont exprimées en log-odds. Une contribution "
        "positive augmente le score de panne par rapport au score de base ; "
        "une contribution négative le diminue. Ce ne sont pas des causes prouvées.",
        "",
    ]
    records = []

    for i, position in enumerate(selected):
        probability = float(probabilities[position])
        prediction = int(probability >= threshold)
        filename = f"shap_waterfall_{i + 1}.png"
        shap.plots.waterfall(values[i], max_display=12, show=False)
        plt.savefig(REPORTS / filename, dpi=160, bbox_inches="tight")
        plt.close()

        lines += [
            f"## Machine {i + 1} — ligne de test {int(position)}",
            "",
            f"Probabilité de panne : {probability:.2%}. "
            f"Décision : {'panne prédite' if prediction else 'pas de panne prédite'}.",
            "",
            "| Variable | Valeur observée | Contribution SHAP | Effet sur le score |",
            "|---|---|---:|---|",
        ]
        order = np.argsort(-np.abs(grouped.values[i]))
        contributions = {}
        for j in order:
            feature = cfg.features[j]
            contribution = float(grouped.values[i, j])
            contributions[feature] = contribution
            effect = (
                "augmente"
                if contribution > 0
                else "diminue"
                if contribution < 0
                else "ne change pas"
            )
            lines.append(
                f"| {feature} | {cases.iloc[i][feature]} | {contribution:+.4f} | {effect} |"
            )
        lines += ["", f"![Explication SHAP]({filename})", ""]
        records.append(
            {
                "test_row": int(position),
                "probability": probability,
                "prediction": prediction,
                "contributions": contributions,
            }
        )

    lines += [
        "## Attributs sensibles et limites",
        "",
        "dataset.yaml ne définit aucun attribut sensible personnel. Le test "
        "contrefactuel sur ces attributs est donc non applicable. Aucune "
        "conclusion de non-discrimination n'est déduite de cette absence.",
        "",
        "Ces explications décrivent le comportement du modèle. Elles ne "
        "valident ni la panne réelle ni l'effet causal d'une intervention.",
    ]
    (REPORTS / "explanations_local.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (REPORTS / "explanations_local.json").write_text(
        json.dumps(
            {
                "model_version": version,
                "decision_threshold": threshold,
                "output_space": "log-odds",
                "cases": records,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    for record in records:
        print(
            f"Ligne {record['test_row']} : "
            f"probabilité={record['probability']:.2%}, "
            f"prédiction={record['prediction']}"
        )
    print("Trois graphiques et rapport reports/explanations_local.md générés.")


if __name__ == "__main__":
    main()
