# ADR 0003 — Relais local pour la dérive

Statut : appliqué pour la démonstration WSL du 29 décembre 2026. Décision documentée rétrospectivement par Ibtissem Moussa.

## Contexte

Evidently tourne dans Kubernetes toutes les quinze minutes. Le webhook authentifié écoute sur la boucle locale WSL. L’adresse 127.0.0.1 dans le pod désigne le pod lui-même. La publication des métriques fonctionnait alors que l’historique du webhook restait vide.

## Décision

Le relais lit Prometheus depuis WSL. Il vérifie la date de publication, les six variables et la cohérence du ratio. Une lecture simple n’émet aucune requête d’entraînement. Le mode explicite --send-once transmet un événement au webhook local au-dessus du seuil configuré, y compris à égalité. Le jeton reste dans l’environnement.

## Options étudiées

Un service Kubernetes dédié simplifierait une exploitation continue mais demanderait une gestion des accès et du réseau. Exposer le port local élargirait inutilement les accès pour cette démonstration. Le relais réutilise les transferts de ports existants.

## Conséquences et vérification

La mesure utilisée portait sur 5 000 requêtes avec quatre variables en dérive. La soumission exige une action humaine. Le relais bloque les mesures de plus de vingt minutes et espace ses demandes de trente minutes. Une tentative incertaine doit être vérifiée dans /runs avant toute relance.

Sans lot étiqueté récent, l’apprentissage réutilise les données sources. Ce test vérifie la chaîne technique et ne démontre aucune adaptation au terrain.

Références : RotorWatch_relais.py et monitoring/evidently-job/calc_drift.py.
