"""Tests des formes de contour paramétriques (TagShape : rect arrondi / cercle / pilule)."""

from __future__ import annotations

import math

from app.engine.job import build_job
from app.engine.vector import rounded_rect_path
from app.models import CutParams, HoleSpec, JobSpec, Placement


def test_rounded_rect_bbox() -> None:
    """Le rectangle arrondi occupe exactement l'emprise (x0,y0)-(x0+w,y0+h)."""
    p = rounded_rect_path(10, 20, 40, 30, 5)
    assert p[0] == p[-1]
    xs = [x for x, _ in p]
    ys = [y for _, y in p]
    assert abs(min(xs) - 10) < 0.05 and abs(max(xs) - 50) < 0.05
    assert abs(min(ys) - 20) < 0.05 and abs(max(ys) - 50) < 0.05


def test_rounded_rect_devient_cercle() -> None:
    """Carré + rayon = demi-côté -> cercle (points équidistants du centre)."""
    p = rounded_rect_path(0, 0, 20, 20, 10)
    for x, y in p:
        assert abs(math.hypot(x - 10, y - 10) - 10) < 0.2


def test_job_tagshape_sans_image() -> None:
    """Une étiquette (rounded_rect) se découpe SANS image, avec marge et œillet."""
    spec = JobSpec(
        op="cut",
        placement=Placement(x_mm=20, y_mm=20, width_mm=40, height_mm=30),
        cut=CutParams(shape="rounded_rect", margin_mm=4, corner_radius_mm=5, power=100, speed=300, passes=1),
        hole=HoleSpec(kind="round", x_mm=40, y_mm=52, diameter_mm=4),
    )
    g, prepared = build_job(spec)
    assert "M3" in "\n".join(g)  # découpe
    assert prepared.line_count > 0
    x0, _, x1, _ = prepared.bbox_mm
    # Emprise du dessin = [20..60] en X ; +4 mm de marge -> déborde des deux côtés.
    assert x0 < 20.0 and x1 > 60.0


def test_circle_circonscrit_les_coins() -> None:
    """La forme « cercle » est CIRCONSCRITE : Ø = diagonale de l'emprise (n'en rogne pas les coins)."""
    spec = JobSpec(
        op="cut",
        placement=Placement(x_mm=20, y_mm=20, width_mm=40, height_mm=20),
        cut=CutParams(shape="circle", margin_mm=0, power=100, speed=300, passes=1),
    )
    _, prepared = build_job(spec)
    x0, y0, x1, y1 = prepared.bbox_mm
    diag = math.hypot(40, 20)  # ~44.7 mm
    # Le cercle a pour diamètre la diagonale -> son emprise ≈ diag × diag.
    assert abs((x1 - x0) - diag) < 1.0
    assert abs((y1 - y0) - diag) < 1.0
