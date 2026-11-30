# Audit de gouvernance — AI Act et RGPD — scoring-model v18

Auteur : Ibtissem Moussa
Date : 30 novembre 2026
Système : API de maintenance prédictive AI4I, InferenceService scoring-model,
namespace scoring, cluster pédagogique local.

Ce document évalue les preuves et les écarts du démonstrateur.
Il ne constitue pas une certification de conformité.

## 1. Classification du risque et applicabilité

### Démonstrateur pédagogique

Le système traite des mesures synthétiques de machines et ne commande
aucun équipement réel. Aucun usage de l’annexe III ni rôle de composant
de sécurité réglementé n’est établi dans ce périmètre.

L’AI Act prévoit une exclusion pour certaines activités de recherche,
test et développement avant mise sur le marché ou mise en service
(article 2(8)), sans inclure les essais en conditions réelles.
Le caractère pédagogique ne suffit pas, à lui seul, à justifier une exclusion.

Le champ territorial doit également être examiné avant toute utilisation
dans l’Union européenne ou de résultats utilisés dans l’Union (article 2).

### Usage industriel réel

La maintenance prédictive n’est pas automatiquement un usage à haut risque.
Une intégration comme composant de sécurité d’un produit relevant de
l’annexe I, soumis à une évaluation de conformité par un tiers, peut
entraîner cette qualification selon l’article 6(1).
L’usage exact et la réglementation du produit restent à déterminer.

### Échéances

Selon le calendrier publié par la Commission et consulté à la date du rapport :
- interdictions et maîtrise de l’IA : application depuis le 2 février 2025 ;
- dispositions générales applicables depuis le 2 août 2026, avec exceptions ;
- systèmes à haut risque de l’annexe III : 2 décembre 2027 ;
- systèmes à haut risque intégrés aux produits réglementés : 2 août 2028.

Ces échéances doivent être revérifiées lors d’une mise en service réelle.

### RGPD

Le RGPD est applicable depuis le 25 mai 2018 lorsqu’un traitement entre
dans son champ. Les mesures AI4I examinées sont synthétiques et ne
décrivent pas de personnes identifiables.

L’article 22 concerne certaines décisions exclusivement automatisées
produisant des effets juridiques ou comparables sur une personne.
La prédiction pédagogique d’une panne de machine ne correspond pas
à cette situation.

Les comptes utilisateurs, adresses IP et journaux d’exploitation peuvent
néanmoins contenir des données personnelles : l’absence d’attributs
sensibles dans dataset.yaml ne dispense pas d’examiner ces traitements.

## 2. Checklist AI Act

Les articles ci-dessous servent de grille de préparation.
Leur respect intégral n’est pas démontré par les seuls outils du lab.

| Exigence pour un système à haut risque | Réponse du projet | Preuve et limite |
|---|---|---|
| Gestion des risques — art. 9 | Coût pédagogique FN=5, FP=1 ; analyse des erreurs | model_card_metrics.json ; analyse des dangers industriels absente |
| Gouvernance des données — art. 10 | Contrat de données, séparation entraînement/validation/test | dataset.yaml ; données synthétiques, représentativité réelle non établie |
| Documentation — art. 11 | Model Card et rapports versionnés | model-card/model-card.md ; dossier réglementaire complet non constitué |
| Journalisation — art. 12 | Logs de prédiction et versions via Alloy/Loki | Lab 7 ; archivage réglementaire non démontré |
| Transparence — art. 13 | Explications SHAP globales et locales | shap_importance.json et explanations_local.md ; notice d’usage à formaliser |
| Contrôle humain — art. 14 | Recommandation de validation humaine | Model Card ; procédure opérationnelle non testée |
| Exactitude, robustesse et cybersécurité — art. 15 | Évaluation, canary, scans, RBAC et ESO | Rapports techniques ; vulnérabilités et validations industrielles restantes |

## 3. Preuves produites

- reports/evaluation_comparison.json : validation et test distincts ;
  ROC AUC test 0.9638, rappel 79.41 %, précision 62.07 %.
- reports/model_card_metrics.json : 54 pannes détectées, 14 manquées,
  33 fausses alertes ; coût pédagogique total 103.
