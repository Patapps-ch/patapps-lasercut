"""Rotation des éléments par quarts de tour horaires : gravure et découpe alignées."""

from __future__ import annotations

import base64
import io
import re

import numpy as np
from PIL import Image

from app.engine import sources
from app.engine.job import build_job
from app.models import JobSpec, Layer, LayerCutShape, LayerKind, LayerOp, Placement


def _left_black(w: int = 80, h: int = 40) -> bytes:
    """Image paysage w×h, quart GAUCHE noir (repère d'orientation)."""
    arr = np.full((h, w), 255, np.uint8)
    arr[:, : w // 4] = 0
    buf = io.BytesIO()
    Image.fromarray(arr, "L").save(buf, "PNG")
    return buf.getvalue()


def test_quarts_de_tour() -> None:
    assert [sources.quarter_turns(a) for a in (0, 90, 180, 270, 360, -90, 89)] == [0, 1, 2, 3, 0, 3, 1]


def test_rendu_tourne_dans_le_sens_horaire() -> None:
    img = sources.rasterize_source(_left_black(), LayerKind.raster, px_w=40, px_h=80, rotation_deg=90)
    arr = np.array(img.convert("L"))
    assert arr.shape == (80, 40)  # portrait après un quart de tour
    # Sens horaire : le bord GAUCHE (noir) passe en HAUT.
    assert arr[:10].mean() < 60
    assert arr[-10:].mean() > 200


def test_contour_tourne_aligne_sur_l_emprise() -> None:
    # Emprise finale portrait 20×40 au coin (10,10) ; le quart noir (gauche) passe en HAUT.
    polys = sources.layer_contours(
        _left_black(), LayerKind.raster, cut_shape=LayerCutShape.silhouette,
        x_mm=10, y_mm=10, width_mm=20, height_mm=40, rotation_deg=90,
    )
    xs = [x for p in polys for x, _ in p]
    ys = [y for p in polys for _, y in p]
    assert 9.5 <= min(xs) and max(xs) <= 30.5  # toute la largeur
    assert min(ys) > 38  # seulement le haut (le quart noir), ~ y 40..50
    assert max(ys) <= 50.5


def _burn_points(gcode: list[str]) -> list[tuple[float, float]]:
    pts, x, y = [], 0.0, 0.0
    for ln in gcode:
        mx, my = re.search(r"X([-\d.]+)", ln), re.search(r"Y([-\d.]+)", ln)
        if mx:
            x = float(mx.group(1))
        if my:
            y = float(my.group(1))
        if ln.startswith("G1") and re.search(r"S([1-9]\d*)", ln):
            pts.append((x, y))
    return pts


def test_gravure_et_decoupe_tournees_coincident() -> None:
    b64 = base64.b64encode(_left_black()).decode()
    pl = Placement(x_mm=10, y_mm=10, width_mm=20, height_mm=40, rotation_deg=90)
    g_eng, _ = build_job(JobSpec(layers=[Layer(data_b64=b64, placement=pl)]))
    ys = [y for _, y in _burn_points(g_eng)]
    assert min(ys) > 38  # la gravure aussi n'occupe que le haut
    g_cut, _ = build_job(JobSpec(layers=[Layer(data_b64=b64, op=LayerOp.cut, placement=pl)]))
    assert g_cut  # la découpe tournée se prépare sans erreur (dans la plaque)


def test_rotation_non_multiple_de_90_refusee() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Placement(rotation_deg=45)
    assert Placement(rotation_deg=270).rotation_deg == 270
