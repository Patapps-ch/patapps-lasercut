"""Ponts de maintien : petites attaches non découpées sur les contours extérieurs."""

from __future__ import annotations

import math

from app.engine.vector import add_tabs


def _square(x: float, y: float, s: float) -> list[tuple[float, float]]:
    return [(x, y), (x + s, y), (x + s, y + s), (x, y + s), (x, y)]


def _length(paths: list[list[tuple[float, float]]]) -> float:
    return sum(math.dist(p[i], p[i + 1]) for p in paths for i in range(len(p) - 1))


def test_quatre_ponts_sur_un_carre() -> None:
    out = add_tabs([_square(0, 0, 20)], tabs=4, tab_width_mm=1.0)
    assert len(out) == 4
    assert abs(_length(out) - (80 - 4 * 1.0)) < 1e-6  # 4 ponts de 1 mm non découpés


def test_contour_interieur_et_trous_restent_entiers() -> None:
    hole = _square(9, 9, 2)
    outer = _square(0, 0, 20)
    inner = _square(5, 5, 4)  # ex. intérieur d'une lettre : doit tomber
    out = add_tabs([hole, inner, outer], tabs=3, tab_width_mm=1.0, holes=1)
    assert out[0] == hole
    assert inner in out
    assert abs(_length(out) - (8 + 16 + 80 - 3)) < 1e-6


def test_trace_ouvert_et_petite_piece_inchanges() -> None:
    open_path = [(0.0, 0.0), (10.0, 0.0)]
    tiny = _square(30, 30, 1)  # périmètre 4 mm < 4 ponts × 1 mm × 4
    assert add_tabs([open_path, tiny], tabs=4, tab_width_mm=1.0) == [open_path, tiny]


def test_aucun_pont_par_defaut() -> None:
    paths = [_square(0, 0, 20)]
    assert add_tabs(paths, tabs=0, tab_width_mm=1.0) == paths

def test_ilot_dans_un_trou_recoit_des_ponts() -> None:
    outer = _square(0, 0, 40)
    ring_hole = _square(10, 10, 20)  # trou (profondeur 1) : découpé entier
    island = _square(17, 17, 6)  # îlot dans le trou (profondeur 2) : une pièce, avec ponts
    out = add_tabs([outer, ring_hole, island], tabs=2, tab_width_mm=1.0)
    assert ring_hole in out
    assert island not in out  # il a été découpé en tronçons (ponts)
    assert len(out) == 2 + 1 + 2


def test_avertissement_si_aucun_pont_possible() -> None:
    import base64
    import io

    import numpy as np
    from PIL import Image

    from app.engine.job import build_job
    from app.models import CutParams, JobSpec, Layer, LayerOp, Placement

    arr = np.zeros((10, 10), np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, "L").save(buf, "PNG")
    layer = Layer(data_b64=base64.b64encode(buf.getvalue()).decode(), op=LayerOp.cut,
                  placement=Placement(x_mm=10, y_mm=10, width_mm=3, height_mm=3))
    _, prep = build_job(JobSpec(layers=[layer], cut=CutParams(tabs=8, tab_width_mm=2)))
    assert any("Aucun pont" in w for w in prep.warnings)
