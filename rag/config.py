"""Configuration commune du RAG."""

import os
from pathlib import Path

RAG_DIR = Path(__file__).resolve().parent
REPO_ROOT = RAG_DIR.parent
REPORTS_DIR = RAG_DIR / "reports"

QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
QDRANT_PATH = os.getenv("QDRANT_PATH")
COLLECTION = os.getenv("QDRANT_COLLECTION", "mlops_course")
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")

LLM_BACKEND = os.getenv("LLM_BACKEND", "ollama")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3.5:4b")
JUDGE_MODEL = os.getenv("JUDGE_MODEL", LLM_MODEL)
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
VLLM_BASE_URL = os.getenv("VLLM_BASE_URL", "http://localhost:8000/v1")

NO_ANSWER = "Je n'ai pas cette information dans les documents du cours."


def qdrant_location():
    if QDRANT_PATH:
        return {"path": QDRANT_PATH}
    return {"url": QDRANT_URL}


def get_embeddings():
    from langchain_community.embeddings import FastEmbedEmbeddings

    return FastEmbedEmbeddings(model_name=EMBED_MODEL)


def get_llm(temperature=0.1):
    if LLM_BACKEND == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=LLM_MODEL,
            base_url=OLLAMA_BASE_URL,
            temperature=temperature,
            reasoning=False,
        )
    if LLM_BACKEND == "vllm":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            base_url=VLLM_BASE_URL,
            model=LLM_MODEL,
            api_key=os.getenv("VLLM_API_KEY", "not-needed"),
            temperature=temperature,
        )
    if LLM_BACKEND == "fake":
        from langchain_core.language_models.fake_chat_models import FakeListChatModel

        return FakeListChatModel(responses=[NO_ANSWER])
    raise ValueError(f"Backend inconnu : {LLM_BACKEND}")


def get_judge_llm():
    """Construit le juge Ragas via une API compatible OpenAI."""
    from openai import AsyncOpenAI
    from ragas.llms import llm_factory

    if LLM_BACKEND == "vllm":
        client = AsyncOpenAI(
            base_url=VLLM_BASE_URL,
            api_key=os.getenv("VLLM_API_KEY", "not-needed"),
            timeout=600,
        )
        return llm_factory(JUDGE_MODEL, provider="openai", client=client, max_tokens=2048)

    client = AsyncOpenAI(
        base_url=f"{OLLAMA_BASE_URL}/v1",
        api_key="ollama",
        timeout=600,
    )
    return llm_factory(
        JUDGE_MODEL,
        provider="openai",
        client=client,
        temperature=0,
        max_tokens=2048,
        reasoning_effort="none",
    )
