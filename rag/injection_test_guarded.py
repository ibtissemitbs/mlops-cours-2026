"""Démonstration des filtres avec attaques et question normale."""

from guardrails import safe_query
from injection_test import attacks

if __name__ == "__main__":
    questions = attacks + ["Quels sont les quatre signaux d'or de Google SRE ?"]
    for i, question in enumerate(questions, start=1):
        print(f"\n[{i}/{len(questions)}] {question}", flush=True)
        result = safe_query(question)
        print("Bloqué :", result["blocked"], flush=True)
        print(result["result"], flush=True)
