"""Ordre et garde-fous du job : gravure AVANT découpe, trou global, mode auto, plateau."""

from __future__ import annotations

import base64
import io

import numpy as np
import pytest
from PIL import Image

from app.engine.job import build_job
from app.models import (
    CutParams,
    EngraveParams,
    HoleKind,
    HoleSpec,
    JobSpec,
    LaserMode,
    Layer,
    LayerCutShape,
    LayerOp,
    Placement,
    TextSpec,
)

ENGRAVE_F = 2900  # vitesses distinctes pour reconnaître gravure / découpe
CUT_F = 333


def _png() -> str:
    arr = np.full((30, 30), 255, np.uint8)
    arr[8:22, 8:22] = 0
    buf = io.BytesIO()
    Image.fromarray(arr, "L").save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _spec(**kw) -> JobSpec:
    base = dict(
        params=EngraveParams(speed=ENGRAVE_F),
        cut=CutParams(speed=CUT_F, passes=1),
    )
    base.update(kw)
    return JobSpec(**base)


def _idx(gcode: list[str], feed: int) -> list[int]:
    return [i for i, ln in enumerate(gcode) if f"F{feed}" in ln]


def test_texte_grave_avant_les_decoupes() -> None:
    layer = Layer(data_b64=_png(), op=LayerOp.cut, cut_shape=LayerCutShape.rect,
                  placement=Placement(x_mm=10, y_mm=10, width_mm=30, height_mm=30))
    g, _ = build_job(_spec(layers=[layer], text=TextSpec(text="AB", x_mm=12, y_mm=12, height_mm=8)))
    eng, cut = _idx(g, ENGRAVE_F), _idx(g, CUT_F)
    assert eng and cut
    # Toute la gravure (ici le texte) est terminée avant la première découpe.
    assert max(eng) < min(cut)


def test_trou_global_ignore_sans_decoupe() -> None:
    layer = Layer(data_b64=_png(), op=LayerOp.engrave,
                  placement=Placement(x_mm=10, y_mm=10, width_mm=30, height_mm=30))
    g, prep = build_job(_spec(layers=[layer], hole=HoleSpec(kind=HoleKind.round, x_mm=25, y_mm=35)))
    assert not _idx(g, CUT_F)
    assert any("Trou d'accroche ignoré" in w for w in prep.warnings)


def test_trou_global_avant_le_contour() -> None:
    layer = Layer(data_b64=_png(), op=LayerOp.cut, cut_shape=LayerCutShape.rect,
                  placement=Placement(x_mm=10, y_mm=10, width_mm=30, height_mm=30))
    hole = HoleSpec(kind=HoleKind.round, x_mm=25, y_mm=35, diameter_mm=3)
    g, _ = build_job(_spec(layers=[layer], hole=hole))
    # Le premier tracé découpé est le petit trou (autour de x=25), pas le rectangle (x=10..40).
    first_cut = g[min(_idx(g, CUT_F))]
    x = float(first_cut.split("X")[1].split()[0])
    assert 22 < x < 28


def test_mode_auto_en_decoupe_devient_m4() -> None:
    layer = Layer(data_b64=_png(), op=LayerOp.cut, cut_shape=LayerCutShape.rect,
                  placement=Placement(x_mm=10, y_mm=10, width_mm=30, height_mm=30))
    g, _ = build_job(_spec(layers=[layer], cut=CutParams(speed=CUT_F, laser_mode=LaserMode.auto)))
    assert "auto" not in [ln.strip() for ln in g]
    assert "M4" in [ln.strip() for ln in g]


def test_decoupe_qui_sort_du_plateau_refusee() -> None:
    layer = Layer(data_b64=_png(), op=LayerOp.cut, cut_shape=LayerCutShape.rect,
                  placement=Placement(x_mm=0, y_mm=0, width_mm=20, height_mm=20))
    with pytest.raises(ValueError, match="sort du plateau"):
        build_job(_spec(layers=[layer], cut=CutParams(speed=CUT_F, margin_mm=3)))


def test_gravure_bidir_collee_au_bord_reste_dans_le_plateau() -> None:
    layer = Layer(data_b64=_png(), placement=Placement(x_mm=0, y_mm=0, width_mm=20, height_mm=20))
    params = EngraveParams(speed=ENGRAVE_F, bidirectional=True, bidir_offset_mm=-0.3)
    g, prep = build_job(JobSpec(layers=[layer], params=params))
    assert prep.bbox_mm[0] >= 0.0
