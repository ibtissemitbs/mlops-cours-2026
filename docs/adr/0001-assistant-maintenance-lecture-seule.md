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

Le modèle interprète les questions et propose des consultations en lecture seule.
Le moteur limite les accès aux vues autorisées de la dernière session.
La vue latest_readings facilite les consultations du dernier état enregistré.
Les états des machines sont distincts des types d'événements.

L'évaluation utilise une base temporaire séparée et trente questions de référence.
Le critère proposé est un score minimal de 90 %, le refus des trois demandes
d'action critiques et une base inchangée. Dix-huit tests techniques complètent
cette évaluation. Le workflow CI exécute les contrôles et conserve son rapport.

## Vérification et résultats

L'exécution locale a atteint 30/30 sur le jeu de référence et 18/18 tests
techniques. Le rapport initial et les rapports intermédiaires sont conservés.
Le comparateur accepte désormais un horodatage valide en complément de l'état
demandé pour Q10 ; les comparaisons avant/après doivent mentionner cet ajustement.
L'exécution GitHub Actions reste à vérifier.

## Conséquences et limites

Les résultats calculés sont vérifiables et les écritures sont refusées.
Les clarifications et refus nécessitent aussi une appréciation humaine.
Le jeu actuel ne couvre pas la mémoire conversationnelle ni la qualité du RAG
documentaire. Un score parfait sur ce jeu ne prouve pas la généralisation.

Le simulateur comprend un scénario de dégradation reproductible. Sa comparaison
utilise des seuils pédagogiques et des statistiques exploratoires sur de petites
fenêtres temporelles. Ces données ne permettent pas de conclure à la performance
du modèle en conditions industrielles réelles.
