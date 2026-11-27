"""Tests de la gravure RELIEF multi-couches (relief 3D + lithophane)."""

from __future__ import annotations

import base64
import io

import numpy as np
from PIL import Image

from app.engine import relief
from app.engine.job import build_job
from app.models import EngraveParams, JobSpec, Layer, LayerEngraveMode, Placement


def _grad_png_b64() -> str:
    arr = np.tile(np.linspace(0, 255, 50, dtype=np.uint8), (50, 1))
    buf = io.BytesIO()
    Image.fromarray(arr, "L").save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def test_relief_more_levels_more_gcode() -> None:
    gray = np.tile(np.linspace(0, 255, 40, dtype=np.uint8), (40, 1))
    p = EngraveParams()
    g4 = relief.relief_gcode(
        gray, origin_x=0, origin_y=0, line_interval_mm=1.0, params=p, s_max=1000,
        levels=4, deep_is_dark=True,
    )
    g8 = relief.relief_gcode(
        gray, origin_x=0, origin_y=0, line_interval_mm=1.0, params=p, s_max=1000,
        levels=8, deep_is_dark=True,
    )
    assert any(ln.startswith("G1") for ln in g4)
    assert len(g8) > len(g4)  # plus de couches = plus de passes = plus de gcode


def test_lithophane_differs_from_relief() -> None:
    # Moitié noire | moitié blanche : relief creuse le NOIR, lithophane le BLANC.
    arr = np.zeros((20, 20), np.uint8)
    arr[:, 10:] = 255
    p = EngraveParams()
    g_relief = relief.relief_gcode(
        arr, origin_x=0, origin_y=0, line_interval_mm=1.0, params=p, s_max=1000,
        levels=4, deep_is_dark=True,
    )
    g_litho = relief.relief_gcode(
        arr, origin_x=0, origin_y=0, line_interval_mm=1.0, params=p, s_max=1000,
        levels=4, deep_is_dark=False,
    )
    assert any(ln.startswith("G1") for ln in g_relief)
    assert any(ln.startswith("G1") for ln in g_litho)
    assert "\n".join(g_relief) != "\n".join(g_litho)  # côté creusé opposé


def _pass_count(gcode: list[str]) -> int:
    """Nombre de passes de gravure = nombre de mots de mode « M4 S0 » / « M3 S0 »."""
    return sum(1 for ln in gcode if ln.strip() in ("M4 S0", "M3 S0"))


def test_job_relief_makes_multiple_passes() -> None:
    b64 = _grad_png_b64()
    pl = Placement(x_mm=10, y_mm=10, width_mm=30, height_mm=30)
    g_norm, _ = build_job(
        JobSpec(layers=[Layer(data_b64=b64, engrave_mode=LayerEngraveMode.normal, placement=pl)])
    )
    g_relief, _ = build_job(
        JobSpec(
            layers=[
                Layer(
                    data_b64=b64,
                    engrave_mode=LayerEngraveMode.relief,
                    relief_levels=6,
                    placement=pl,
                )
            ]
        )
    )
    # Gravure normale = 1 passe ; relief = plusieurs couches cumulées.
    assert _pass_count(g_norm) == 1
    assert _pass_count(g_relief) >= 3


def test_preview_render_shape_and_modes() -> None:
    gray = np.tile(np.linspace(0, 255, 40, dtype=np.uint8), (40, 1))
    emboss = relief.preview_render(gray, levels=6, deep_is_dark=True)
    litho = relief.preview_render(gray, levels=6, deep_is_dark=False, lithophane=True)
    # RGB uint8, mêmes dimensions que l'entrée.
    assert emboss.shape == (40, 40, 3)
    assert emboss.dtype == np.uint8
    assert litho.shape == (40, 40, 3)
    # Emboss ombré ≠ rétroéclairé plat.
    assert not np.array_equal(emboss, litho)
    # L'emboss module la lumière (ressauts éclairés) → il n'est pas uniforme.
    assert int(emboss.max()) > int(emboss.min())
