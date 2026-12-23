# Comprendre les défaillances dans AI4I

Source : UCI Machine Learning Repository, AI4I 2020.
Référence : https://doi.org/10.24432/C5HS5C
Licence : CC BY 4.0.

AI4I contient 10 000 observations synthétiques de maintenance.
Ses variables comprennent les températures de l'air et du processus en kelvins,
la vitesse en rpm, le couple en Nm, l'usure en minutes et le type L, M ou H.

La documentation décrit cinq mécanismes simulés :
- usure de l'outil, avec remplacement ou défaillance dans une plage de 200 à 240 minutes ;
- dissipation thermique insuffisante lorsque l'écart processus-air est inférieur
  à 8,6 K et la vitesse inférieure à 1380 rpm ;
- puissance mécanique hors de la plage de 3500 à 9000 W ;
- surcharge lorsque le produit usure × couple dépasse 11000 minNm pour L,
  12000 pour M ou 13000 pour H ;
- défaillances aléatoires indépendantes des paramètres.

La puissance mécanique se calcule par couple × vitesse angulaire ;
la vitesse angulaire en rad/s vaut rpm × 2π / 60.

Ces mécanismes décrivent la génération du dataset synthétique.
Ils ne prouvent pas la cause d'une panne particulière et ne remplacent
pas les limites du constructeur d'un équipement réel.
