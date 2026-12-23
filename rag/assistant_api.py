"""Assistant documentaire et consultation du modèle servi."""

import time

from fastapi import APIRouter
from pydantic import BaseModel, Field

from guardrails import check_injection, normalize, safe_query
from operations_api import served_model

router = APIRouter(prefix="/assistant", tags=["Assistant"])


class AssistantQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


def concerns_served_model(question: str) -> bool:
    text = normalize(question)
    subject = any(word in text for word in ("modele", "version", "model"))
    current = any(
        word in text
        for word in ("deploye", "deploiement", "production", "actuel", "servi", "utilise")
    )
    explanatory = any(
        word in text for word in ("comment", "pourquoi", "procedure", "historique", "hier")
    )
    return subject and current and not explanatory


@router.post("/ask")
def ask_assistant(body: AssistantQuestion):
    start = time.perf_counter()
    suspicious, reason = check_injection(body.question)
    if suspicious:
        return {
            "answer": f"[BLOCKED] {reason}",
            "blocked": True,
            "mode": "blocked",
            "sources": [],
            "latency_s": round(time.perf_counter() - start, 2),
        }

    if concerns_served_model(body.question):
        data = served_model()
        answer = (
            f"La révision consultée sert le modèle {data['model_name']} "
            f"version {data['model_version']}, avec l'API {data['api_version']}. "
            f"Le dataset est {data['dataset']}. "
            f"Le seuil de décision est {data['threshold']}. "
            f"Vérification effectuée le {data['checked_at']}. "
            "Pendant un canary, d'autres révisions peuvent aussi servir du trafic."
        )
        return {
            "answer": answer,
            "blocked": False,
            "mode": "live",
            "sources": [data["source"]],
            "evidence": data,
            "latency_s": round(time.perf_counter() - start, 2),
        }

    from rag import describe_source

    result = safe_query(body.question)
    return {
        "answer": result["result"],
        "blocked": result["blocked"],
        "mode": "blocked" if result["blocked"] else "documentation",
        "sources": [describe_source(doc) for doc in result["source_documents"]],
        "latency_s": round(time.perf_counter() - start, 2),
    }
