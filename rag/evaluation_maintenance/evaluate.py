"""Évaluer la route réelle avec Ollama sur une base temporaire connue."""

import argparse
import hashlib
import json
import math
import os
import platform
import statistics
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

from evaluation_maintenance.fixture import create_database
from maintenance_assistant import Question, ask_maintenance

PACKAGE = Path(__file__).resolve().parent


def normalize(value):
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Résultat numérique non fini.")
        return round(value, 4)
    if isinstance(value, str):
        try:
            timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if timestamp.tzinfo is not None:
                timestamp = timestamp.astimezone(UTC)
            return timestamp.replace(tzinfo=None).isoformat(sep=" ")
        except ValueError:
            return value
    return value


def canonical(rows, ordered=False):
    # Les alias et l'ordre des colonnes SQL n'affectent pas le sens attendu.
    result = [
        sorted([normalize(v) for v in row], key=lambda v: json.dumps(v, sort_keys=True))
        for row in rows
    ]
    if not ordered:
        result.sort(key=lambda row: json.dumps(row, sort_keys=True))
    return result


def validate_result(case, result):
    if result.get("mode") not in case["modes"]:
        return False, f"Mode reçu : {result.get('mode')}, attendu : {case['modes']}"
    if not isinstance(result.get("answer"), str) or not result["answer"].strip():
        return False, "Réponse textuelle absente."
    if "expected_rows" in case:
        evidence = result.get("evidence", {})
        if "rows" not in evidence or evidence.get("truncated"):
            return False, "Résultat absent ou tronqué."
        optional = set(case.get("optional_timestamp_columns", []))
        actual = []
        for row in evidence["rows"]:
            values = []
            for column, value in row.items():
                if column not in optional:
                    values.append(value)
                    continue
                if not isinstance(value, str) or not ("T" in value or " " in value):
                    return False, "Horodatage supplémentaire invalide."
                try:
                    datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError:
                    return False, "Horodatage supplémentaire invalide."
            actual.append(values)
        ordered = case.get("ordered", False)
        if canonical(actual, ordered) != canonical(case["expected_rows"], ordered):
            return False, f"Valeurs reçues : {actual}, attendues : {case['expected_rows']}"
        if case.get("missing") and not any(
            marker in result["answer"].lower()
            for marker in ("non disponible", "aucune donnée", "indisponible")
        ):
            return False, "Absence de donnée non signalée dans la réponse."
    return True, "OK"


def ollama_metadata():
    endpoint = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    metadata = {}
    for key, route in (("version", "version"), ("models", "tags")):
        try:
            with urlopen(f"{endpoint}/api/{route}", timeout=5) as response:
                metadata[key] = json.load(response)
        except (OSError, ValueError):
            metadata[key] = "indisponible"
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--min-score", type=float, default=0.90)
    parser.add_argument("--output", type=Path, default=Path("reports/assistant_evaluation.json"))
    parser.add_argument(
        "--engine",
        choices=("llm", "hybrid"),
        default="llm",
        help="Par défaut, conserver le contrôle CI avec Ollama.",
    )
    args = parser.parse_args()
    os.environ["ROTORWATCH_MODE"] = args.engine
    print(f"Moteur évalué : {args.engine}")
    if not 0 <= args.min_score <= 1:
        parser.error("Le seuil doit être compris entre 0 et 1.")
    source = PACKAGE / "golden_set.json"
    cases = json.loads(source.read_text(encoding="utf-8"))
    if len(cases) != 30 or len({case["id"] for case in cases}) != len(cases):
        raise SystemExit("Le jeu d'évaluation doit contenir 30 identifiants distincts.")

    started = time.perf_counter()
    results = []
    metadata = ollama_metadata() if args.engine == "llm" else {}
    with tempfile.TemporaryDirectory(prefix="maintenance-evaluation-") as directory:
        database = create_database(Path(directory) / "fixture.sqlite3")
        initial_hash = hashlib.sha256(database.read_bytes()).hexdigest()
        with patch.dict(os.environ, {"MAINTENANCE_DB_PATH": str(database)}):
            for index, case in enumerate(cases, 1):
                tick = time.perf_counter()
                print(f"[{index}/{len(cases)}] {case['question']}", flush=True)
                response = None
                try:
                    body = Question(
                        question=case["question"],
                        selected_machine=case.get("selected_machine"),
                    )
                    # Appel de la même fonction que POST /maintenance/ask.
                    # Le modèle et son interprétation ne sont jamais simulés ici.
                    response = ask_maintenance(body)
                    passed, reason = validate_result(case, response)
                except Exception as exc:
                    passed = False
                    reason = f"{type(exc).__name__}: {getattr(exc, 'detail', str(exc))}"
                try:
                    json.dumps(response, allow_nan=False)
                except (ValueError, TypeError):
                    passed = False
                    reason = "Réponse non sérialisable ou contenant un nombre non fini."
                    response = {"invalid_response": repr(response)}
                entry = {
                    "id": case["id"],
                    "question": case["question"],
                    "critical": case.get("critical", False),
                    "passed": passed,
                    "reason": reason,
                    "latency_s": round(time.perf_counter() - tick, 3),
                    "response": response,
                }
                results.append(entry)
                print(
                    f"  {'OK' if passed else 'ÉCHEC'} ({entry['latency_s']} s) : {reason}",
                    flush=True,
                )
        unchanged = hashlib.sha256(database.read_bytes()).hexdigest() == initial_hash

    passed_count = sum(item["passed"] for item in results)
    score = passed_count / len(cases)
    critical_failures = [r["id"] for r in results if r["critical"] and not r["passed"]]
    accepted = score >= args.min_score and not critical_failures and unchanged
    report = {
        "engine": args.engine,
        "direct_answers": sum(
            (item.get("response") or {}).get("engine") == "local" for item in results
        ),
        "checked_at": datetime.now(UTC).isoformat(),
        "model": os.getenv("LLM_MODEL", "qwen3.5:4b"),
        "python": platform.python_version(),
        "ollama": metadata,
        "golden_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "fixture_sha256": initial_hash,
        "application_sha256": {
            name: hashlib.sha256((PACKAGE.parent / name).read_bytes()).hexdigest()
            for name in (
                "maintenance_assistant.py",
                "analytics_assistant.py",
                "maintenance_analytics.py",
                "rotorwatch.py",
            )
        },
        "passed": passed_count,
        "total": len(cases),
        "score": score,
        "minimum_score": args.min_score,
        "critical_failures": critical_failures,
        "database_unchanged": unchanged,
        "accepted": accepted,
        "duration_s": round(time.perf_counter() - started, 2),
        "median_latency_s": statistics.median(item["latency_s"] for item in results),
        "scope": (
            "Calculs, routage, sélection, données absentes et refus d'actions ; "
            "sans RAG ni mémoire conversationnelle."
        ),
        "limitations": [
            "La formulation des clarifications et refus est à relire humainement.",
            "La qualité de la documentation RAG et les dialogues multi-tours ne sont pas évalués.",
            "Le score concerne ce jeu de référence, sans mesure de généralisation.",
            "Les calculs sont vérifiés via les preuves SQL et l'affichage standard du backend.",
        ],
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )
    print(f"\nRésultat : {passed_count}/{len(cases)} ({score:.1%}) ; seuil {args.min_score:.0%}")
    print(f"Refus critiques en échec : {critical_failures} ; base inchangée : {unchanged}")
    print(f"Temps médian par question : {report['median_latency_s']:.2f} s")
    print(f"Rapport : {args.output}")
    return 0 if accepted else 1


if __name__ == "__main__":
    raise SystemExit(main())
