#!/usr/bin/env python3
"""Lance le simulateur GRBL en standalone (dev / test manuel).

Exemple :
    set PYTHONPATH=backend
    python tools/grbl_sim.py --host 127.0.0.1 --port 23

Permet de pointer l'UI PixiForge vers ce simulateur (IP 127.0.0.1, port choisi)
pour tout tester sans le laser réel.
"""
from __future__ import annotations

import argparse
import asyncio

from app.grbl.simulator import GrblSimulator


async def _run(host: str, port: int) -> None:
    sim = GrblSimulator(host, port)
    effective = await sim.start()
    print(f"Simulateur GRBL 1.1 en ecoute sur {host}:{effective} (Ctrl-C pour arreter)")
    try:
        await asyncio.Event().wait()  # tourne jusqu'a interruption
    finally:
        await sim.stop()


def main() -> None:
    ap = argparse.ArgumentParser(description="Simulateur GRBL TCP pour PixiForge")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=23)
    args = ap.parse_args()
    try:
        asyncio.run(_run(args.host, args.port))
    except KeyboardInterrupt:
        print("\nArret du simulateur.")


if __name__ == "__main__":
    main()
