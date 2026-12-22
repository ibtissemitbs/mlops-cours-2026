"""Routes de consultation de l'état du modèle."""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException

from operations import ScoringUnavailableError, get_served_model

router = APIRouter(prefix="/operations", tags=["Exploitation"])


@router.get("/model")
def served_model():
    try:
        return get_served_model()
    except ScoringUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "unavailable",
                "message": str(exc),
                "checked_at": datetime.now(UTC).isoformat(),
            },
        ) from exc


@router.get("/links")
def monitoring_links():
    """Adresses des outils ; leur présence ne garantit pas leur disponibilité."""
    import os
    from urllib.parse import urlsplit

    tools = [
        (
            "Grafana",
            "Dashboards du service et du modèle",
            "GRAFANA_PUBLIC_URL",
            "http://localhost:3000",
        ),
        (
            "Prometheus",
            "Exploration des métriques",
            "PROMETHEUS_PUBLIC_URL",
            "http://localhost:9090",
        ),
        (
            "Phoenix",
            "Traces et appels au modèle de langage",
            "PHOENIX_PUBLIC_URL",
            "http://localhost:6006",
        ),
        (
            "MLflow",
            "Expériences et registre des modèles",
            "MLFLOW_PUBLIC_URL",
            "http://localhost:5000",
        ),
        (
            "Argo CD",
            "Déploiements et synchronisation Git",
            "ARGOCD_PUBLIC_URL",
            "https://localhost:8081",
        ),
    ]
    links = []
    for name, description, variable, default in tools:
        url = os.getenv(variable, default).strip()
        parsed = urlsplit(url)
        if (
            parsed.scheme in {"http", "https"}
            and parsed.hostname
            and not parsed.username
            and not parsed.password
        ):
            links.append({"name": name, "description": description, "url": url})
    return {"links": links}
