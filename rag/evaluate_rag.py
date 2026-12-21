"""Évalue le RAG et sauvegarde les résultats après chaque question."""

import asyncio
import json
import math
import os

import pandas as pd
from ragas.embeddings.base import BaseRagasEmbedding
from ragas.metrics.collections import (
    AnswerRelevancy,
    ContextPrecision,
    ContextRecall,
    Faithfulness,
)

from config import JUDGE_MODEL, RAG_DIR, REPORTS_DIR, get_judge_llm
from rag import embeddings, qa


class RagasEmbeddings(BaseRagasEmbedding):
    def __init__(self, lc_embeddings):
        super().__init__()
        self.lc = lc_embeddings

    def embed_text(self, text, **kwargs):
        return self.lc.embed_query(text)

    async def aembed_text(self, text, **kwargs):
        return self.lc.embed_query(text)


FIELDS = {
    "faithfulness": ("user_input", "response", "retrieved_contexts"),
    "answer_relevancy": ("user_input", "response"),
    "context_precision": ("user_input", "reference", "retrieved_contexts"),
    "context_recall": ("user_input", "retrieved_contexts", "reference"),
}


def save_results(records):
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(records).to_csv(REPORTS_DIR / "ragas_results.csv", index=False)
    summary = {}
    coverage = {}
    for name in FIELDS:
        scores = [r[name] for r in records if r[name] is not None]
        summary[name] = round(sum(scores) / len(scores), 3) if scores else None
        coverage[name] = {"valid": len(scores), "total": len(records)}
    for filename, data in (
        ("ragas_summary.json", summary),
        ("ragas_coverage.json", coverage),
    ):
        (REPORTS_DIR / filename).write_text(
            json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
    return summary


async def main():
    golden = json.loads((RAG_DIR / "golden_set.json").read_text(encoding="utf-8"))
    limit = int(os.getenv("RAGAS_LIMIT", "0"))
    if limit < 0:
        raise ValueError("RAGAS_LIMIT doit être positif ou nul.")
    if limit:
        golden = golden[:limit]
    if not golden:
        raise ValueError("Le golden set est vide.")

    judge = get_judge_llm()
    metrics = {
        "faithfulness": Faithfulness(llm=judge),
        "answer_relevancy": AnswerRelevancy(
            llm=judge,
            embeddings=RagasEmbeddings(embeddings),
            strictness=1,
        ),
        "context_precision": ContextPrecision(llm=judge),
        "context_recall": ContextRecall(llm=judge),
    }
    print(f"Juge : {JUDGE_MODEL} — {len(golden)} questions", flush=True)
    records = []

    for i, item in enumerate(golden, start=1):
        print(f"\n[{i}/{len(golden)}] {item['question']}", flush=True)
        result = qa.invoke({"query": item["question"]})
        record = {
            "user_input": item["question"],
            "response": result["result"],
            "retrieved_contexts": [d.page_content for d in result["source_documents"]],
            "reference": item["ground_truth"],
        }
        for name, metric in metrics.items():
            print(f"  Calcul : {name}...", flush=True)
            try:
                score = await metric.ascore(**{key: record[key] for key in FIELDS[name]})
                value = float(score.value)
                if not math.isfinite(value):
                    raise ValueError("Score non fini.")
                record[name] = value
                print(f"  {name} : {value:.3f}", flush=True)
            except Exception as error:
                record[name] = None
                print(
                    f"  ÉCHEC {name} : {type(error).__name__}: {str(error)[:200]}",
                    flush=True,
                )
        records.append(record)
        summary = save_results(records)

    print("\nRÉSULTATS RAGAS :", summary, flush=True)
    print(f"Rapports sauvegardés dans {REPORTS_DIR}", flush=True)

    if any(r[name] is None for r in records for name in FIELDS):
        raise SystemExit("Évaluation incomplète : consulter les erreurs et la couverture.")

    threshold = os.getenv("RAGAS_MIN_FAITHFULNESS")
    if threshold and summary["faithfulness"] < float(threshold):
        raise SystemExit("Seuil de faithfulness non atteint.")


if __name__ == "__main__":
    asyncio.run(main())
