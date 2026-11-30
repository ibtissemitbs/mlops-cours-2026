# Comparaison des images — Lab 8

| Image | HIGH Debian | HIGH Python | CRITICAL |
|---|---:|---:|---:|
| scoring-api:2.1.15 | 54 | 0 | 0 |
| scoring-api:distroless | 21 | 1 | 0 |

L’image durcie démarre et /health confirme que le modèle est chargé.

Trivy signale setuptools 70.3.0 sans chemin de fichier et avertit que
les SBOM tiers peuvent entraîner des détections inexactes.

L’inspection du système de fichiers trouve setuptools 84.2.1 dans
/usr/lib/python3/dist-packages et /usr/share/python-wheels.
Le paquet n’est pas visible dans l’environnement Python actif de l’API.

L’alerte setuptools est donc potentiellement liée à un inventaire
obsolète ; elle reste à confirmer. Les rapports bruts sont conservés.
Les 21 alertes HIGH Debian restent à examiner.
