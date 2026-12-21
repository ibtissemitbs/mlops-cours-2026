"""Envoie les traces LangChain vers Phoenix."""

import os

from openinference.instrumentation.langchain import LangChainInstrumentor
from phoenix.otel import register

PHOENIX_URL = os.getenv("PHOENIX_COLLECTOR_ENDPOINT", "http://localhost:6006").rstrip("/")

tracer_provider = register(
    project_name=os.getenv("PHOENIX_PROJECT_NAME", "rag-mlops"),
    endpoint=f"{PHOENIX_URL}/v1/traces",
    batch=True,
    verbose=False,
)

LangChainInstrumentor().instrument(tracer_provider=tracer_provider)
