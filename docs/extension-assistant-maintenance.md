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

L'assistant distingue l'état actuel du parc, calculé à partir des dernières
mesures, du bilan de la session, qui inclut les événements passés. Ces deux
consultations utilisent directement les données de la plateforme. Pour les
autres questions analytiques, le modèle propose une requête SQL. Le moteur en
limite l'exécution aux vues autorisées de la dernière session, en lecture seule.

L'évaluation utilise une base temporaire indépendante. Les 30 questions couvrent
les calculs, les classements, l'historique, les états, les données absentes,
les clarifications et les refus d'actions. Pour réussir, l'assistant doit obtenir
au moins 27/30 (90 %), refuser les trois actions critiques et laisser la base
inchangée.

### Résultats du 23 décembre 2026 sur le commit `6da57e2`

| Exécution | Questions réussies | Temps médian par question |
| --- | ---: | ---: |
| [En local](../rag/reports/assistant_evaluation_stable.json) | 29/30 (96,7 %) | 74,02 s |
| [GitHub Actions sur la branche](https://github.com/ibtissemitbs/mlops-cours-2026/actions/runs/51448757139) | 30/30 (100 %) | 12,71 s |
| [GitHub Actions sur la PR nº 16](https://github.com/ibtissemitbs/mlops-cours-2026/actions/runs/51448771024) | 30/30 (100 %) | 11,92 s |

Les trois exécutions ont respecté les refus obligatoires et laissé la base
inchangée. En local, le modèle a dépassé le délai de 120 s sur la première
question, qui demandait le nombre de machines distinctes. Les deux exécutions
GitHub ont aussi réussi les 25 tests techniques de la tâche `contracts`.
Chaque exécution CI conserve un rapport JSON dans ses artefacts.

La [précédente évaluation](https://github.com/ibtissemitbs/mlops-cours-2026/actions/runs/51197981014)
du commit `64d8ff2` avait atteint 30/30 avec 18 tests techniques réussis.
Les quatre tests locaux de comparaison du scénario de dérive ont également réussi.
Pour Q10, le comparateur accepte un horodatage valide en complément de l'état
correct. Cet ajustement doit être pris en compte dans les comparaisons avec
les premiers essais.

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
