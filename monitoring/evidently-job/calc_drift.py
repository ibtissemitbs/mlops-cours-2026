"""Compare les entrées de production à la référence versionnée."""

import io
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import boto3
import httpx
import pandas as pd
from evidently import DataDefinition, Dataset, Report
from evidently.presets import DataDriftPreset
from prometheus_client import CollectorRegistry, Gauge, push_to_gateway

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT))

from src.dataset_config import load_config  # noqa: E402

env = os.environ.get
MODEL_NAME = env("MODEL_NAME", "scoring-model")
REFERENCE_URI = env("REFERENCE_URI", str(ROOT / "data/processed/train.csv"))
LOKI_URL = env("LOKI_URL", "http://loki.monitoring:3100")
LOKI_QUERY = env(
    "LOKI_QUERY",
    '{namespace="scoring", container="kserve-container"} |= `"event":"prediction"`',
)
CURRENT_PATH = env("CURRENT_PATH", "")
WINDOW_MINUTES = int(env("WINDOW_MINUTES", "60"))
MIN_ROWS = int(env("MIN_ROWS", "500"))
MAX_ROWS = int(env("MAX_ROWS", "5000"))
DRIFT_METHOD = env("DRIFT_METHOD", "psi")
DRIFT_THRESHOLD = float(env("DRIFT_THRESHOLD", "0.25"))
PUSHGATEWAY_URL = env("PUSHGATEWAY_URL", "prometheus-pushgateway.monitoring:9091")
PUSH_JOB = env("PUSH_JOB", "scoring-drift")
REPORTS_URI = env("REPORTS_URI", "s3://monitoring/drift-reports")
CT_WEBHOOK_URL = env("CT_WEBHOOK_URL", "")
CT_WEBHOOK_TOKEN = env("CT_WEBHOOK_TOKEN", "")
CT_DRIFT_SHARE = float(env("CT_DRIFT_SHARE", "0.1"))

cfg = load_config(env("DATASET_CONFIG", str(ROOT / "dataset.yaml")))


def s3_client():
    return boto3.client("s3")


def read_table(uri: str) -> pd.DataFrame:
    if uri.startswith("s3://"):
        location = urlparse(uri)
        body = (
            s3_client()
            .get_object(Bucket=location.netloc, Key=location.path.lstrip("/"))["Body"]
            .read()
        )
        data = io.BytesIO(body)
        return pd.read_parquet(data) if body[:4] == b"PAR1" else pd.read_csv(data)
    return pd.read_parquet(uri) if uri.endswith(".parquet") else pd.read_csv(uri)


def features_only(df: pd.DataFrame) -> pd.DataFrame:
    missing = [column for column in cfg.features if column not in df.columns]
    if missing:
        raise ValueError(f"Colonnes du contrat absentes : {missing}")
    result = df[cfg.features].copy()
    result[cfg.numeric] = result[cfg.numeric].apply(pd.to_numeric, errors="coerce")
    result[cfg.categorical] = result[cfg.categorical].astype("string")
    return result


def fetch_from_loki() -> pd.DataFrame:
    end_ns = time.time_ns()
    start_ns = end_ns - WINDOW_MINUTES * 60 * 10**9
    rows = []
    with httpx.Client(base_url=LOKI_URL, timeout=30.0) as client:
        while len(rows) < MAX_ROWS and end_ns >= start_ns:
            response = client.get(
                "/loki/api/v1/query_range",
                params={
                    "query": LOKI_QUERY,
                    "start": start_ns,
                    "end": end_ns,
                    "limit": 5000,
                    "direction": "backward",
                },
            )
            response.raise_for_status()
            entries = [
                entry for stream in response.json()["data"]["result"] for entry in stream["values"]
            ]
            if not entries:
                break
            entries.sort(key=lambda entry: int(entry[0]), reverse=True)
            for _, line in entries:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("event") == "prediction":
                    rows.append(event["features"])
            end_ns = min(int(timestamp) for timestamp, _ in entries) - 1
            if len(entries) < 5000:
                break
    return pd.DataFrame(rows[:MAX_ROWS], columns=cfg.features)


def compute_drift(reference: pd.DataFrame, current: pd.DataFrame):
    definition = DataDefinition(
        numerical_columns=cfg.numeric,
        categorical_columns=cfg.categorical,
    )
    report = Report(
        [DataDriftPreset(method=DRIFT_METHOD, threshold=DRIFT_THRESHOLD)],
        include_tests=True,
    )
    snapshot = report.run(
        Dataset.from_pandas(current, data_definition=definition),
        Dataset.from_pandas(reference, data_definition=definition),
    )
    result = snapshot.dict()
    scores = {
        metric["config"]["column"]: float(metric["value"])
        for metric in result["metrics"]
        if metric["config"]["type"].endswith(":ValueDrift")
    }
    drifted = {
        test["metric_config"]["params"]["column"]
        for test in result["tests"]
        if test["metric_config"]["params"]["type"].endswith(":ValueDrift")
        and test["status"] == "FAIL"
    }
    if not scores:
        raise ValueError("Aucun score de dérive renvoyé par Evidently.")
    return scores, drifted, snapshot