- reports/fairness_baseline.json et fairness_mitigated.json :
  non-applicabilité justifiée de l’équité entre groupes humains.
- reports/shap_importance.json : classement des variables sur 300 observations.
- reports/shap_summary_bar.png et shap_beeswarm.png : graphiques globaux.
- reports/explanations_local.md et shap_waterfall_*.png :
  trois explications de demandes à forte probabilité de panne.
- reports/trivy_*.txt : scans de l’image initiale et de l’image durcie.
- reports/trivy-comparison.md : réduction observée et incohérence setuptools.
- reports/modelscan_pickle.txt : instruction dangereuse de démonstration détectée.
- reports/modelscan_onnx.txt : format ONNX ignoré par ModelScan.
- reports/modelscan_skops.txt : types examinés par rapport à la liste de confiance.
- packaging/Dockerfile.distroless : construction locale d’une image minimale non-root.
- k8s/rbac-scoring.yaml : identité dédiée et accès limité à un secret nommé.
- k8s/overlays/prod/kustomization.yaml : utilisation de cette identité préparée dans Git.
- k8s/mlflow-creds-source.yaml : synchronisation du secret S3 par ESO.
- model-card/model-card.md : description du modèle, des performances et des limites.

Les permissions ont été vérifiées : création de pods interdite, liste
des secrets interdite, lecture du secret autorisée seulement dans scoring.
ESO a atteint SecretSynced et le secret cible a été créé.

À ce stade, la configuration du ServiceAccount de production reste sur
la branche du lab. L’image durcie a été testée localement ; son déploiement
en production n’est pas démontré.

## 4. Écarts et limites identifiés

- Les données synthétiques ne prouvent pas la généralisation industrielle.
- Le test contient seulement 68 pannes ; aucun intervalle de confiance
  n’a été produit.
- Quatorze pannes sont manquées au seuil retenu.
- Les coûts sont pédagogiques et ne reposent pas sur des coûts réels mesurés.
- Aucun attribut personnel sensible n’est déclaré : aucune conclusion
  générale de non-discrimination ne peut en être déduite.
- SHAP décrit le modèle sans démontrer de causalité physique.
- Le scan durci signale encore 21 alertes HIGH Debian et une alerte Python
  potentiellement liée à un inventaire obsolète ; aucune absence totale
  de vulnérabilités n’est revendiquée.
- Le coffre utilisé par ESO est un secret Kubernetes dans storage,
  pas un coffre externe indépendant.
- Le contrôle humain, la gestion des incidents, les durées de conservation,
  les responsabilités et une éventuelle procédure de conformité industrielle
  restent à formaliser.

## 5. Recommandations avant un usage réel

1. Définir l’usage, les opérateurs, le territoire et le rôle de sécurité
   du système pour confirmer la classification applicable.
2. Évaluer sur des données réelles représentatives, avec validation
   temporelle, intervalles de confiance et suivi des pannes observées.
3. Établir une analyse des dangers et des coûts métier avec les responsables
   de maintenance et de sécurité.
4. Formaliser la supervision humaine, le traitement des alertes et le repli
   en cas d’indisponibilité ou de dérive.
5. Examiner les vulnérabilités restantes et l’incohérence SBOM ; conserver
   des versions et empreintes traçables.
6. Utiliser un coffre adapté à l’exploitation, organiser la rotation des clés
   et contrôler les accès.
7. Définir la conservation et la protection des journaux, ainsi que les
   traitements de données personnelles éventuels.
8. Constituer le dossier et les procédures exigés si l’usage est qualifié
   de haut risque.

## Sources

Consultées le 30 novembre 2026 :

- [AI Act — règlement et versions consolidées, EUR-Lex](https://eur-lex.europa.eu/eli/reg/2024/1689)
- [Calendrier d’application — Commission européenne](https://digital-strategy.ec.europa.eu/en/policies/regulatory-framework-ai)
- [Entrée en vigueur de l’AI Omnibus — Commission européenne](https://digital-strategy.ec.europa.eu/en/news/ai-omnibus-enters-force)
- [RGPD — règlement 2016/679, notamment article 22](https://eur-lex.europa.eu/eli/reg/2016/679)
