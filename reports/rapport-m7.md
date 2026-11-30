# Rapport — Lab 7 : monitoring du modèle de scoring

## 1. Architecture déployée

Le projet utilise le dataset industriel AI4I pour prédire les défaillances
de machines. L’API FastAPI instrumentée est déployée avec KServe et Knative
dans le namespace scoring.

Prometheus collecte les métriques de l’API via un PodMonitor. Grafana les
présente dans le dashboard scoring-overview. Les règles Prometheus
déclenchent des alertes transmises à Alertmanager.

Alloy collecte les journaux de prédiction et les transmet à Loki.
Un CronJob Evidently, exécuté toutes les 15 minutes, compare les données
de référence aux caractéristiques des demandes récentes récupérées dans Loki.
Il publie les métriques de dérive dans Pushgateway et les rapports HTML
dans le stockage S3.

Le webhook CT peut déclencher un ré-entraînement Kubeflow Pipelines.
MLflow conserve les modèles. GitHub Actions construit l’image de l’API,
puis Argo CD synchronise les configurations Git vers Kubernetes.
La promotion du canary reste soumise à une analyse des métriques.

## 2. Instrumentation et dashboard

| Métrique | Type | Labels principaux | Utilité |
|---|---|---|---|
| http_requests_total | Counter | method, handler, code | Débit et erreurs HTTP |
| ml_predictions_total | Counter | model, version, outcome | Nombre de décisions par classe |
| ml_inference_latency_seconds | Histogram | Selon instrumentation | Latence d’inférence et quantiles |
| ml_prediction_score | Histogram | Selon instrumentation | Distribution des probabilités |
| ml_model_info | Gauge | api_version, model_version | Identification du modèle servi |

Le dashboard scoring-overview regroupe les indicateurs de service, les
décisions du modèle, la dérive, les ressources et les journaux.

En trafic normal, les métriques sont collectées et les prédictions sont
visibles dans Loki. Pendant le trafic dérivé, les distributions des données
et le taux de décisions positives changent.

Le contrat dataset.yaml ne définit aucun attribut sensible : l’absence de
données dans le panneau consacré aux groupes sensibles est donc attendue.

Le contrôle du dashboard a été adapté pour vérifier le fichier JSON depuis
grafana-sc-dashboard avec Python : les outils système nécessaires ne sont
pas disponibles dans le conteneur principal Grafana.

## 3. Alertes

| Alerte | Condition résumée | Sévérité | Runbook |
|---|---|---|---|
| ScoringHighLatency | P95 supérieur à 200 ms pendant 5 minutes | warning | monitoring/runbooks.md#scoringhighlatency |
| ScoringErrorBudgetBurn | Consommation excessive du budget d’erreur sur plusieurs fenêtres | critical | monitoring/runbooks.md#scoringerrorbudgetburn |
| ScoringDataDrift | Variable détectée en dérive pendant 5 minutes | warning | monitoring/runbooks.md#scoringdatadrift |
| ScoringPositiveRateShift | Écart du taux positif supérieur à 10 points, avec trafic suffisant | warning | monitoring/runbooks.md#scoringpositiverateshift |
| ScoringNoReplicaAvailable | Aucune réplique disponible pendant 2 minutes | critical | monitoring/runbooks.md#scoringnoreplicaavailable |
| ScoringDriftJobStale | Dernière publication de dérive datant de plus de 45 minutes, pendant 5 minutes | warning | monitoring/runbooks.md#scoringdriftjobstale |

Une alerte de burn rate mesure la vitesse de consommation du budget
d’erreur associé au SLO. Les fenêtres courtes et longues permettent de
détecter les incidents rapides ou persistants, en limitant les alertes
provoquées par des variations brèves.

Les notifications ont été testées sur Webhook.site avec un récepteur
Alertmanager au format Slack. La réception sur un véritable espace Slack
n’a pas été testée.

## 4. Démo drift → alerte → ré-entraînement

Le trafic dérivé applique les paramètres Air temperature [K]=1.1 et
Torque [Nm]=1.5 au générateur.

| Repère | Événement observé |
|---|---|
| 28 novembre 2026, 22:08:24 UTC | Rapport Evidently : 5000 demandes, PSI température 2.064 et couple 0.407 ; 2 variables sur 6 en dérive |
| Après le délai de maintien de 5 minutes | ScoringDataDrift passe de Pending à Firing ; notification reçue sur Webhook.site |
| Exécution locale suivante | PSI température 3.264 et couple 0.712 ; webhook CT accepté avec HTTP 202 |
| Run KFP | 4e9291e5-6352-4c7d-8281-a67b70a2869f terminé avec succès ; nouveau champion MLflow 18 |
| Après CI et synchronisation | Image 2.1.15 déployée en staging, puis en canary de production |

Le nouveau modèle est un GradientBoostingClassifier exporté en ONNX,
avec un seuil de décision de 0.1667.

Le 30 novembre 2026 à 09:31:57 UTC, une nouvelle analyse en trafic normal
a traité 5000 demandes : aucune des six variables n’était en dérive.
Le rapport est enregistré sous :
s3://monitoring/drift-reports/drift-20261130T093157Z.html

## 5. Analyse du canary

La révision stable scoring-model-predictor-00007 sert l’image 2.1.14
et le modèle 17. La révision canary scoring-model-predictor-00008
sert l’image 2.1.15 et le modèle 18.

L’analyse a validé les paliers 10 %, puis 50 %, sur des fenêtres de
5 minutes avec du trafic normal.

Résultats au palier 50 % :

| Contrôle | Résultat | Verdict |
|---|---|---|
| Collecte Prometheus | up=1 | PASS |
| Volume | 1671 requêtes stables, 1713 canary ; minimum 100 | PASS |
| Erreurs 5xx | 0 % pour les deux révisions ; maximum 1 % | PASS |
| Latence P95 | Canary 97.0 ms, stable 94.1 ms ; limite calculée 141 ms | PASS |
| Distribution des scores | PSI 0.093 ; maximum 0.25 | PASS |
| Décisions positives | Canary 3.9 %, stable 2.8 % ; écart affiché +1.2 point | PASS |

L’analyse a recommandé PROMOTE. Les commandes appliquées sont :
uv run python -m pipelines.gitops promote
git push origin main

Le commit de promotion est ee664e1.
Le statut du service Knative confirme ensuite 100 % du trafic sur
scoring-model-predictor-00008.

Le rapport détaillé est conservé dans reports/m7/canary-analysis.md.

## 6. Améliorations à prévoir

- Ajuster les seuils et fenêtres des alertes à partir d’un historique
  représentatif de la charge.
- Collecter les défaillances réellement observées pour mesurer les
  performances prédictives : une dérive seule ne démontre pas une
  baisse de précision du modèle.
- Définir une politique de rétention des journaux et des rapports S3.
- Relier les notifications à un véritable canal d’équipe et utiliser
  des liens de runbook accessibles.
- Étendre la validation avant promotion aux coûts métier des faux
  positifs et des faux négatifs.
