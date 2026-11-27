"""Pochoir : ponts qui traversent le trait de la lettre pour retenir les îlots."""

from __future__ import annotations

import base64
import io

import numpy as np
from PIL import Image

from app.engine.contour import image_to_contours
from app.engine.job import build_job
from app.engine.vector import _point_in_polygon
from app.models import CutParams, JobSpec, Layer, LayerOp, Placement


def _letter_o() -> bytes:
    yy, xx = np.mgrid[0:200, 0:200]
    r = np.hypot(xx - 100, yy - 100)
    arr = np.full((200, 200), 255, np.uint8)
    arr[(r <= 80) & (r >= 45)] = 0  # « O » noir : l'anneau est découpé, le centre est un îlot
    buf = io.BytesIO()
    Image.fromarray(arr, "L").save(buf, "PNG")
    return buf.getvalue()


def test_sans_ponts_l_ilot_est_encercle() -> None:
    polys = image_to_contours(_letter_o(), x_mm=0, y_mm=0, width_mm=40, height_mm=40)
    assert any(_point_in_polygon((20.0, 20.0), p) for p in polys)  # l'îlot tomberait


def test_avec_ponts_l_ilot_reste_relie_a_la_plaque() -> None:
    polys = image_to_contours(_letter_o(), x_mm=0, y_mm=0, width_mm=40, height_mm=40,
                              stencil_bridges=2, bridge_mm=1.5)
    # Aucun tracé fermé n'encercle plus le centre : il reste attaché par les ponts.
    assert not any(_point_in_polygon((20.0, 20.0), p) for p in polys)
    assert len(polys) == 2  # la lettre est coupée en deux morceaux (gauche / droite)


def test_job_pochoir() -> None:
    layer = Layer(data_b64=base64.b64encode(_letter_o()).decode(), op=LayerOp.cut,
                  placement=Placement(x_mm=30, y_mm=30, width_mm=40, height_mm=40))
    g, prep = build_job(JobSpec(layers=[layer],
                                cut=CutParams(passes=1, tabs=2, tab_width_mm=1.5, tabs_target="islands")))
    assert g and not any("Aucun pont" in w for w in prep.warnings)
