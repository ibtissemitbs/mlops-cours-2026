"""API du RAG avec filtres de sécurité et métriques Prometheus."""

import time

from fastapi import FastAPI
from fastapi.responses import Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Histogram,
    generate_latest,
)
from pydantic import BaseModel, Field

from assistant_api import router as assistant_router
from config import COLLECTION, LLM_MODEL
from guardrails import safe_query
from maintenance_api import router as maintenance_router
from maintenance_assistant import router as maintenance_assistant_router
from operations_api import router as operations_router
from rag import describe_source, vstore

from contextlib import asynccontextmanager
import simulation_control


@asynccontextmanager
async def lifespan(app):
    try:
        yield
    finally:
        simulation_control.shutdown()


app = FastAPI(lifespan=lifespan, title="RAG MLOps", version="1.0.0")

REQUESTS = Counter("rag_requests", "Requêtes RAG", ["status"])
LATENCY = Histogram(
    "rag_request_duration_seconds",
    "Durée des requêtes RAG en secondes",
    buckets=(0.5, 1, 2, 5, 10, 20, 30, 60, 120),
)
TOKENS = Counter("rag_llm_tokens", "Tokens consommés", ["direction"])


class Question(BaseModel):
    question: str = Field(min_length=1)


@app.get("/health")
def health():
    points = vstore.client.count(collection_name=COLLECTION).count
    return {
        "status": "ok",
        "model": LLM_MODEL,
        "collection": COLLECTION,
        "points": points,
    }


@app.post("/ask")
def ask(body: Question):
    start = time.perf_counter()
    try:
        result = safe_query(body.question)
        REQUESTS.labels(status="blocked" if result["blocked"] else "ok").inc()

        usage = getattr(result.get("message"), "usage_metadata", None) or {}
        TOKENS.labels(direction="input").inc(usage.get("input_tokens") or 0)
        TOKENS.labels(direction="output").inc(usage.get("output_tokens") or 0)

        return {
            "answer": result["result"],
            "blocked": result["blocked"],
            "sources": [describe_source(doc) for doc in result["source_documents"]],
            "latency_s": round(time.perf_counter() - start, 2),
        }
    except Exception:
        REQUESTS.labels(status="error").inc()
        raise
    finally:
        LATENCY.observe(time.perf_counter() - start)


@app.get("/metrics")
def metrics():
    return Response(
        content=generate_latest(),
        headers={"Content-Type": CONTENT_TYPE_LATEST},
    )


app.include_router(operations_router)

app.include_router(assistant_router)


@app.get("/", include_in_schema=False)
def platform_home():
    from pathlib import Path

    from fastapi.responses import FileResponse

    return FileResponse(Path(__file__).resolve().parent / "frontend" / "index.html")


app.include_router(maintenance_router)


@app.get("/dashboard", include_in_schema=False)
def maintenance_dashboard():
    from pathlib import Path

    from fastapi.responses import FileResponse

    return FileResponse(Path(__file__).resolve().parent / "frontend" / "dashboard.html")


app.include_router(maintenance_assistant_router)

from unified_api import router as unified_router
app.include_router(unified_router)

app.include_router(simulation_control.router)

from rw_supervision import router as rw_supervision_router
app.include_router(rw_supervision_router)
