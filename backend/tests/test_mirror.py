"""Option MIROIR : gravure de la face arrière (acrylique éclairé par la tranche)."""

from __future__ import annotations

import base64
import io
import re

import numpy as np
from PIL import Image

from app.engine.job import build_job
from app.models import JobSpec, Layer, LayerCutShape, LayerOp, Placement

_BURN = re.compile(r"^G1 X([-\d.]+).* S([1-9]\d*)")


def _left_black_png() -> str:
    arr = np.full((40, 40), 255, np.uint8)
    arr[:, :10] = 0  # quart GAUCHE noir
    buf = io.BytesIO()
    Image.fromarray(arr, "L").save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _burn_xs(gcode: list[str]) -> list[float]:
    return [float(m.group(1)) for ln in gcode if (m := _BURN.match(ln))]


def test_mirror_flips_engraving_within_composition() -> None:
    pl = Placement(x_mm=10, y_mm=10, width_mm=40, height_mm=40)
    layer = Layer(data_b64=_left_black_png(), placement=pl)
    g_norm, _ = build_job(JobSpec(layers=[layer]))
    g_mir, _ = build_job(JobSpec(layers=[layer], mirror=True))
    xs_n, xs_m = _burn_xs(g_norm), _burn_xs(g_mir)
    # Normal : encre à gauche (10..20) ; miroir : à droite (40..50), même emprise.
    assert max(xs_n) <= 25
    assert min(xs_m) >= 35
    assert max(xs_m) <= 50.01


def test_mirror_moves_cuts_across_axis() -> None:
    png = _left_black_png()
    # Deux découpes rectangulaires de HAUTEURS différentes pour les distinguer.
    a = Layer(data_b64=png, op=LayerOp.cut, cut_shape=LayerCutShape.rect,
              placement=Placement(x_mm=0, y_mm=0, width_mm=10, height_mm=10))
    b = Layer(data_b64=png, op=LayerOp.cut, cut_shape=LayerCutShape.rect,
              placement=Placement(x_mm=50, y_mm=0, width_mm=10, height_mm=20))
    g, _ = build_job(JobSpec(layers=[a, b], mirror=True, return_home=False))
    pts = [(float(m.group(1)), float(m.group(2)))
           for ln in g if (m := re.match(r"^G[01] X([-\d.]+) Y([-\d.]+)", ln))]
    right = [y for x, y in pts if 49.99 <= x <= 60.01]
    left = [y for x, y in pts if -0.01 <= x <= 10.01]
    # Emprise 0..60 -> axe 60 : le rectangle bas (a, h=10) passe à droite,
    # le haut (b, h=20) passe à gauche.
    assert max(right) <= 10.01
    assert max(left) >= 19.99


def test_no_mirror_is_unchanged_by_default() -> None:
    layer = Layer(data_b64=_left_black_png(), placement=Placement(x_mm=10, y_mm=10, width_mm=40, height_mm=40))
    assert build_job(JobSpec(layers=[layer]))[0] == build_job(JobSpec(layers=[layer], mirror=False))[0]


def test_mirror_retourne_aussi_le_texte() -> None:
    from app.models import TextSpec

    layer = Layer(data_b64=_left_black_png(), placement=Placement(x_mm=10, y_mm=10, width_mm=40, height_mm=40))
    text = TextSpec(text="L", x_mm=12, y_mm=60, height_mm=10)
    g_norm, _ = build_job(JobSpec(layers=[layer], text=text))
    g_mir, prep = build_job(JobSpec(layers=[layer], text=text, mirror=True))
    # Lignes du texte (y >= 60) : brûlées près de x=12 normalement, près de 48 en miroir (axe 60).
    def text_xs(g: list[str]) -> list[float]:
        xs, y = [], 0.0
        for ln in g:
            m = re.search(r"Y([-\d.]+)", ln)
            if m:
                y = float(m.group(1))
            b = _BURN.match(ln)
            if b and y >= 59:
                xs.append(float(b.group(1)))
        return xs
    assert max(text_xs(g_norm)) < 25
    assert min(text_xs(g_mir)) > 35
    assert not any("PAS miroité" in w for w in prep.warnings)
