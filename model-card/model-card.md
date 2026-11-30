# Model Card — Maintenance prédictive AI4I

## 1. Détails du modèle

- Modèle MLflow : scoring-model, version 18, alias champion au moment de l’audit.
- Run MLflow : 2040628d39c246e38e7d7bcad9d42ba3.
- Algorithme : GradientBoostingClassifier.
- Paramètres : 100 arbres, profondeur maximale 3, learning_rate 0.1,
  random_state 42.
- Responsable du projet pédagogique : Ibtissem Moussa.
- Les licences du code, des dépendances et des données doivent être
  considérées séparément.

## 2. Usage prévu et limites d’utilisation

Le modèle estime le risque de défaillance d’une machine à partir de
mesures industrielles. Les utilisateurs visés sont les équipes de
maintenance et les analystes, dans le cadre de ce démonstrateur.

Usages hors périmètre :
- prendre des décisions de crédit, de recrutement ou concernant des personnes ;
- commander automatiquement l’arrêt d’un équipement critique sans validation ;
- utiliser le modèle sur un autre parc industriel sans évaluation préalable.

Le modèle constitue une aide à la décision, pas une garantie de sécurité.

## 3. Facteurs : entrées, sortie et seuil

Variables numériques :
Air temperature [K], Process temperature [K], Rotational speed [rpm],
Torque [Nm], Tool wear [min].

Variable catégorielle : Type.

Cible : Machine failure ; classe positive 1 = panne.

La sortie est une probabilité estimée de panne. Le seuil enregistré
est 0.1667 : au-dessus ou à ce seuil, la décision est 1.

Ce seuil reflète une hypothèse pédagogique de coût : une panne manquée
coûte 5 unités, une fausse alerte 1 unité. Ces unités ne sont pas
des montants financiers mesurés.

## 4. Données d’entraînement

Source : AI4I 2020 Predictive Maintenance Dataset, UCI.
DOI : https://doi.org/10.24432/C5HS5C
Licence des données : CC BY 4.0.

Le dataset contient 10000 observations synthétiques de machines.
Le fichier d’entraînement inspecté contient 6400 lignes.
Le contrat et la séparation des données sont décrits dans dataset.yaml.

Ces données synthétiques ne démontrent pas la représentativité d’un
parc industriel réel. La période de collecte industrielle est non
applicable à ce jeu synthétique.

## 5. Données d’évaluation

Le jeu de test contient 2000 lignes, dont 68 pannes réelles dans le dataset,
soit 3.4 % de cas positifs.

Les résultats dépendent du découpage des données et ne suffisent pas
à établir une performance sur d’autres machines ou en exploitation réelle.
Les intervalles de confiance ne sont pas calculés dans cet audit.

## 6. Métriques : validation et test

Le modèle est entraîné sur 6400 observations.
Les métriques sans préfixe dans MLflow concernent la validation.
Les métriques préfixées test_ concernent le jeu de test.

| Métrique | Validation : 1600 lignes | Test : 2000 lignes |
|---|---:|---:|
| ROC AUC | 0.9773 | 0.9638 |
| Average precision | 0.7668 | 0.7890 |
| Précision | 55.71 % | 62.07 % |
| Rappel | 72.22 % | 79.41 % |
| F1 | 0.6290 | 0.6968 |
| Accuracy | 97.125 % | 97.65 % |
| Coût pédagogique total | 106 | 103 |

Le recalcul reproduit les métriques enregistrées, à l'arrondi près.
La différence entre validation et test provient des échantillons distincts.

Le seuil utilisé pour cet audit est 0.1667. Le seuil exact enregistré
pour l'évaluation test est 1/6 ; l'arrondi ne change pas les résultats
observés ici. Le taux de pannes prédites sur le test est de 4.35 %.

## 7. Analyse quantitative : erreurs et références naïves

Le test contient 68 pannes réelles sur 2000 observations.

| Résultat | Nombre |
|---|---:|
| Vrais négatifs | 1899 |
| Fausses alertes | 33 |
| Pannes manquées | 14 |
| Pannes détectées | 54 |

