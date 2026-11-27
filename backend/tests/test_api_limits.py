"""Tests de validation des bornes, du store LRU et des limites de taille API."""

from __future__ import annotations

import base64
import io

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from app.api.rest import GcodeStore, _decode_image_b64
from app.main import app
from app.models import (
    CutParams,
    EngraveParams,
    HoleSpec,
    ImageAdjust,
    JobSpec,
    Layer,
    Placement,
    TestBidirSpec as BidirSpec,
    TestFocusSpec as FocusSpec,
    TestGridSpec as GridSpec,
    TestMinPowerSpec as MinPowerSpec,
)


@pytest.fixture
def client():
    """Client FastAPI avec lifespan activé (initialise app.state)."""
    with TestClient(app) as c:
        yield c


def _png_b64(color: int = 0, size: tuple[int, int] = (16, 16)) -> str:
    """Construit un PNG minimal encodé en base64."""
    buf = io.BytesIO()
    Image.new("L", size, color).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _valid_job_spec() -> dict:
    """Retourne un JobSpec JSON minimal valide."""
    return {
        "image_b64": _png_b64(),
        "placement": {"x_mm": 10.0, "y_mm": 10.0, "width_mm": 20.0, "height_mm": 20.0},
        "op": "engrave",
        "params": {"power": 60, "speed": 3000, "passes": 1, "line_interval_mm": 0.2},
        "s_max": 1000,
    }


# --------------------------------------------------------------------------- #
# Bornes de validation (/api/job/prepare + modèles)                           #
# --------------------------------------------------------------------------- #
def test_job_prepare_power_hors_bornes(client: TestClient) -> None:
    """params.power = 150 dépasse 100 % -> refus 422."""
    spec = _valid_job_spec()
    spec["params"]["power"] = 150
    resp = client.post("/api/job/prepare", json=spec)
    assert resp.status_code == 422


def test_job_prepare_line_interval_nul(client: TestClient) -> None:
    """params.line_interval_mm = 0 est interdit -> refus 422."""
    spec = _valid_job_spec()
    spec["params"]["line_interval_mm"] = 0
    resp = client.post("/api/job/prepare", json=spec)
    assert resp.status_code == 422


def test_job_prepare_width_nan(client: TestClient) -> None:
    """placement.width_mm = 'NaN' est refusé (allow_inf_nan=False) -> 422."""
    spec = _valid_job_spec()
    spec["placement"]["width_mm"] = "NaN"
    resp = client.post("/api/job/prepare", json=spec)
    assert resp.status_code == 422


def test_models_refusent_nan_et_inf() -> None:
    """Les modèles rejettent directement float('nan') et float('inf')."""
    with pytest.raises(ValidationError):
        Placement(width_mm=float("nan"))
    with pytest.raises(ValidationError):
        Placement(height_mm=float("inf"))


def test_models_defauts_respectent_bornes() -> None:
    """Aucune valeur par défaut des modèles ne viole ses propres bornes."""
    ImageAdjust()
    Placement()
    EngraveParams()
    CutParams()
    HoleSpec()
    Layer(data_b64=_png_b64())
    JobSpec()
    GridSpec()
    BidirSpec()
    MinPowerSpec()
    FocusSpec()


# --------------------------------------------------------------------------- #
# GcodeStore (LRU borné à 12 entrées)                                         #
# --------------------------------------------------------------------------- #
def test_gcode_store_borne_et_lru() -> None:
    """Après 20 insertions len==12, la plus ancienne sort et une clé lue survit."""
    store = GcodeStore()
    for i in range(20):
        store[f"job-{i}"] = [f"G0 X{i}"]

    assert len(store) == 12
    assert "job-0" not in store
    assert store.get("job-0") is None
    assert "job-7" not in store
    assert "job-8" in store
    assert "job-19" in store

    # Lecture récente de la clé la plus ancienne restante ("job-8") -> elle survit.
    assert store.get("job-8") == ["G0 X8"]
    store["job-20"] = ["G0 X20"]

    assert len(store) == 12
    assert "job-8" in store
    assert "job-9" not in store
    assert "job-20" in store


# --------------------------------------------------------------------------- #
# Limites de taille (_decode_image_b64, trame > 40 Mpx, PIL MAX_IMAGE_PIXELS) #
# --------------------------------------------------------------------------- #
def test_decode_image_b64_trop_volumineux() -> None:
    """_decode_image_b64 refuse une chaîne de 60 millions de caractères (413)."""
    huge = "A" * 60_000_000
    with pytest.raises(HTTPException) as exc_info:
        _decode_image_b64(huge)
    assert exc_info.value.status_code == 413
    assert "40 Mo" in str(exc_info.value.detail)


def test_image_process_refuse_trame_trop_grande(client: TestClient) -> None:
    """Une trame > 40 Mpx (ex. 500x500 mm à 0.02 mm = 625 Mpx) renvoie 400."""
    payload = {
        "image_b64": _png_b64(),
        "width_mm": 500.0,
        "height_mm": 500.0,
        "line_interval_mm": 0.02,
    }
    resp = client.post("/api/image/process", json=payload)
    assert resp.status_code == 400
    assert "trop grande" in resp.json()["detail"]


def test_layer_process_refuse_trame_trop_grande(client: TestClient) -> None:
    """/api/layer/process refuse également une trame dépassant 40 Mpx (400)."""
    payload = {
        "data_b64": _png_b64(),
        "kind": "raster",
        "width_mm": 500.0,
        "height_mm": 500.0,
        "line_interval_mm": 0.02,
    }
    resp = client.post("/api/layer/process", json=payload)
    assert resp.status_code == 400
    assert "trop grande" in resp.json()["detail"]


def test_pil_max_image_pixels_configure() -> None:
    """Le plafond PIL contre les bombes de décompression est bien posé."""
    assert Image.MAX_IMAGE_PIXELS == 80_000_000
