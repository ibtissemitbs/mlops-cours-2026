# Interprétation des informations de la plateforme

Les machines M001 à M010 sont fictives. Le simulateur leur attribue
des mesures horodatées et des états : fonctionnement, panne ou maintenance.

Les événements de panne sont imposés par le scénario du simulateur.
Ils sont enregistrés séparément des prédictions du modèle.
Le simulateur actuel ne reproduit pas exactement les mécanismes de génération AI4I.

L'API de scoring calcule un score de classe positive à partir de six variables.
Le seuil accompagne chaque prédiction. Un score supérieur ou égal au seuil
produit une décision positive. Ce score n'est pas une certitude de panne
et ne fournit pas de délai avant défaillance.

Les machines en panne simulée ou en maintenance ne reçoivent pas de nouvelle
prédiction dans le simulateur actuel. Une valeur absente n'est pas un score nul.

Le classement des risques compare les scores disponibles. Il faut vérifier
leur date, leur version de modèle et leur seuil.

Une température exprimée en kelvins se convertit en degrés Celsius
en soustrayant 273,15.

Une explication SHAP décrit les contributions des variables à une prédiction.
Elle ne démontre pas une causalité physique. Les explications SHAP individuelles
ne sont pas encore raccordées à cet assistant.

Pour connaître l'état actuel d'une machine ou calculer des statistiques,
consulter la base. La documentation ne contient pas l'état actuel du parc.
