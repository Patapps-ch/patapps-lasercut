"""Cache des aperçus : une requête identique est servie sans recalcul."""

from __future__ import annotations

import base64
import io
import time

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app


def test_apercu_identique_servi_depuis_le_cache() -> None:
    yy, xx = np.mgrid[0:600, 0:600]
    arr = ((np.sin(xx / 9) + np.cos(yy / 13)) * 60 + 128).clip(0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, "L").save(buf, "PNG")
    body = {"data_b64": base64.b64encode(buf.getvalue()).decode(), "kind": "raster",
            "width_mm": 60, "height_mm": 60, "line_interval_mm": 0.1}
    with TestClient(app) as c:
        t0 = time.perf_counter()
        r1 = c.post("/api/layer/process", json=body)
        t1 = time.perf_counter()
        r2 = c.post("/api/layer/process", json=body)
        t2 = time.perf_counter()
        assert r1.status_code == r2.status_code == 200
        assert r1.json() == r2.json()
        assert (t2 - t1) < (t1 - t0) / 3  # le second est servi depuis le cache
        body["line_interval_mm"] = 0.12  # réglage différent : recalculé
        assert c.post("/api/layer/process", json=body).json()["px_w"] != r1.json()["px_w"]
