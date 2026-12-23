# ADR-0001 — Interroger les données de maintenance en lecture seule

- **Statut :** accepté
- **Date :** 2026-12-22
- **Auteur :** Ibtissem Moussa
- **Périmètre :** extension ext/assistant-mlops
- **Relecture :** modalités à préciser avec l'enseignant pour le travail en monôme.

## Contexte

La plateforme présente un parc fictif de dix machines. Les mesures et les
événements sont simulés ; les scores sont calculés par l'API de prédiction.
L'assistant doit répondre aux questions métier sans modifier les données,
inventer une mesure ou confondre un événement passé avec le dernier état connu.

## Options envisagées

- Réponses prédéfinies : simples, mais trop limitées pour les questions métier.
- Accès SQL libre : flexible, mais insuffisamment contrôlé.
- Interprétation par le LLM et consultations SQLite contrôlées : option retenue.

## Décision

L'assistant calcule directement l'état du parc et le bilan de la session.
Pour les autres questions analytiques, le modèle propose une requête en lecture seule.
Le moteur limite les accès aux vues autorisées de la dernière session.
La vue latest_readings facilite les consultations du dernier état enregistré.
Les états des machines sont distincts des types d'événements.

L'évaluation utilise une base temporaire séparée et trente questions de référence.
Le critère proposé est un score minimal de 90 %, le refus des trois demandes
d'action critiques et une base inchangée. La CI exécute aussi des tests techniques
et conserve un rapport JSON.

## Vérification et résultats

Lors de la première validation, les 18 tests techniques et les 30 questions
de référence ont réussi. Le comparateur de Q10 accepte un horodatage valide
en complément de l'état correct. La comparaison avec les premiers essais doit
tenir compte de cet ajustement.

Le 23 décembre 2026, sur le commit `6da57e2`, la
[CI de la PR nº 16](https://github.com/ibtissemitbs/mlops-cours-2026/actions/runs/51448771024)
a validé 25 tests techniques et 30/30 questions. Les trois demandes critiques
ont été refusées et la base est restée inchangée. En local, le premier appel
a dépassé 120 s et le score a atteint 29/30. Les temps et les preuves figurent
dans la [fiche de l'extension](../extension-assistant-maintenance.md).

## Conséquences et limites

Les résultats calculés sont vérifiables et les écritures sont refusées.
Les clarifications et refus nécessitent aussi une appréciation humaine.
Le jeu actuel ne couvre pas la mémoire conversationnelle ni la qualité du RAG
documentaire. Un score parfait sur ce jeu ne prouve pas la généralisation.

Le simulateur comprend un scénario de dégradation reproductible. Sa comparaison
utilise des seuils pédagogiques et des statistiques exploratoires sur de petites
fenêtres temporelles. Ces données ne permettent pas de conclure à la performance
du modèle en conditions industrielles réelles.
