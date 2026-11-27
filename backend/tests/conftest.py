"""Fixtures pytest de base pour la suite backend PixiForge."""

from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterator

# Les tests écrivent des données (projets, presets, historique, connexion) :
# toujours dans un dossier temporaire, jamais dans le vrai dossier de données.
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="lasercut-tests-")

import pytest_asyncio

from app.grbl.simulator import GrblSimulator


@pytest_asyncio.fixture
async def grbl_sim() -> AsyncIterator[tuple[str, int]]:
    """Démarre un GrblSimulator sur un port libre et le ferme en fin de test.

    Renvoie le couple ``(host, port)`` effectif (port=0 -> port choisi par l'OS),
    utilisable pour connecter un TcpTransport / GrblController contre le simulateur.
    """
    host = "127.0.0.1"
    sim = GrblSimulator(host=host, port=0)
    port = await sim.start()
    try:
        yield (host, port)
    finally:
        await sim.stop()
