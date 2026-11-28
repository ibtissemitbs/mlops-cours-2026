"""API FastAPI de maintenance prédictive avec un modèle ONNX."""

import bisect
import json
import logging
import os
import sys
from pathlib import Path
from typing import Annotated, Any

import numpy as np
import onnxruntime as ort
from fastapi import FastAPI, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    GC_COLLECTOR,
    PLATFORM_COLLECTOR,
    PROCESS_COLLECTOR,
    CollectorRegistry,
    Counter,
    Histogram,
    Info,
    disable_created_metrics,
    generate_latest,
)
from pydantic import BaseModel, ConfigDict, Field, create_model

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.dataset_config import load_config  # noqa: E402

API_VERSION = os.getenv("APP_VERSION", "1.0.0")
MAX_BATCH = int(os.getenv("MAX_BATCH", "1000"))

MODEL_PATH = Path(
    os.getenv(
        "MODEL_PATH",
        str(ROOT / "packaging/model/model.onnx"),
    )
)

cfg = load_config(os.getenv("DATASET_CONFIG", str(ROOT / "dataset.yaml")))

metadata = json.loads(MODEL_PATH.with_name("metadata.json").read_text(encoding="utf-8"))

THRESHOLD = float(os.getenv("DECISION_THRESHOLD", str(metadata["threshold"])))
MODEL_VERSION = str(metadata["model_version"])

session = ort.InferenceSession(
    str(MODEL_PATH),
    providers=["CPUExecutionProvider"],
)

# Même ordre que pendant l'export et la vérification ONNX.
columns = [*cfg.numeric, *cfg.categorical]
onnx_inputs = session.get_inputs()

if len(columns) != len(onnx_inputs):
    raise ValueError("Le nombre d'entrées ONNX ne correspond pas au contrat.")

input_names = {
    column: onnx_input.name for column, onnx_input in zip(columns, onnx_inputs, strict=True)
}

# Schéma construit à partir de dataset.yaml.
Numeric = Annotated[
    float | None,
    Field(strict=True, allow_inf_nan=False),
]
Categorical = Annotated[
    str | None,
    Field(strict=True, min_length=1),
]

Instance = create_model(
    "Instance",
    __config__=ConfigDict(extra="forbid"),
    **{column: (Numeric, ...) for column in cfg.numeric},
    **{column: (Categorical, ...) for column in cfg.categorical},
)


class PredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instances: list[Instance] = Field(
        ...,
        min_length=1,
        max_length=MAX_BATCH,
    )


class Prediction(BaseModel):
    probability: float
    prediction: int


class PredictResponse(BaseModel):
    model_version: str
    positive_class: str
    threshold: float
    predictions: list[Prediction]


app = FastAPI(
    title=f"Scoring API — {cfg.name}",
    version=API_VERSION,
)


# --- Métriques Prometheus — Lab 7 ---
disable_created_metrics()
REGISTRY = CollectorRegistry()

for collector in (PROCESS_COLLECTOR, PLATFORM_COLLECTOR, GC_COLLECTOR):
    REGISTRY.register(collector)

MODEL_NAME = str(metadata.get("model_name", "scoring-model"))

HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Requêtes HTTP par méthode, route et code de réponse",
    ["method", "handler", "code"],
    registry=REGISTRY,
)

PREDICTIONS = Counter(
    "ml_predictions_total",
    "Décisions du modèle : 1 indique la classe positive de dataset.yaml",
    ["model", "version", "outcome"],
    registry=REGISTRY,
)

LATENCY = Histogram(
    "ml_inference_latency_seconds",
    "Durée de traitement de /predict, validation exclue",
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5],
    registry=REGISTRY,
)

SCORES = Histogram(
    "ml_prediction_score",
    "Distribution des probabilités de la classe positive",
    buckets=[round(0.05 * i, 2) for i in range(1, 20)],
    registry=REGISTRY,
)

MODEL_INFO = Info(
    "ml_model",
    "Modèle servi par cette instance",
    registry=REGISTRY,
)
MODEL_INFO.info(
    {
        "model": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "api_version": API_VERSION,
        "threshold": f"{THRESHOLD:.4f}",
    }
)


@app.middleware("http")
async def count_requests(request: Request, call_next):
    code = 500
    try:
        response = await call_next(request)
        code = response.status_code
        return response
    finally:
        route = request.scope.get("route")
        handler = getattr(route, "path", "other")
        HTTP_REQUESTS.labels(request.method, handler, str(code)).inc()


@app.get("/metrics", include_in_schema=False)
def metrics():
    return Response(
        generate_latest(REGISTRY),
        headers={"Content-Type": CONTENT_TYPE_LATEST},
    )


