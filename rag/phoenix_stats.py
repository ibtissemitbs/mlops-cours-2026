"""Exporte les mesures des traces Phoenix."""

import json
import os

from phoenix.client import Client

from config import REPORTS_DIR


def main():
    project = os.getenv("PHOENIX_PROJECT_NAME", "rag-mlops")
    client = Client(base_url=os.getenv("PHOENIX_COLLECTOR_ENDPOINT", "http://localhost:6006"))
    spans = client.spans.get_spans_dataframe(project_identifier=project, limit=10_000)
    if spans.empty:
        raise SystemExit("Aucune trace trouvée dans Phoenix.")

    llm = spans[spans["span_kind"] == "LLM"]

    def token_total(column):
        if column not in llm or llm[column].notna().sum() == 0:
            return None
        return int(llm[column].fillna(0).sum())

    tokens_in = token_total("attributes.llm.token_count.prompt")
    tokens_out = token_total("attributes.llm.token_count.completion")

    langchain_ids = set(spans.index[spans["span_kind"] != "UNKNOWN"])
    roots = spans[(spans["span_kind"] == "CHAIN") & ~spans["parent_id"].isin(langchain_ids)]
    latency = (roots["end_time"] - roots["start_time"]).dt.total_seconds()

    # Hypothèse pédagogique, pas une facture ni un tarif fournisseur vérifié.
    price_in = float(os.getenv("PRICE_IN_PER_MILLION", "0.15"))
    price_out = float(os.getenv("PRICE_OUT_PER_MILLION", "0.60"))
    equivalent = None
    if tokens_in is not None and tokens_out is not None:
        equivalent = round((tokens_in * price_in + tokens_out * price_out) / 1_000_000, 6)

    stats = {
        "project": project,
        "rag_requests": len(roots),
        "llm_calls": len(llm),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_equiv_usd": equivalent,
        "cost_note": "Simulation API ; hors coût matériel et électricité.",
        "price_in_per_million": price_in,
        "price_out_per_million": price_out,
        "latency_p50_s": round(float(latency.quantile(0.50)), 2) if not latency.empty else None,
        "latency_p95_s": round(float(latency.quantile(0.95)), 2) if not latency.empty else None,
    }
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    output = json.dumps(stats, indent=2, ensure_ascii=False, allow_nan=False)
    (REPORTS_DIR / "phoenix_stats.json").write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
