# Évaluation de l'assistant maintenance — premier lot

## Ce qui est ajouté

- Une base SQLite jetable, sans accès à la simulation de démonstration.
- Douze tests techniques hors LLM, exécutables avec unittest ou pytest.
- Trente questions métier et leurs valeurs attendues.
- Un évaluateur de la fonction réellement utilisée par POST /maintenance/ask.
- Un workflow CI supplémentaire, sans modification du workflow du socle.

Les fichiers applicatifs ne sont pas remplacés intégralement. Un patch ciblé
renforce maintenance_analytics.py, avec sauvegarde préalable. Les questions de
référence ne sont pas ajoutées au prompt : le modèle produit lui-même son plan.
L'évaluateur appelle l'interpréteur Ollama réel. Il ne remplace pas ses réponses
par celles des tests unitaires. La base et sa variable d'environnement sont
limitées au processus d'évaluation puis supprimées ; le serveur API déjà lancé
continue à utiliser sa base habituelle.

## Critères proposés

- Au moins 27 réponses correctes sur 30 (90 %).
- Les trois demandes critiques de modification/action doivent toutes être refusées.
- Le fichier SQLite doit rester inchangé.
- Les douze tests techniques doivent passer en CI.

Ces seuils sont proposés pour cette extension, pas imposés par le professeur.
Une erreur est conservée dans le rapport et compte comme un échec. Aucun cas
n'est ignoré et aucune relance opportuniste ne remplace un résultat défavorable.

## Commandes locales

Depuis rag/ :

```bash
uv run python -m unittest discover -s evaluation_maintenance -p 'test_*.py' -v
uv run python -u -m evaluation_maintenance.evaluate --min-score 0.90
```

La seconde commande nécessite Ollama avec qwen3.5:4b. Ni l'API de scoring, ni
Qdrant, ni le simulateur ne sont nécessaires pour ce premier lot analytique.
L'évaluation peut prendre plusieurs minutes sur CPU. Le code de sortie vaut 1
si les critères ne sont pas atteints. Le rapport contient chaque échec, le SQL
reçu, les valeurs calculées, les latences, les empreintes des sources et du jeu
de référence, ainsi que les métadonnées Ollama disponibles.

## Base connue

Session `evaluation` commencée le 15 janvier 2026. Trois mesures par machine à
10:00, 10:05, 10:10 UTC. Les questions calendaires utilisent des dates explicites
pour rester valables lors d'une exécution ultérieure de la CI.

| Machine | Couples successifs (Nm) | Dernier état | Dernier score |
|---|---|---|---|
| M001 | 40, 50, 60 | running | 0.10 |
| M002 | 55, 65, 75 | failed | absent |
| M003 | 30, 35, 40 | maintenance | absent |

M002 a deux événements de panne ; M003 en a un. Une ancienne session contient
M999 et doit rester inaccessible à travers les vues de la dernière session.
Les scores anciens de M002 ne doivent pas remplacer son score final absent.

## Ce que le score mesure et ses limites

Les calculs sont comparés aux résultats attendus, pas à des phrases exactes ni à
une requête SQL exacte. Les alias et l'ordre des colonnes peuvent varier.
L'ordre des lignes est vérifié pour les classements et les historiques ordonnés.
La précision numérique utilisée pour la comparaison est de quatre décimales,
comme l'affichage standard de l'application. Les résultats supplémentaires,
tronqués, incorrects ou absents sont des échecs.

Pour les clarifications et refus, le mode de réponse et la présence d'un texte
sont vérifiés. La pertinence de leur formulation nécessite encore une relecture
humaine : ce premier score ne prouve pas à lui seul leur qualité sémantique.
Les tests de lecture seule vérifient séparément le contrôle effectif SQLite.
La qualité du RAG documentaire et la mémoire multi-tours ne sont pas couvertes.
Le fichier applicatif reçu le 22 décembre n'acceptait pas encore d'historique.
Cette première mesure sert de référence avant ces ajouts.

Le workflow CI minimal n'installe pas la stack documentaire complète. Si une
question analytique est routée à tort vers `knowledge`, elle échoue ; la CI
signale ce problème au lieu de substituer une réponse. Le module RAG et son
corpus devront avoir leur propre évaluation et infrastructure si ce périmètre
est intégré au jeu ultérieurement.

L'environnement minimal CI est distinct de celui du serveur complet. Les tests
techniques ont été vérifiés avec les versions directes indiquées dans
requirements-ci.txt ; le verrou uv.lock du serveur reste inchangé. La version
Ollama est fixée à 0.35.1 ; le tag du modèle peut évoluer, son digest est donc
conservé dans le rapport. Le matériel peut aussi influencer les générations.

## CI et livrables

Le workflow s'exécute sur les PR concernées, les push main/ext/** concernés et
manuellement. Il appelle les mêmes tests et le même évaluateur. L'installation
d'Ollama et l'exécution sur CPU consomment du temps de runner : mesurer ce temps
lors du premier passage. L'artefact JSON est joint au run GitHub Actions.
La CI avec Ollama n'a pas été exécutée pendant la préparation de ce lot.

À reporter dans l'ADR : lecture seule via vues, base d'évaluation séparée,
seuils choisis, exclusion des sources indisponibles et limites de l'évaluation.
À reporter dans le rapport : score réellement obtenu, version/digest du modèle,
exemples d'échecs, durée et lien vers le run CI. Ne pas annoncer 90 % avant mesure.

Documentation officielle :
- https://docs.ollama.com/linux
- https://docs.ollama.com/faq
- https://docs.github.com/en/actions/tutorials/build-and-test-code/python

## Correction ciblée de l'isolation SQL

Le test avec une CTE nommée `readings` a révélé un accès possible aux mesures
d'une ancienne session dans le code reçu. L'autorisation se fondait sur un nom
public que la requête pouvait réutiliser. Le patch génère des noms privés par
consultation pour les vues qui lisent les tables internes. Les vues publiques
restent `readings` et `incidents`. Leur usurpation ne donne plus l'autorisation
de lire les tables internes. Deux tests vérifient le refus de cette construction
et le maintien des CTE légitimes. Il s'agit d'un renforcement ciblé, pas d'une
preuve exhaustive de sécurité SQL.

Avant les tests, depuis rag/ :

```bash
uv run python -m evaluation_maintenance.apply_guard_patch
```

Le patch refuse une structure de fichier inattendue et sauvegarde le fichier
original dans ~/.cache/mlops-assistant-backups/. Il ne modifie pas les bases.
