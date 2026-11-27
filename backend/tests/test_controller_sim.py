"""Test d'intégration streaming : GrblController contre GrblSimulator (§5/§9/§12).

Démarre le simulateur TCP (fixture ``grbl_sim``), connecte un vrai
``GrblController`` en TCP, puis vérifie le cycle complet :
  - connexion (état != Disconnected, événements émis) ;
  - homing -> ``status.homed`` True ;
  - exécution d'un petit job -> progression 100 %, toutes les lignes acquittées ;
  - pause / reprise ;
  - stop (arrêt propre, ``progress.running`` False) ;
  - jog (déplacement relatif).

Aucun matériel réel : le simulateur seul. Timeouts courts pour échouer vite.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from app.grbl.controller import GrblController
from app.models import ConnectionConfig, MachineState, TransportType

# Délais courts : un test qui traîne = un test cassé.
_TIMEOUT = 5.0


def _cfg(host: str, port: int) -> ConnectionConfig:
    """Configuration TCP pointant vers le simulateur."""
    return ConnectionConfig(transport=TransportType.tcp, host=host, port=port)


async def _wait_until(predicate, *, timeout: float = _TIMEOUT, interval: float = 0.02):
    """Attend que ``predicate()`` soit vrai, sinon lève après ``timeout``."""
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(interval)
    raise AssertionError("Condition non atteinte avant le timeout")


@pytest_asyncio.fixture
async def controller(grbl_sim: tuple[str, int]) -> AsyncIterator[GrblController]:
    """Controller connecté au simulateur, déconnecté proprement en fin de test."""
    host, port = grbl_sim
    ctrl = GrblController()
    await asyncio.wait_for(ctrl.connect(_cfg(host, port)), timeout=_TIMEOUT)
    try:
        yield ctrl
    finally:
        try:
            await asyncio.wait_for(ctrl.disconnect(), timeout=_TIMEOUT)
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# Connexion                                                                    #
# --------------------------------------------------------------------------- #
async def test_connexion(controller: GrblController) -> None:
    """Après connexion, la machine n'est plus dans l'état Disconnected."""
    await _wait_until(lambda: controller.status.state != MachineState.disconnected)
    assert controller.status.state != MachineState.disconnected


# --------------------------------------------------------------------------- #
# Homing                                                                       #
# --------------------------------------------------------------------------- #
async def test_home_met_homed_true(controller: GrblController) -> None:
    """home() exécute $H et positionne status.homed = True."""
    assert controller.status.homed is False
    await asyncio.wait_for(controller.home(), timeout=_TIMEOUT)
    assert controller.status.homed is True


# --------------------------------------------------------------------------- #
# Exécution d'un job complet                                                   #
# --------------------------------------------------------------------------- #
async def test_run_job_100_pourcent(controller: GrblController) -> None:
    """run_job stream toutes les lignes, atteint 100 % et acquitte chaque ligne."""
    gcode = [
        "G21 G90 G94",
        "M4 S0",
        "G1 X5.000 Y0.000 F3000 S500",
        "G1 X5.000 Y5.000 S500",
        "G1 X0.000 Y5.000 S500",
        "G1 X0.000 Y0.000 S500",
        "M5",
    ]
    total = len(gcode)

    await asyncio.wait_for(
        controller.run_job(gcode, home_before=False), timeout=_TIMEOUT
    )

    # À la fin du run_job, le job ne tourne plus et la progression est complète.
    await _wait_until(lambda: controller.progress.running is False)
    assert controller.progress.line == total
    assert controller.progress.total == total
    assert controller.progress.percent == pytest.approx(100.0, abs=0.01)


async def test_run_job_avec_home_before(controller: GrblController) -> None:
    """run_job(home_before=True) effectue le homing puis termine à 100 %."""
    gcode = ["M4 S0", "G1 X1.000 Y1.000 F3000 S300", "M5"]
    await asyncio.wait_for(
        controller.run_job(gcode, home_before=True), timeout=_TIMEOUT
    )
    assert controller.status.homed is True
    await _wait_until(lambda: controller.progress.running is False)
    assert controller.progress.percent == pytest.approx(100.0, abs=0.01)


async def test_evenements_job_emis(controller: GrblController) -> None:
    """Le controller publie des événements (au moins un de type 'job')."""
    queue = controller.subscribe()
    try:
        gcode = ["M4 S0", "G1 X2.000 Y0.000 F3000 S400", "M5"]
        await asyncio.wait_for(
            controller.run_job(gcode, home_before=False), timeout=_TIMEOUT
        )
        # Draine la file et vérifie qu'un événement de progression a été émis.
        seen_types: set[str] = set()
        try:
            while True:
                evt = queue.get_nowait()
                seen_types.add(evt.get("type", ""))
        except asyncio.QueueEmpty:
            pass
        assert "job" in seen_types
    finally:
        controller.unsubscribe(queue)


# --------------------------------------------------------------------------- #
# Pause / reprise                                                              #
# --------------------------------------------------------------------------- #
async def test_pause_resume(controller: GrblController) -> None:
    """pause() puis resume() pilotent le feed-hold du simulateur sans erreur."""
    await asyncio.wait_for(controller.pause(), timeout=_TIMEOUT)
    # Le simulateur passe en Hold ; on le voit via le prochain status poll.
    await _wait_until(lambda: controller.status.state == MachineState.hold)
    assert controller.status.state == MachineState.hold

    await asyncio.wait_for(controller.resume(), timeout=_TIMEOUT)
    await _wait_until(lambda: controller.status.state != MachineState.hold)
    assert controller.status.state != MachineState.hold


# --------------------------------------------------------------------------- #
# Stop                                                                         #
# --------------------------------------------------------------------------- #
async def test_stop_arret_propre(controller: GrblController) -> None:
    """stop() arrête le job en cours et remet progress.running à False."""
    await asyncio.wait_for(controller.stop(), timeout=_TIMEOUT)
    await _wait_until(lambda: controller.progress.running is False)
    assert controller.progress.running is False


async def test_start_job_stoppable_en_cours(controller: GrblController) -> None:
    """RÉGRESSION sécurité : un job lancé via start_job (tâche de fond) doit
    pouvoir être interrompu par stop() AVANT sa fin.

    Reproduit le scénario réel : pendant une gravure, l'utilisateur presse Stop.
    Le job tourne en tâche de fond (start_job rend la main immédiatement), donc
    stop() est bien pris en compte en cours d'exécution.
    """
    # Job long (~300 mouvements ; le simulateur ~5 ms/mouvement -> ~1,5 s).
    gcode = ["M4 S0"] + [f"G1 X{i % 40}.000 Y0.000 F1000 S400" for i in range(300)] + ["M5"]
    total = len([g for g in gcode if g.strip()])

    await controller.start_job(gcode, home_before=False)
    # start_job NE BLOQUE PAS : le job démarre en tâche de fond.
    await _wait_until(lambda: controller.progress.running is True)
    assert controller.progress.running is True

    # Stop en pleine exécution.
    await asyncio.wait_for(controller.stop(), timeout=_TIMEOUT)
    await _wait_until(lambda: controller.progress.running is False)
    assert controller.progress.running is False
    assert controller._abort is True
    # Le job a réellement été interrompu (toutes les lignes n'ont pas été gravées).
    assert controller.progress.line < total


# --------------------------------------------------------------------------- #
# Jog                                                                          #
# --------------------------------------------------------------------------- #
async def test_jog_deplacement(controller: GrblController) -> None:
    """jog() envoie un déplacement relatif accepté par le simulateur."""
    # On home d'abord pour partir d'une position connue (0,0,0).
    await asyncio.wait_for(controller.home(), timeout=_TIMEOUT)
    await asyncio.wait_for(controller.jog(dx=5.0, dy=0.0, feed=1000), timeout=_TIMEOUT)
    # Le simulateur reflète le déplacement ; on attend que X bouge.
    await _wait_until(lambda: abs(controller.status.mpos[0] - 5.0) < 0.01)
    assert controller.status.mpos[0] == pytest.approx(5.0, abs=0.01)
