"""Découpe silhouette : les trous intérieurs (anneau, lettre « O ») sont découpés."""

from __future__ import annotations

import io

import numpy as np
from PIL import Image

from app.engine.contour import image_to_contours
from app.engine.job import _order_cut_paths, _polygon_area


def _png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr, "L").save(buf, "PNG")
    return buf.getvalue()


def _donut() -> bytes:
    yy, xx = np.mgrid[0:200, 0:200]
    r = np.hypot(xx - 100, yy - 100)
    arr = np.full((200, 200), 255, np.uint8)
    arr[(r <= 80) & (r >= 40)] = 0  # anneau noir, trou blanc au centre
    return _png(arr)


def test_anneau_donne_contour_exterieur_et_trou() -> None:
    polys = image_to_contours(_donut(), x_mm=0, y_mm=0, width_mm=40, height_mm=40)
    assert len(polys) == 2
    areas = sorted(_polygon_area(p) for p in polys)
    # trou ~ pi*8² = 201 mm², extérieur ~ pi*16² = 804 mm²
    assert 150 < areas[0] < 260
    assert 700 < areas[1] < 900


def test_trou_decoupe_avant_la_piece() -> None:
    polys = image_to_contours(_donut(), x_mm=0, y_mm=0, width_mm=40, height_mm=40)
    ordered = _order_cut_paths(polys)
    assert _polygon_area(ordered[0]) < _polygon_area(ordered[-1])


def test_option_desactivable_et_poussieres_ignorees() -> None:
    assert len(image_to_contours(_donut(), x_mm=0, y_mm=0, width_mm=40, height_mm=40,
                                 inner_holes=False)) == 1
    arr = np.full((200, 200), 255, np.uint8)
    arr[20:180, 20:180] = 0
    arr[100, 100] = 255  # poussière blanche d'un pixel dans un carré plein
    assert len(image_to_contours(_png(arr), x_mm=0, y_mm=0, width_mm=40, height_mm=40)) == 1
