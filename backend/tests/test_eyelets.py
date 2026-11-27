"""Tests des œillets auto (1 trou d'accroche par objet séparé)."""

from __future__ import annotations

import base64
import io

from PIL import Image, ImageDraw

from app.engine.eyelets import detect_object_eyelets
from app.engine.job import build_job
from app.models import CutParams, JobSpec, OpKind, Placement


def _two_blobs() -> Image.Image:
    im = Image.new("L", (200, 100), 255)  # blanc = fond
    d = ImageDraw.Draw(im)
    d.rectangle([20, 20, 80, 80], fill=0)  # objet gauche
    d.rectangle([120, 20, 180, 80], fill=0)  # objet droit
    return im


def test_two_objects_two_eyelets() -> None:
    holes = detect_object_eyelets(
        _two_blobs(), x_mm=0, y_mm=0, width_mm=100, height_mm=50,
        diameter_mm=2, ring_mm=2, threshold=250,
    )
    assert len(holes) == 2
    assert all(len(h) > 8 for h in holes)  # cercles fermés
    cx = sorted(sum(x for x, _ in h) / len(h) for h in holes)
    assert abs(cx[0] - 25) < 6 and abs(cx[1] - 75) < 6  # centres des 2 blobs
    cy = [sum(y for _, y in h) / len(h) for h in holes]
    assert all(y > 25 for y in cy)  # dans la moitié HAUTE (accroche)


def test_layer_auto_eyelet_per_element() -> None:
    """L'œillet auto est PAR calque : activé sur le calque -> trous ajoutés."""
    buf = io.BytesIO()
    _two_blobs().save(buf, "PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    pl = Placement(x_mm=0, y_mm=0, width_mm=100, height_mm=50)
    from app.models import Layer, LayerOp

    off, _ = build_job(
        JobSpec(layers=[Layer(data_b64=b64, op=LayerOp.cut, placement=pl, auto_eyelet=False)])
    )
    on, _ = build_job(
        JobSpec(
            layers=[
                Layer(
                    data_b64=b64,
                    op=LayerOp.cut,
                    placement=pl,
                    auto_eyelet=True,
                    auto_eyelet_diameter_mm=2,
                    auto_eyelet_ring_mm=2,
                )
            ]
        )
    )
    assert len(on) > len(off)  # 2 objets -> 2 œillets ajoutés


def test_job_auto_eyelet_adds_holes() -> None:
    buf = io.BytesIO()
    _two_blobs().save(buf, "PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    pl = Placement(x_mm=0, y_mm=0, width_mm=100, height_mm=50)
    g_off, _ = build_job(JobSpec(image_b64=b64, op=OpKind.cut, placement=pl, cut=CutParams()))
    g_on, _ = build_job(
        JobSpec(
            image_b64=b64,
            op=OpKind.cut,
            placement=pl,
            cut=CutParams(auto_eyelet=True, auto_eyelet_diameter_mm=2, auto_eyelet_ring_mm=2),
        )
    )
    assert len(g_on) > len(g_off)  # les œillets ajoutent des tracés
