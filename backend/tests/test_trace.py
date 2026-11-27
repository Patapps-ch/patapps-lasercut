"""Mode « tracé au trait » : le laser suit les traits au lieu de balayer la surface."""

from __future__ import annotations

import base64
import io

import ezdxf
from fastapi.testclient import TestClient

from app.engine.job import build_job
from app.main import app
from app.models import JobSpec, Layer, LayerEngraveMode, LayerKind, Placement


def _dxf_b64() -> str:
    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_circle((20, 20), radius=15)
    msp.add_line((5, 20), (35, 20))
    text = io.StringIO()
    doc.write(text)
    return base64.b64encode(text.getvalue().encode()).decode()


def _layer(mode: LayerEngraveMode) -> Layer:
    return Layer(data_b64=_dxf_b64(), kind=LayerKind.dxf, engrave_mode=mode,
                 placement=Placement(x_mm=10, y_mm=10, width_mm=30, height_mm=30))


def test_trace_bien_plus_court_que_le_balayage() -> None:
    g_trace, p_trace = build_job(JobSpec(layers=[_layer(LayerEngraveMode.trace)]))
    g_raster, p_raster = build_job(JobSpec(layers=[_layer(LayerEngraveMode.normal)]))
    assert any(ln.startswith("G1") and " S" in ln for ln in g_trace)
    assert len(g_trace) < len(g_raster) / 5
    assert p_trace.est_time_s < p_raster.est_time_s
    assert "M4" in [ln.strip().split()[0] for ln in g_trace if ln.strip()]


def test_apercu_trace() -> None:
    with TestClient(app) as c:
        r = c.post("/api/layer/process", json={
            "data_b64": _dxf_b64(), "kind": "dxf", "width_mm": 30, "height_mm": 30, "engrave_mode": "trace",
        })
        assert r.status_code == 200
        assert r.json()["px_w"] > 0
