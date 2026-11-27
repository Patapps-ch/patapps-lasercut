"""Garde-fous ajoutés après la revue de sécurité finale."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.api.ws import _off_bed
from app.engine.job import build_job
from app.grbl.controller import GrblController
from app.grbl.simulator import GrblSimulator
from app.models import ConnectionConfig, JobSpec, Layer, LayerKind, LayerOp, MachineState, Placement, TransportType
from app.presets.service import PresetService

SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 40 40">'
    b'<rect x="5" y="5" width="30" height="30" fill="black"/></svg>'
)


def test_off_bed_accepte_un_programme_dans_le_plateau() -> None:
    assert _off_bed(["G21 G90", "G0 X0 Y0", "G1 X100 Y100 S100", "M5"]) is None


@pytest.mark.parametrize("move", ["G1 X120 Y10 S100", "G1 X10 Y-3 S100", "G0 X50 Y101"])
def test_off_bed_refuse_ce_qui_sort(move: str) -> None:
    err = _off_bed(["G21 G90", "G0 X1 Y1", move, "M5"])
    assert err is not None and "plateau" in err


def test_element_qui_depasse_du_plateau_refuse() -> None:
    import base64

    spec = JobSpec(
        layers=[
            Layer(
                data_b64=base64.b64encode(SVG).decode(),
                kind=LayerKind.svg,
                op=LayerOp.engrave,
                name="logo",
                placement=Placement(x_mm=80, y_mm=10, width_mm=40, height_mm=40),
            )
        ]
    )
    with pytest.raises(ValueError, match="dépasse du plateau"):
        build_job(spec)


def test_preset_perso_invalide_ignore_seul(tmp_path: Path) -> None:
    builtin = Path(__file__).resolve().parents[1] / "app" / "presets" / "materials.json"
    good = {
        "id": "perso-ok", "name": "OK", "category": "Bois", "thickness_mm": 3.0,
        "ops": [{"kind": "engrave", "power": 30, "speed": 3000}],
    }
    bad = {**good, "id": "perso-ko", "ops": [{"kind": "engrave", "power": 999, "speed": 3000}]}
    custom = tmp_path / "custom_presets.json"
    custom.write_text(json.dumps([good, bad]), encoding="utf-8")
    ids = {p.id for p in PresetService(builtin_path=builtin, custom_path=custom).list()}
    assert "perso-ok" in ids and "perso-ko" not in ids
    assert custom.exists()  # pas de mise en quarantaine du fichier entier


@pytest.mark.asyncio
async def test_liaison_fermee_par_la_machine_annoncee() -> None:
    sim = GrblSimulator(host="127.0.0.1", port=0)
    port = await sim.start()
    c = GrblController()
    q = c.subscribe()
    try:
        await asyncio.wait_for(
            c.connect(ConnectionConfig(transport=TransportType.tcp, host="127.0.0.1", port=port)), 8
        )
        await sim.stop()  # la machine ferme la connexion
        loop = asyncio.get_event_loop()
        deadline = loop.time() + 8
        seen = []
        while loop.time() < deadline:
            try:
                seen.append(await asyncio.wait_for(q.get(), 0.2))
            except TimeoutError:
                pass
            if any(e.get("type") == "connection" and e.get("connected") is False for e in seen):
                break
        assert any(e.get("type") == "connection" and e.get("connected") is False for e in seen)
        assert c.status.state == MachineState.disconnected
    finally:
        await asyncio.wait_for(c.disconnect(), 8)


def test_mode_bureau_refuse_un_autre_nom_d_hote() -> None:
    """Protection DNS rebinding : en mode bureau, seul 127.0.0.1/localhost répond."""
    import os
    import subprocess
    import sys

    code = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "c = TestClient(app, base_url='http://127.0.0.1')\n"
        "assert c.get('/api/health').status_code == 200\n"
        "assert c.get('/api/health', headers={'host': 'evil.example'}).status_code == 400\n"
    )
    env = {**os.environ, "LASERCUT_DESKTOP": "1"}
    r = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1],
                       env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
