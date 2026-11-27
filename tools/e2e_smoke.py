#!/usr/bin/env python3
"""Smoke test bout-en-bout de PixiForge SANS materiel reel.

Demarre le VRAI serveur (uvicorn + app FastAPI complete, lifespan inclus) et un
simulateur GRBL TCP, puis exerce le chemin reel :
  1. GET  /api/health            -> serveur vivant
  2. GET  /                      -> frontend builde servi (index.html)
  3. GET  /api/presets           -> presets charges
  4. POST /api/image/process     -> apercu PNG genere
  5. POST /api/job/prepare       -> gcode_id + metadonnees
  6. WebSocket /ws : connect(simulateur) -> home -> run -> job a 100 %

Sortie : code 0 si tout passe, 1 sinon (utilise par la boucle de tests).

Prerequis : PYTHONPATH=backend, deps installees (httpx, websockets, uvicorn,
pillow, numpy). Le frontend doit avoir ete builde (frontend/dist) pour l'etape 2.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import sys

import httpx
import numpy as np
import uvicorn
import websockets
from PIL import Image

from app.grbl.simulator import GrblSimulator
from app.main import app

HOST = "127.0.0.1"
HTTP_PORT = 8210
BASE = f"http://{HOST}:{HTTP_PORT}"


def png_b64(w: int = 24, h: int = 24) -> str:
    """Petit PNG (degrade horizontal) encode base64."""
    cols = np.linspace(0, 255, w, dtype=np.uint8)
    arr = np.tile(cols, (h, 1))
    img = Image.fromarray(np.stack([arr, arr, arr], axis=-1), "RGB")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


async def wait_health(client: httpx.AsyncClient, timeout: float = 12.0) -> bool:
    loop = asyncio.get_event_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        try:
            r = await client.get(f"{BASE}/api/health")
            if r.status_code == 200:
                return True
        except Exception:
            pass
        await asyncio.sleep(0.2)
    return False


async def recv_until(ws, pred, timeout: float = 20.0):
    """Lit les events WS jusqu'a ce que `pred(ev)` soit vrai, ou timeout."""
    loop = asyncio.get_event_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=max(0.05, end - loop.time()))
        except asyncio.TimeoutError:
            break
        try:
            ev = json.loads(raw)
        except Exception:
            continue
        if pred(ev):
            return ev
    return None


async def main() -> int:
    fails: list[str] = []

    sim = GrblSimulator(HOST, 0)
    sim_port = await sim.start()
    print(f"[sim] simulateur GRBL sur {HOST}:{sim_port}")

    config = uvicorn.Config(app, host=HOST, port=HTTP_PORT, log_level="warning", lifespan="on")
    server = uvicorn.Server(config)
    serve_task = asyncio.create_task(server.serve())

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            if not await wait_health(client):
                print("FAIL: le serveur ne demarre pas")
                return 1

            h = (await client.get(f"{BASE}/api/health")).json()
            print("[1/6 health]", h)
            if h.get("status") != "ok":
                fails.append("health.status")

            root = await client.get(f"{BASE}/")
            served = ('id="root"' in root.text) or ("PixiForge" in root.text)
            print(f"[2/6 frontend] index servi: {served} ({len(root.text)} o)")
            if not served:
                fails.append("frontend index non servi")

            presets = (await client.get(f"{BASE}/api/presets")).json()
            print(f"[3/6 presets] {len(presets)} presets")
            if not isinstance(presets, list) or len(presets) < 10:
                fails.append("presets insuffisants")

            ip = (await client.post(f"{BASE}/api/image/process", json={
                "image_b64": png_b64(), "adjust": {"dither": "floyd_steinberg"},
                "width_mm": 20, "height_mm": 20, "line_interval_mm": 0.5,
            })).json()
            print(f"[4/6 image] preview {ip.get('px_w')}x{ip.get('px_h')}")
            if not ip.get("preview_png_b64"):
                fails.append("image/process sans apercu")

            spec = {
                "image_b64": png_b64(), "adjust": {"dither": "threshold"},
                "placement": {"x_mm": 20, "y_mm": 20, "width_mm": 30, "height_mm": 30},
                "op": "engrave",
                "params": {"power": 50, "speed": 3000, "line_interval_mm": 0.3},
                "s_max": 1000, "return_home": True,
            }
            pj = (await client.post(f"{BASE}/api/job/prepare", json=spec)).json()
            gid = pj.get("gcode_id")
            print(f"[5/6 prepare] gcode_id={gid} lignes={pj.get('line_count')} eta={round(pj.get('est_time_s', 0), 1)}s")
            if not gid or pj.get("line_count", 0) <= 0:
                fails.append("job/prepare incoherent")

            # --- WebSocket : connexion -> homing -> run ---
            uri = f"ws://{HOST}:{HTTP_PORT}/ws"
            async with websockets.connect(uri, max_size=None) as ws:
                async def send(m):
                    await ws.send(json.dumps(m))

                await send({"type": "connect", "config": {
                    "transport": "tcp", "host": HOST, "port": sim_port,
                    "serial_device": None, "baud": 115200,
                }})
                ev = await recv_until(ws, lambda e: (
                    (e.get("type") == "connection" and e.get("connected"))
                    or (e.get("type") == "state"
                        and e.get("data", {}).get("state") not in (None, "Disconnected"))
                ), timeout=12)
                print(f"[6/6 ws] connexion: {'OK' if ev else 'ECHEC'}")
                if not ev:
                    fails.append("ws connect")

                await send({"type": "home"})
                ev = await recv_until(
                    ws, lambda e: e.get("type") == "state" and e.get("data", {}).get("homed") is True,
                    timeout=12)
                print(f"[6/6 ws] homing: {'OK (homed)' if ev else 'ECHEC'}")
                if not ev:
                    fails.append("ws home")

                await send({"type": "run", "gcode_id": gid, "home_before": True,
                            "frame_before": False, "frame_power": 5})
                ev = await recv_until(ws, lambda e: e.get("type") == "job" and (
                    e.get("data", {}).get("percent", 0) >= 100
                    or (e.get("data", {}).get("running") is False
                        and e.get("data", {}).get("line", 0) > 0)
                ), timeout=40)
                if ev:
                    d = ev.get("data", {})
                    print(f"[6/6 ws] run termine: {d.get('percent')}% (line {d.get('line')}/{d.get('total')})")
                else:
                    print("[6/6 ws] run: ECHEC (job non termine)")
                    fails.append("ws run completion")
    finally:
        server.should_exit = True
        try:
            await asyncio.wait_for(serve_task, timeout=10)
        except Exception:
            pass
        await sim.stop()

    if fails:
        print("\n=== E2E ECHEC ===")
        for f in fails:
            print("  -", f)
        return 1
    print("\n=== E2E OK : chemin complet connexion -> homing -> run valide ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
