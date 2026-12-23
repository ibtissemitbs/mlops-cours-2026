"""Consultation en lecture seule du modèle servi."""

import json
import os
from datetime import UTC, datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ScoringUnavailableError(Exception):
    """Le service ne fournit pas de métadonnées exploitables."""


def get_served_model() -> dict:
    base_url = os.getenv("SCORING_API_URL", "http://localhost:30080").rstrip("/")
    host = os.getenv("SCORING_API_HOST", "scoring-model-predictor.scoring.example.com")
    endpoint = f"{base_url}/metadata"
    headers = {"Accept": "application/json"}
    if host:
        headers["Host"] = host

    request = Request(endpoint, headers=headers, method="GET")

    try:
        with urlopen(request, timeout=15) as response:
            metadata = json.load(response)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        raise ScoringUnavailableError(
            "Impossible de consulter les métadonnées du service de scoring."
        ) from exc

    if not isinstance(metadata, dict):
        raise ScoringUnavailableError("Format des métadonnées inattendu.")

    model = metadata.get("model")
    if not isinstance(model, dict):
        raise ScoringUnavailableError("Informations du modèle absentes.")

    required = {
        "api_version": metadata.get("api_version"),
        "model_name": model.get("model_name"),
        "model_version": model.get("model_version"),
        "dataset": metadata.get("dataset"),
    }
    if any(value is None or value == "" for value in required.values()):
        raise ScoringUnavailableError("Métadonnées du modèle incomplètes.")

    return {
        "status": "ok",
        "checked_at": datetime.now(UTC).isoformat(),
        "source": {
            "endpoint": endpoint,
            "host": host or None,
            "method": "GET",
        },
        **required,
        "target": metadata.get("target"),
        "threshold": metadata.get("threshold"),
        "run_id": model.get("run_id"),
        "exported_at": model.get("exported_at"),
        "scope": (
            "Métadonnées de la révision ayant répondu à cette requête. "
            "Pendant un canary, plusieurs révisions peuvent servir du trafic."
        ),
    }


if __name__ == "__main__":
    try:
        result = get_served_model()
    except ScoringUnavailableError as exc:
        raise SystemExit(str(exc)) from exc
    print(json.dumps(result, indent=2, ensure_ascii=False))
