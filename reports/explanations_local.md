# Explications locales — AI4I

Modèle 18, seuil de décision : 0.1667.
Trois observations sélectionnées pour leur forte probabilité de panne ; elles ne constituent pas un échantillon représentatif.

Les contributions SHAP sont exprimées en log-odds. Une contribution positive augmente le score de panne par rapport au score de base ; une contribution négative le diminue. Ce ne sont pas des causes prouvées.

## Machine 1 — ligne de test 1189

Probabilité de panne : 99.94%. Décision : panne prédite.

| Variable | Valeur observée | Contribution SHAP | Effet sur le score |
|---|---|---:|---|
| Torque [Nm] | 69.7 | +11.8587 | augmente |
| Rotational speed [rpm] | 1402 | +1.2996 | augmente |
| Air temperature [K] | 298.7 | -0.2314 | diminue |
| Tool wear [min] | 64 | -0.2095 | diminue |
| Process temperature [K] | 310.1 | +0.0659 | augmente |
| Type | M | -0.0517 | diminue |

![Explication SHAP](shap_waterfall_1.png)

## Machine 2 — ligne de test 1745

Probabilité de panne : 99.81%. Décision : panne prédite.

| Variable | Valeur observée | Contribution SHAP | Effet sur le score |
|---|---|---:|---|
| Torque [Nm] | 68.2 | +8.7809 | augmente |
| Air temperature [K] | 302.6 | +1.6693 | augmente |
| Tool wear [min] | 187 | +0.8416 | augmente |
| Rotational speed [rpm] | 1227 | +0.7455 | augmente |
| Type | M | -0.3750 | diminue |
| Process temperature [K] | 311.6 | -0.0949 | diminue |

![Explication SHAP](shap_waterfall_2.png)

## Machine 3 — ligne de test 1225

Probabilité de panne : 99.61%. Décision : panne prédite.

| Variable | Valeur observée | Contribution SHAP | Effet sur le score |
|---|---|---:|---|
| Torque [Nm] | 65.3 | +8.5081 | augmente |
| Tool wear [min] | 192 | +2.3626 | augmente |
| Air temperature [K] | 300.8 | -0.4872 | diminue |
| Type | L | +0.2790 | augmente |
| Process temperature [K] | 309.9 | +0.2112 | augmente |
| Rotational speed [rpm] | 1312 | -0.0309 | diminue |

![Explication SHAP](shap_waterfall_3.png)

## Attributs sensibles et limites

dataset.yaml ne définit aucun attribut sensible personnel. Le test contrefactuel sur ces attributs est donc non applicable. Aucune conclusion de non-discrimination n'est déduite de cette absence.

Ces explications décrivent le comportement du modèle. Elles ne valident ni la panne réelle ni l'effet causal d'une intervention.
