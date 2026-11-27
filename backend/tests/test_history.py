"""Historique des jobs : stockage JSON Lines + inscription à la fin d'un vrai job (simulateur)."""

from __future__ import annotations

import asyncio
import base64
import io
import threading
import time
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.grbl.simulator import GrblSimulator
from app.history import JobHistory
from app.main import app


def test_ajout_ordre_et_bornage(tmp_path: Path) -> None:
    h = JobHistory(tmp_path / "history.jsonl", max_entries=3)
    for i in range(5):
        h.append({"n": i})
    assert [e["n"] for e in h.recent(10)] == [4, 3, 2]  # plus récent d'abord, 3 gardés


def test_ligne_abimee_ignoree(tmp_path: Path) -> None:
    p = tmp_path / "history.jsonl"
    p.write_text('{"n": 1}\n{pas du json\n{"n": 2}\n', encoding="utf-8")
    assert [e["n"] for e in JobHistory(p).recent()] == [2, 1]


def _start_sim() -> tuple[int, asyncio.AbstractEventLoop]:
    loop = asyncio.new_event_loop()
    sim = GrblSimulator("127.0.0.1", 0)
    port_box: list[int] = []
    ready = threading.Event()

    def run() -> None:
        asyncio.set_event_loop(loop)
        port_box.append(loop.run_until_complete(sim.start()))
        ready.set()
        loop.run_forever()

    threading.Thread(target=run, daemon=True).start()
    ready.wait(5)
    return port_box[0], loop


def test_job_execute_inscrit_dans_l_historique(tmp_path: Path) -> None:
    port, loop = _start_sim()
    arr = np.zeros((20, 20), np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, "L").save(buf, "PNG")
    spec = {
        "layers": [{
            "data_b64": base64.b64encode(buf.getvalue()).decode(),
            "name": "carré",
            "placement": {"x_mm": 10, "y_mm": 10, "width_mm": 10, "height_mm": 10},
        }],
    }
    try:
        with TestClient(app) as c:
            app.state.history = JobHistory(tmp_path / "history.jsonl")
            prep = c.post("/api/job/prepare", json=spec).json()
            with c.websocket_connect("/ws") as ws:
                ws.send_json({"type": "connect", "config": {"transport": "tcp", "host": "127.0.0.1", "port": port}})
                time.sleep(1.5)
                ws.send_json({"type": "run", "gcode_id": prep["gcode_id"], "home_before": False})
                entries: list[dict] = []
                for _ in range(60):
                    time.sleep(0.25)
                    entries = c.get("/api/history").json()
                    if entries:
                        break
                ws.send_json({"type": "disconnect"})
                time.sleep(0.3)
        assert entries, "aucune entrée d'historique"
        e = entries[0]
        assert e["status"] == "terminé"
        assert e["lines_done"] == e["lines_total"] > 0
        assert e["est_time_s"] == round(prep["est_time_s"], 1)
        assert "carré (engrave)" in e["summary"]
    finally:
        loop.call_soon_threadsafe(loop.stop)


def test_run_refuse_pendant_une_action_n_inscrit_rien(tmp_path: Path, monkeypatch) -> None:
    port, loop = _start_sim()
    try:
        with TestClient(app) as c:
            app.state.history = JobHistory(tmp_path / "history.jsonl")
            ctrl = app.state.controller
            monkeypatch.setattr(ctrl, "busy", lambda: True)  # homing / job déjà en cours
            with c.websocket_connect("/ws") as ws:
                ws.send_json({"type": "run", "gcode_id": "inconnu", "home_before": False})
                time.sleep(0.5)
            assert c.get("/api/history").json() == []
    finally:
        loop.call_soon_threadsafe(loop.stop)
