"""Single Uvicorn worker, WSL/Linux. No simulation on import."""
import importlib.util
import logging
import os
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rw_simulator", root / "maintenance/simulate.py")
sim = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sim)
sim.DATABASE = Path(os.getenv("MAINTENANCE_DB_PATH", str(sim.DATABASE))).resolve()
router = APIRouter(prefix="/simulation")
mutex = threading.RLock()
stop_event = threading.Event()
worker = None
state = "idle"
started = None
duration = 0
fleet_size = 10
general = False


def control(request):
    # Local WSL console only. Never expose behind a public proxy without auth.
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if (request.client is None or request.client.host not in ("127.0.0.1", "::1")
            or host.split(":")[0] not in ("localhost", "127.0.0.1")
            or origin != "http://" + host
            or request.headers.get("x-rotorwatch") != "control"):
        raise HTTPException(403, "Commande réservée au tableau de bord local.")


def ready():
    global state
    with mutex:
        if not stop_event.is_set():
            state = "running"


def run(lock):
    global duration, state
    result = "stopped"
    try:
        with lock:
            sim.main((["--all-drift"] if general else []) + ["--machines",str(fleet_size),"--interval", "5", "--seed", "42"], stop_event, ready)
    except BaseException:
        logging.exception("Simulation interrompue")
        result = "error"
    finally:
        with mutex:
            duration = int(time.monotonic() - started)
            state = result


@router.get("/status")
def status():
    with mutex:
        active = state in ("starting", "running", "stopping")
        shown = state
        if not active:
            try:
                sim.acquire().close()
            except BlockingIOError:
                shown = "external"
        return {"all_drift":general,"machines":fleet_size, "state": shown, "seconds": int(time.monotonic()-started) if active else duration}


@router.post("/start")
def start(request: Request, machines: int = 10, all_drift: bool = False):
    global fleet_size, general
    if machines not in (10,20,50):
        raise HTTPException(422, "Choisissez 10, 20 ou 50 machines.")
    global started, worker, state
    control(request)
    with mutex:
        if worker and worker.is_alive():
            raise HTTPException(409, "Une session est déjà en cours.")
        try:
            lock = sim.acquire()
        except BlockingIOError:
            raise HTTPException(409, "Autre simulateur actif.") from None
        fleet_size = machines
        general = all_drift
        stop_event.clear()
        started = time.monotonic()
        state = "starting"
        worker = threading.Thread(target=run, args=(lock,), name="RotorWatch", daemon=False)
        try:
            worker.start()
        except Exception:
            state = "error"
            lock.close()
            raise
        return status()


def request_stop():
    global state
    with mutex:
        if state in ("starting", "running"):
            state = "stopping"
            stop_event.set()


@router.post("/stop")
def stop(request: Request):
    control(request)
    request_stop()
    return status()


def shutdown():
    request_stop()
    if worker and worker.is_alive():
        worker.join()
