"""Consultation du parc simulé et de ses prédictions enregistrées."""

import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/maintenance", tags=["Maintenance"])


def open_database():
    default = Path(__file__).resolve().parents[1] / "maintenance/data/simulation.sqlite3"
    path = Path(os.getenv("MAINTENANCE_DB_PATH", str(default))).resolve()
    try:
        connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, "Base de simulation indisponible.") from exc
    connection.row_factory = sqlite3.Row
    return connection


def latest_run(connection):
    run = connection.execute(
        "SELECT * FROM simulation_runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    if run is None:
        raise HTTPException(404, "Aucune simulation enregistrée.")
    return dict(run)


def measurement(row, stale_after):
    item = dict(row)
    item["features"] = json.loads(item.pop("features_json"))
    age = (datetime.now(UTC) - datetime.fromisoformat(item["measured_at"])).total_seconds()
    item["stale"] = age > stale_after
    return item


@router.get("/overview")
def overview():
    with closing(open_database()) as connection:
        run = latest_run(connection)
        rows = connection.execute(
            """
            WITH ranked AS (
                SELECT m.*,
                       ROW_NUMBER() OVER (
                           PARTITION BY machine_id
                           ORDER BY measured_at DESC, measurement_id DESC
                       ) AS position
                FROM measurements AS m WHERE run_id = ?
            )
            SELECT m.machine_id, m.measured_at, m.scenario,
                   m.simulated_state, m.features_json,
                   p.model_version, p.probability, p.prediction,
                   p.threshold, p.scored_at
            FROM ranked AS m
            LEFT JOIN predictions AS p USING (measurement_id)
            WHERE m.position = 1
            ORDER BY m.machine_id
            """,
            (run["run_id"],),
        ).fetchall()
        machines = [measurement(row, max(30, 3 * run["interval_seconds"])) for row in rows]
        events = connection.execute(
            """SELECT machine_id, occurred_at, event_type, details
               FROM events WHERE run_id = ?
               ORDER BY event_id DESC LIMIT 10""",
            (run["run_id"],),
        ).fetchall()

    return {
        "data_origin": "simulation",
        "checked_at": datetime.now(UTC).isoformat(),
        "run": run,
        "summary": {
            "machines": len(machines),
            "running": sum(m["simulated_state"] == "running" for m in machines),
            "simulated_failures": sum(m["simulated_state"] == "failed" for m in machines),
            "maintenance": sum(m["simulated_state"] == "maintenance" for m in machines),
            "above_threshold": sum(m["prediction"] == 1 and not m["stale"] for m in machines),
            "stale_measurements": sum(m["stale"] for m in machines),
            "running_without_prediction": sum(
                m["simulated_state"] == "running" and m["prediction"] is None for m in machines
            ),
        },
        "machines": machines,
        "events": [dict(event) for event in events],
    }


@router.get("/machines/{machine_id}/history")
def history(machine_id: str, limit: int = Query(default=120, ge=1, le=1000), drift: bool = False):
    with closing(open_database()) as connection:
        run = latest_run(connection)
        rows = connection.execute(
            """
            SELECT COUNT(*) OVER () AS n_rows, m.machine_id, m.measured_at, m.scenario,
                   m.simulated_state, m.features_json,
                   p.model_version, p.probability, p.prediction,
                   p.threshold, p.scored_at
            FROM measurements AS m
            LEFT JOIN predictions AS p USING (measurement_id)
            WHERE m.run_id = ? AND m.machine_id = ?
            ORDER BY m.measured_at DESC, m.measurement_id DESC
            LIMIT ?
            """,
            (run["run_id"], machine_id, limit),
        ).fetchall()
    if not rows:
        raise HTTPException(404, "Machine absente de cette simulation.")
    from rw_windows import windows
    readings = [measurement(row, max(30, 3 * run["interval_seconds"])) for row in reversed(rows)]
    for row in readings:
        row.pop("n_rows",None)
    return {
        "data_origin": "simulation",
        "windows": windows(readings,rows[0]["n_rows"],machine_id) if drift else [],
        "run_id": run["run_id"],
        "machine_id": machine_id,
        "measurements": readings,
    }


@router.get("/fleet-drift")
def fleet_drift():
    """Last full comparison per machine, keeping its cycle number."""
    from rw_windows import delay, get_stats
    import subprocess
    payloads, machines = {}, []
    with closing(open_database()) as db:
        db.execute("BEGIN")
        run=latest_run(db)
        rid=run["run_id"]
        counts=db.execute("SELECT machine_id,COUNT(*) FROM measurements WHERE run_id=? GROUP BY machine_id ORDER BY machine_id",(rid,))
        for mid,total in counts:
            elapsed=total-delay(mid)
            number=(elapsed-48)//60+1
            item=dict(id=mid, cycle=max(0,number), wait=max(0,48-elapsed), previous=number>0 and elapsed>number*60)
            machines.append(item)
            if number<1:
                continue
            skip=elapsed-((number-1)*60+48)
            rows=db.execute("""SELECT features_json FROM measurements WHERE run_id=? AND machine_id=?
                       ORDER BY measured_at DESC LIMIT 48 OFFSET ?""",(rid,mid,skip)).fetchall()[::-1]
            if len(rows)==48:
                payloads[mid]=[json.loads(r[0]) for r in rows[:12]+rows[36:48]]
    try:
        stats=get_stats(payloads)
    except (OSError,ValueError,subprocess.SubprocessError):
        stats={}
    for item in machines:
        result=stats.get(item["id"])
        if result:
            item["alerts"]=[r["column"] for r in result["results"] if r["demo_alert"]]
    return {"run_id":rid,"machines":machines}
