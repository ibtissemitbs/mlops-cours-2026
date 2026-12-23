"""Consultations analytiques contrôlées sur la dernière simulation."""

import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

FUNCTIONS = {
    "count",
    "sum",
    "avg",
    "min",
    "max",
    "round",
    "abs",
    "coalesce",
    "nullif",
    "lower",
    "upper",
    "date",
    "datetime",
    "strftime",
    "julianday",
    "json_extract",
}
VIEWS = {"readings", "incidents", "latest_readings"}


def authorize(action, first, second, database, source, private_views=()):
    # Trusted view sources are generated per query.
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        if database == "temp" and first in VIEWS | set(private_views):
            return sqlite3.SQLITE_OK
        if (
            database == "main"
            and first in {"measurements", "predictions", "events"}
            and source in private_views
        ):
            return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and (second or "").lower() in FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def query_data(sql):
    sql = sql.strip().removesuffix(";")
    if len(sql) > 8000 or not re.match(r"^(SELECT|WITH)\b", sql, re.IGNORECASE):
        raise ValueError("Une consultation SELECT est requise.")

    default = Path(__file__).resolve().parents[1] / "maintenance/data/simulation.sqlite3"
    path = Path(os.getenv("MAINTENANCE_DB_PATH", str(default))).resolve()

    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        run = connection.execute(
            "SELECT run_id, started_at, status FROM simulation_runs "
            "ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        if run is None:
            raise ValueError("Aucune simulation enregistrée.")

        private_readings = "trusted_readings_" + secrets.token_hex(16)
        private_incidents = "trusted_incidents_" + secrets.token_hex(16)
        run_id = run["run_id"].replace("'", "''")
        connection.executescript(f"""
            CREATE TEMP VIEW "{private_readings}" AS
            SELECT m.machine_id, m.measured_at,
                   datetime(m.measured_at) AS measured_utc,
                   m.simulated_state AS state,
                   json_extract(m.features_json, '$."Air temperature [K]"') AS air_k,
                   json_extract(m.features_json, '$."Process temperature [K]"') AS process_k,
                   json_extract(m.features_json, '$."Rotational speed [rpm]"') AS rpm,
                   json_extract(m.features_json, '$."Torque [Nm]"') AS torque_nm,
                   json_extract(m.features_json, '$."Tool wear [min]"') AS wear_min,
                   json_extract(m.features_json, '$.Type') AS machine_type,
                   p.probability, p.prediction, p.threshold, p.model_version
            FROM main.measurements m
            LEFT JOIN main.predictions p USING (measurement_id)
            WHERE m.run_id = '{run_id}';

            CREATE TEMP VIEW "{private_incidents}" AS
            SELECT machine_id, occurred_at,
                   datetime(occurred_at) AS occurred_utc,
                   event_type
            FROM main.events
            WHERE run_id = '{run_id}';
            CREATE TEMP VIEW readings AS SELECT * FROM "{private_readings}";
            CREATE TEMP VIEW incidents AS SELECT * FROM "{private_incidents}";
            CREATE TEMP VIEW latest_readings AS
            SELECT r.* FROM readings AS r
            WHERE r.measured_at = (
                SELECT MAX(other.measured_at) FROM readings AS other
                WHERE other.machine_id = r.machine_id
            );
        """)

        # Snapshot cohérent pour la consultation qui suit.
        connection.execute("BEGIN")
        consulted = False

        def check_access(action, first, second, database, source):
            nonlocal consulted
            decision = authorize(
                action,
                first,
                second,
                database,
                source,
                private_views=(private_readings, private_incidents),
            )
            if (
                action == sqlite3.SQLITE_READ
                and database == "main"
                and decision == sqlite3.SQLITE_OK
            ):
                consulted = True
            return decision

        connection.set_authorizer(check_access)
        deadline = time.monotonic() + 3
        connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        try:
            cursor = connection.execute(f"SELECT * FROM ({sql}) AS result LIMIT 201")
            if not consulted:
                raise ValueError("La requête ne consulte aucune donnée de la simulation.")
            rows = [dict(row) for row in cursor.fetchall()]
        finally:
            connection.set_authorizer(None)
            connection.set_progress_handler(None, 0)

    return {
        "rows": rows[:200],
        "truncated": len(rows) > 200,
        "run_id": run["run_id"],
        "simulation_started_at": run["started_at"],
        "simulation_status": run["status"],
        "checked_at": datetime.now(UTC).isoformat(),
        "data_origin": "simulation",
        "timezone": "UTC",
    }
