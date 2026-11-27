"""Sécurité machine : le contrôleur coupe tout dès qu'une situation anormale survient.

Contre le simulateur GRBL (fixture ``grbl_sim``). Le simulateur n'émet jamais
d'erreur : on INJECTE les réponses machine (``error:N``, bannière de reset) dans
``_handle_line`` pendant un vrai streaming.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from app.grbl import controller as controller_mod
from app.grbl.controller import GrblController
from app.grbl.simulator import _WELCOME
from app.models import ConnectionConfig, TransportType

_TIMEOUT = 8.0


async def _wait_until(predicate, *, timeout: float = _TIMEOUT) -> None:
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("Condition non atteinte avant le timeout")


def _drain(q: asyncio.Queue) -> list[dict]:
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


def _messages(events: list[dict], kind: str) -> str:
    return " | ".join(str(e.get("message", "")) for e in events if e.get("type") == kind)


def _long_job(n: int = 20000) -> list[str]:
    return ["G21 G90 G94", "M4 S0"] + [f"G1 X{i % 90 + 1}.000 Y5.000 F3000 S500" for i in range(n)] + ["M5"]


@pytest_asyncio.fixture
async def ctrl(grbl_sim: tuple[str, int]) -> AsyncIterator[GrblController]:
    host, port = grbl_sim
    c = GrblController()
    await asyncio.wait_for(
        c.connect(ConnectionConfig(transport=TransportType.tcp, host=host, port=port)), timeout=_TIMEOUT
    )
    try:
        yield c
    finally:
        try:
            await asyncio.wait_for(c.disconnect(), timeout=_TIMEOUT)
        except Exception:
            pass


@pytest.mark.asyncio
async def test_erreur_grbl_pendant_job_coupe_tout(ctrl: GrblController) -> None:
    q = ctrl.subscribe()
    await ctrl.start_job(_long_job(), home_before=False)
    await _wait_until(lambda: ctrl.progress.running and ctrl.progress.line > 5)
    ctrl._handle_line("error:22")  # commande refusée par la machine
    await _wait_until(lambda: not ctrl.progress.running)
    assert ctrl.progress.line < ctrl.progress.total
    assert "refusé une commande" in _messages(_drain(q), "error")
    assert ctrl.status.homed is False


@pytest.mark.asyncio
async def test_redemarrage_machine_pendant_job_annule(ctrl: GrblController) -> None:
    q = ctrl.subscribe()
    await ctrl.start_job(_long_job(), home_before=False)
    await _wait_until(lambda: ctrl.progress.running and ctrl.progress.line > 5)
    ctrl._handle_line(_WELCOME)  # reboot inattendu de l'ESP32
    await _wait_until(lambda: not ctrl.progress.running)
    assert ctrl.progress.line < ctrl.progress.total
    assert "a redémarré pendant le job" in _messages(_drain(q), "error")


@pytest.mark.asyncio
async def test_homing_refuse_n_est_pas_marque_reussi(ctrl: GrblController) -> None:
    async def refuse(line: str) -> None:
        ctrl._handle_line("error:5")  # homing désactivé

    ctrl.send_line = refuse  # type: ignore[method-assign]
    assert await ctrl.home() is False
    assert ctrl.status.homed is False


@pytest.mark.asyncio
async def test_job_non_lance_si_homing_refuse(ctrl: GrblController) -> None:
    async def refuse_home() -> bool:
        return False

    ctrl.home = refuse_home  # type: ignore[method-assign]
    await ctrl.start_job(_long_job(50), home_before=True)
    await asyncio.wait_for(ctrl._job_task, timeout=_TIMEOUT)  # type: ignore[arg-type]
    assert ctrl.progress.line == 0
    assert ctrl.progress.running is False


@pytest.mark.asyncio
async def test_liaison_morte_interrompt_le_job(
    ctrl: GrblController, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(controller_mod, "_LINK_LOST_S", 0.3)
    ctrl._poll_task.cancel()  # plus aucun rapport d'état : liaison « morte »
    q = ctrl.subscribe()
    await ctrl.start_job(_long_job(200000), home_before=False)
    await _wait_until(lambda: not ctrl.progress.running and ctrl._job_task.done())  # type: ignore[union-attr]
    assert "Plus aucune nouvelle de la machine" in _messages(_drain(q), "error")


@pytest.mark.asyncio
async def test_ligne_trop_longue_refusee(ctrl: GrblController) -> None:
    q = ctrl.subscribe()
    await ctrl.start_job(["G21", "G1 X1 " + "Y1 " * 80], home_before=False)
    await asyncio.wait_for(ctrl._job_task, timeout=_TIMEOUT)  # type: ignore[arg-type]
    assert "trop longue" in _messages(_drain(q), "error")
    assert ctrl.progress.running is False


@pytest.mark.asyncio
async def test_action_refusee_pendant_un_job(ctrl: GrblController) -> None:
    q = ctrl.subscribe()
    await ctrl.start_job(_long_job(), home_before=False)
    await _wait_until(lambda: ctrl.progress.running)
    await ctrl.start_action("Homing", ctrl.home)
    assert "impossible" in _messages(_drain(q), "notice")
    await ctrl.stop()
    await _wait_until(lambda: not ctrl.progress.running)


@pytest.mark.asyncio
async def test_stop_oblige_a_refaire_le_homing(ctrl: GrblController) -> None:
    ctrl.status.homed = True
    await ctrl.start_job(_long_job(), home_before=False)
    await _wait_until(lambda: ctrl.progress.running)
    await ctrl.stop()
    await _wait_until(lambda: not ctrl.progress.running)
    assert ctrl.status.homed is False


@pytest.mark.asyncio
async def test_lecteur_survit_a_une_ligne_corrompue() -> None:
    class FakeTransport:
        async def read_lines(self):
            yield "<Run|MPos:1.0,2.x,0|FS:0,0>"  # rapport corrompu
            yield "<Idle|MPos:3.000,4.000,0.000|FS:0,0>"

    c = GrblController()
    c._transport = FakeTransport()  # type: ignore[assignment]
    await asyncio.wait_for(c._read_loop(), timeout=_TIMEOUT)
    # La ligne suivante a bien été traitée malgré la corruption.
    assert c.status.mpos[0] == pytest.approx(3.0)


@pytest.mark.asyncio
async def test_liaison_muette_hors_job_signalee(
    ctrl: GrblController, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(controller_mod, "_LINK_LOST_S", 0.2)
    q = ctrl.subscribe()
    # Simule une machine muette : les rapports d'état ne sont plus pris en compte.
    ctrl._apply_status = lambda status: None  # type: ignore[method-assign]
    await asyncio.sleep(1.0)
    assert "ne répond plus" in _messages(_drain(q), "error")


def _spy_lines(ctrl: GrblController) -> list[str]:
    sent: list[str] = []
    original = ctrl.send_line

    async def spy(line: str) -> None:
        sent.append(line)
        await original(line)

    ctrl.send_line = spy  # type: ignore[method-assign]
    return sent


@pytest.mark.asyncio
async def test_stop_pendant_l_attente_du_homing_n_envoie_pas_h(ctrl: GrblController) -> None:
    sent = _spy_lines(ctrl)
    ctrl._abort = True  # Stop reçu pendant l'attente de fin de mouvement
    assert await ctrl.home() is False
    assert "$H" not in sent


@pytest.mark.asyncio
async def test_stop_avant_demarrage_respecte_par_frame_et_run_job(ctrl: GrblController) -> None:
    sent = _spy_lines(ctrl)
    ctrl._abort = True
    await ctrl.frame((10, 10, 20, 20), 5, 3000)
    await ctrl.run_job(["G21", "G1 X5 Y5 F1000 S100"], home_before=False)
    assert sent == []


@pytest.mark.asyncio
async def test_homing_non_confirme_est_explique(ctrl: GrblController) -> None:
    q = ctrl.subscribe()

    async def no_wait(timeout: float = 60.0) -> None:
        return None

    ctrl._wait_idle = no_wait  # type: ignore[method-assign]
    ctrl._apply_status = lambda status: None  # type: ignore[method-assign]
    ctrl.status.state = controller_mod.MachineState.run  # bloquée en mouvement
    assert await ctrl.home() is False
    assert "Homing non confirmé" in _messages(_drain(q), "error")


@pytest.mark.asyncio
async def test_arrets_imbriques_ne_relachent_pas_la_garde(ctrl: GrblController) -> None:
    ctrl._halting = 1  # un premier arrêt est en cours
    await ctrl._halt_machine()  # un second se termine
    assert ctrl._halting == 1  # la garde du premier tient toujours
    ctrl._halting = 0