def score(rows: list[dict[str, Any]]) -> np.ndarray:
    """Calcule la probabilité de panne pour chaque machine."""
    inputs = {}

    for column in cfg.numeric:
        values = [np.nan if row[column] is None else row[column] for row in rows]
        inputs[input_names[column]] = np.asarray(values, dtype=np.float64).reshape(-1, 1)

    for column in cfg.categorical:
        values = ["" if row[column] is None else row[column] for row in rows]
        inputs[input_names[column]] = np.asarray(values, dtype=object).reshape(-1, 1)

    outputs = session.run(None, inputs)
    return np.asarray(outputs[1])[:, 1]


@app.get("/health")
def health():
    return {
        "status": "ok",
        "model_loaded": True,
    }


@app.get("/metadata")
def get_metadata():
    model_keys = (
        "model_name",
        "model_alias",
        "model_version",
        "run_id",
        "onnx_sha256",
        "exported_at",
    )

    return {
        "api_version": API_VERSION,
        "dataset": cfg.name,
        "target": cfg.target,
        "positive_class": str(cfg.positive_class),
        "threshold": THRESHOLD,
        "features": {
            "numeric": cfg.numeric,
            "categorical": cfg.categorical,
        },
        "model": {key: metadata.get(key) for key in model_keys},
    }


@app.get("/version")
def get_version():
    return {"version": API_VERSION, "model_version": MODEL_VERSION}


# Suivi des groupes configurés et présents dans les variables du modèle.
GROUP_PREDICTIONS = Counter(
    "ml_predictions_by_group_total",
    "Décisions par groupe configuré dans dataset.yaml",
    ["attribute", "group", "outcome"],
    registry=REGISTRY,
)

SENSITIVE = [
    attribute
    for attribute in cfg.sensitive
    if attribute.column in cfg.features
]
MAX_GROUPS = int(os.getenv("MAX_GROUPS_PER_ATTRIBUTE", "20"))
_known_groups: dict[str, set[str]] = {
    attribute.column: set() for attribute in SENSITIVE
}


def group_of(attribute, value: Any) -> str:
    """Associe une valeur à son groupe, avec un nombre de groupes limité."""
    if value is None:
        return "missing"

    if attribute.bins is None:
        group = str(value)
    else:
        index = bisect.bisect_right(attribute.bins, value) - 1
        if not 0 <= index < len(attribute.bins) - 1:
            return "missing"

        if attribute.labels:
            group = attribute.labels[index]
        else:
            group = (
                f"[{attribute.bins[index]}, "
                f"{attribute.bins[index + 1]})"
            )

    known = _known_groups[attribute.column]
    if group not in known and len(known) >= MAX_GROUPS:
        return "other"

    known.add(group)
    return group


# Journal JSON des prédictions, utilisé par Loki et le job de dérive.
LOG_PREDICTIONS = os.getenv("LOG_PREDICTIONS", "true").lower() in (
    "1", "true", "yes"
)

prediction_log = logging.getLogger("scoring.predictions")
if not prediction_log.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    prediction_log.addHandler(handler)

prediction_log.setLevel(logging.INFO)
prediction_log.propagate = False


def observe(
    rows: list[dict[str, Any]],
    probabilities: np.ndarray,
    decisions: list[int],
) -> None:
    """Enregistre les décisions, les scores et les événements de prédiction."""
    for outcome in (0, 1):
        count = decisions.count(outcome)
        if count:
            PREDICTIONS.labels(
                MODEL_NAME, MODEL_VERSION, str(outcome)
            ).inc(count)

    for probability in probabilities:
        SCORES.observe(float(probability))

    for attribute in SENSITIVE:
        for row, decision in zip(rows, decisions, strict=True):
            GROUP_PREDICTIONS.labels(
                attribute.column,
                group_of(attribute, row[attribute.column]),
                str(decision),
            ).inc()

    if LOG_PREDICTIONS:
        for row, probability, decision in zip(
            rows, probabilities, decisions, strict=True
        ):
            prediction_log.info(
                json.dumps(
                    {
                        "event": "prediction",
                        "model_version": MODEL_VERSION,
                        "api_version": API_VERSION,
                        "probability": round(float(probability), 6),
                        "prediction": decision,
                        "features": row,
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )


@app.post("/predict", response_model=PredictResponse)
def predict(request: PredictRequest):
    with LATENCY.time():
        rows = [instance.model_dump() for instance in request.instances]
        probabilities = score(rows)
        decisions = [
            int(probability >= THRESHOLD)
            for probability in probabilities
        ]
        observe(rows, probabilities, decisions)

        return PredictResponse(
            model_version=MODEL_VERSION,
            positive_class=str(cfg.positive_class),
            threshold=THRESHOLD,
            predictions=[
                Prediction(
                    probability=float(probability),
                    prediction=decision,
                )
                for probability, decision in zip(
                    probabilities, decisions, strict=True
                )
            ],
        )