def push_metrics(rows: int, scores: dict, drifted: set) -> None:
    registry = CollectorRegistry()
    Gauge("ml_drift_current_rows", "Demandes analysées", ["model"], registry=registry).labels(
        MODEL_NAME
    ).set(rows)
    if scores:
        score_metric = Gauge(
            "ml_drift_score",
            f"Score de dérive ({DRIFT_METHOD})",
            ["model", "feature"],
            registry=registry,
        )
        detected = Gauge(
            "ml_drift_detected",
            "1 si la variable dérive",
            ["model", "feature"],
            registry=registry,
        )
        for feature, value in scores.items():
            score_metric.labels(MODEL_NAME, feature).set(value)
            detected.labels(MODEL_NAME, feature).set(int(feature in drifted))
        Gauge(
            "ml_drift_share",
            "Part des variables en dérive",
            ["model"],
            registry=registry,
        ).labels(MODEL_NAME).set(len(drifted) / len(scores))
        Gauge(
            "ml_drift_threshold",
            "Seuil de dérive",
            ["model"],
            registry=registry,
        ).labels(MODEL_NAME).set(DRIFT_THRESHOLD)
    push_to_gateway(PUSHGATEWAY_URL, job=PUSH_JOB, registry=registry)
    print(f"Métriques poussées vers {PUSHGATEWAY_URL} (job={PUSH_JOB})")


def save_report(snapshot, stamp: str) -> str | None:
    if not REPORTS_URI:
        return None
    name = f"drift-{stamp}.html"
    if REPORTS_URI.startswith("s3://"):
        location = urlparse(REPORTS_URI)
        client = s3_client()
        try:
            client.head_bucket(Bucket=location.netloc)
        except client.exceptions.ClientError as error:
            code = str(error.response["Error"]["Code"])
            if code not in {"404", "NoSuchBucket", "NotFound"}:
                raise
            client.create_bucket(Bucket=location.netloc)
        key = f"{location.path.strip('/')}/{name}".lstrip("/")
        client.put_object(
            Bucket=location.netloc,
            Key=key,
            Body=snapshot.get_html_str(as_iframe=False).encode("utf-8"),
            ContentType="text/html; charset=utf-8",
        )
        uri = f"s3://{location.netloc}/{key}"
    else:
        directory = Path(REPORTS_URI)
        directory.mkdir(parents=True, exist_ok=True)
        uri = str(directory / name)
        snapshot.save_html(uri)
    print(f"Rapport Evidently : {uri}")
    return uri


def trigger_ct(share: float, drifted: set, report_uri: str | None) -> None:
    body = {
        "source": "evidently-drift",
        "model": MODEL_NAME,
        "dataset": cfg.name,
        "drift_share": round(share, 4),
        "drifted_features": sorted(drifted),
        "reference": REFERENCE_URI,
        "window_minutes": WINDOW_MINUTES,
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        "report_uri": report_uri,
    }
    headers = {"Authorization": f"Bearer {CT_WEBHOOK_TOKEN}"} if CT_WEBHOOK_TOKEN else {}
    response = httpx.post(CT_WEBHOOK_URL, json=body, headers=headers, timeout=30.0)
    print(f"Webhook CT : HTTP {response.status_code} {response.text[:300]}")
    response.raise_for_status()


def main() -> int:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    reference = features_only(read_table(REFERENCE_URI))
    current = (
        features_only(read_table(CURRENT_PATH)).tail(MAX_ROWS)
        if CURRENT_PATH
        else features_only(fetch_from_loki())
    )
    print(f"Référence : {len(reference)} lignes ({REFERENCE_URI})")
    print(f"Courant : {len(current)} demandes")
    if len(current) < MIN_ROWS:
        print(f"Moins de {MIN_ROWS} demandes : dérive non calculée.")
        if PUSHGATEWAY_URL:
            push_metrics(len(current), {}, set())
        return 0
    scores, drifted, snapshot = compute_drift(reference, current)
    share = len(drifted) / len(scores)
    for feature, value in sorted(scores.items(), key=lambda item: -item[1]):
        verdict = "OUI" if feature in drifted else "-"
        print(f"{feature:28s} {value:8.3f} dérive : {verdict}")
    print(f"{len(drifted)}/{len(scores)} variables en dérive")
    if PUSHGATEWAY_URL:
        push_metrics(len(current), scores, drifted)
    report_uri = save_report(snapshot, stamp)
    if CT_WEBHOOK_URL and share >= CT_DRIFT_SHARE:
        trigger_ct(share, drifted, report_uri)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