| Stratégie | Coût pédagogique total |
|---|---:|
| Toujours prédire « pas de panne » | 340 |
| Toujours prédire « panne » | 1932 |
| Champion 18 | 103 |

Le coût utilise FN=5 et FP=1 : ce sont des poids pédagogiques,
pas des montants financiers. Le modèle réduit ce coût par rapport
aux deux références, mais manque encore 14 pannes.

Détails : ../reports/evaluation_comparison.json et
../reports/model_card_metrics.json.

## 8. Considérations éthiques : équité et atténuations

dataset.yaml déclare sensitive: [].
Les variables décrivent des machines, sans attribut personnel sensible défini.

Les métriques de discrimination entre groupes humains, les tests de proxy
et les atténuations Fairlearn sont non applicables au contrat actuel.
Aucune conclusion d’absence de discrimination n’est revendiquée.

Les rapports fairness_baseline.json et fairness_mitigated.json documentent
cette décision, la version du modèle et son seuil.

Une analyse par Type de machine constituerait une analyse de robustesse
industrielle distincte ; elle n’est pas réalisée ici.

## 9. Explicabilité SHAP

Analyse globale sur 300 observations de test, tirées avec random_state=42.
Les contributions du Gradient Boosting sont exprimées en log-odds.
Les colonnes encodées sont regroupées par variable d’origine pour le classement.

| Variable | Moyenne des contributions absolues |
|---|---:|
| Air temperature [K] | 0.4194 |
| Tool wear [min] | 0.4055 |
| Torque [Nm] | 0.4052 |
| Rotational speed [rpm] | 0.3068 |
| Process temperature [K] | 0.1920 |
| Type | 0.0143 |

Trois cas locaux à forte probabilité ont été expliqués :
lignes de test 1189 (99.94 %), 1745 (99.81 %) et 1225 (99.61 %).

Ces cas ont été sélectionnés pour leur score élevé et ne sont pas représentatifs.
Les contributions expliquent le calcul du modèle ; elles ne démontrent
pas une causalité physique.

Figures : ../reports/shap_summary_bar.png et ../reports/shap_beeswarm.png.
Explications locales : ../reports/explanations_local.md.

## 10. Sécurité et traçabilité

Le modèle servi utilise ONNX.
ModelScan détecte une instruction dangereuse dans le pickle piégé
de démonstration. ONNX est ignoré par ce scanner : ce résultat ne constitue
pas une certification de sécurité.

L’inspection skops identifie numpy.dtype et sklearn.tree._tree.Tree,
tous deux présents dans la liste de confiance du projet.

L’image durcie est construite avec une base DHI Python 3.12,
un utilisateur non-root et un runtime minimal.
Son endpoint /health répond avec model_loaded=true.

Le scan initial signale 54 vulnérabilités HIGH Debian.
Le scan de l’image durcie en signale 21, ainsi qu’une alerte Python
dont la version setuptools déclarée ne correspond pas aux fichiers inspectés.
Les rapports et cette divergence sont conservés.

La construction et le test local de l’image durcie ne démontrent pas
son déploiement en production.

## 11. Mises en garde et recommandations

Prometheus et Grafana suivent le débit, les erreurs, la latence et les scores.
Alloy et Loki collectent les prédictions. Evidently analyse la dérive
des six variables à partir des demandes récentes.

Le modèle 18, image 2.1.15, a été validé en canary à 10 %, puis 50 %,
avant promotion à 100 % du trafic.

Avant tout usage réel :
- conserver des évaluations séparées et traçables sur validation et test ;
- valider le modèle sur des mesures industrielles représentatives ;
- collecter les pannes réellement observées après prédiction ;
- surveiller les pannes manquées et les coûts de maintenance ;
- examiner les vulnérabilités restantes et maintenir les dépendances ;
- conserver une validation humaine pour les décisions critiques.

## 12. Cadre réglementaire

La maintenance prédictive n'est pas automatiquement classée à haut risque.
La qualification dépend de l'usage réel, notamment d'une éventuelle fonction
de sécurité dans un produit réglementé.
Le démonstrateur ne prend aucune décision concernant des personnes.
L'analyse détaillée et les sources sont dans
[le rapport de conformité](../reports/compliance-ai-act.md).
