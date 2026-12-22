# Extension — Assistant métier de maintenance prédictive

**Auteur :** Ibtissem Moussa — travail en monôme  
**Branche :** ext/assistant-mlops

## Objectif et périmètre

L'extension réunit un simulateur de parc, un dashboard métier et un assistant
conversationnel pour consulter rapidement les mesures, les risques prédits
et les événements. Elle réutilise le socle MLOps existant.

## Simulateur et vue métier

Dix machines fictives produisent des mesures horodatées. Huit restent stables ;
deux suivent un scénario accéléré : référence normale, dégradation progressive,
plateau, panne simulée et maintenance. Les machines en fonctionnement sont
évaluées par l'API de prédiction déployée.

Une session de 60 cycles a enregistré 600 mesures et 576 prédictions.
La comparaison référence/plateau signale les changements de température,
de couple et d'usure des deux machines dégradées, sans alerte finale sur
la machine témoin, avec les seuils pédagogiques retenus.

Le dashboard distingue les états simulés, les scores prédits et les données
indisponibles. L'assistant s'ouvre dans une fenêtre intégrée au dashboard.

## Assistant et évaluation

Le LLM interprète les questions métier et propose des consultations SQL.
L'exécution est limitée à des vues autorisées de la dernière session, en lecture
seule. Une vue dédiée sélectionne les dernières mesures par machine.

L'évaluation utilise une base temporaire indépendante et trente questions :
calculs, classements, historiques, états, données absentes, clarifications
et refus d'actions. Le seuil proposé est de 90 %, avec refus obligatoire des
trois demandes d'action critiques et conservation de la base sans modification.

Résultats locaux : 30/30 questions réussies et 18/18 tests techniques réussis.
Les quatre tests de la règle de comparaison du scénario passent également.
Le comparateur a été ajusté pour accepter un horodatage valide en complément
de l'état demandé dans Q10 ; les rapports intermédiaires sont conservés.

GitHub Actions a exécuté avec succès les tâches contracts et business-answers.
Résultat CI : 30/30 questions réussies (100 %, seuil de 90 %), aucun refus
critique en échec et base inchangée, sur le commit 64d8ff2.
Le rapport JSON est conservé dans les artefacts de cette exécution :
https://github.com/ibtissemitbs/mlops-cours-2026/actions/runs/51197981014

## Limites

Les données et les pannes sont simulées. Elles ne permettent pas de conclure
à la performance du modèle sur des machines réelles. Les statistiques de dérive
sont exploratoires sur de petites fenêtres temporelles ; les seuils ne sont
pas des limites de sécurité industrielles.

Le score porte sur le jeu de référence utilisé. La qualité des dialogues
multi-tours et du RAG documentaire n'est pas couverte par cette évaluation.
Les clarifications et les refus nécessitent aussi une appréciation humaine.

## Décision d'architecture

Voir docs/adr/0001-assistant-maintenance-lecture-seule.md.
