# ADR 0002 — Séparer promotion et déploiement

Statut : appliqué pour la démonstration locale du 29 au 30 décembre 2026. Décision documentée rétrospectivement par Ibtissem Moussa.

## Contexte

Un entraînement peut satisfaire la règle de promotion tout en reproduisant exactement les métriques publiées. Un changement d’image expose le service à une régression indépendante du score du modèle.

## Décision

Le pipeline enregistre un challenger et applique le contrôle de promotion dans MLflow. Pendant le test, le webhook est lancé avec CT_AUTO_RELEASE=0 et CT_AUTO_PROMOTE=0. La publication de l’image reste une opération distincte. L’API /metadata identifie la révision qui répond.

## Options étudiées

La publication immédiate réduit le délai de mise en service mais rend l’essai plus risqué. Une gestion entièrement manuelle perdrait la trace de la décision de promotion. Le découplage conserve la décision dans MLflow et permet une validation canary ultérieure.

## Conséquences et vérification

Le run Kubeflow 1fde93e7-fa0c-404f-b714-73e05a4e458d a promu V19. La requête KServe suivante a retourné V18, API 2.1.15. L’interface doit donc distinguer champion et version servie. Avant une publication, vérifier la correspondance entre l’image, le run et la version attendue.

Références : pipelines/ct_pipeline.py, pipelines/trigger_ct.py et reports/rapport-m7.md.
