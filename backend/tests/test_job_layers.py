"""Tests du mode multi-calques de build_job + rétro-compatibilité image unique."""

from __future__ import annotations

import base64
import io

from PIL import Image

from app.engine.job import build_job
from app.models import JobSpec, Layer, LayerKind, LayerOp, Placement

SVG_RECT = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 40 40">'
    b'<rect x="5" y="5" width="30" height="30" fill="black"/></svg>'
)


def _png_b64(color: int = 0, size: tuple[int, int] = (20, 20)) -> str:
    buf = io.BytesIO()
    Image.new("L", size, color).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_layers_two_engrave_raster() -> None:
    black = _png_b64(color=0)  # tout noir -> tout se grave
    spec = JobSpec(
        layers=[
            Layer(
                data_b64=black,
                kind=LayerKind.raster,
                op=LayerOp.engrave,
                placement=Placement(x_mm=5, y_mm=5, width_mm=20, height_mm=20),
            ),
            Layer(
                data_b64=black,
                kind=LayerKind.raster,
                op=LayerOp.engrave,
                placement=Placement(x_mm=40, y_mm=40, width_mm=20, height_mm=20),
            ),
        ]
    )
    gcode, prepared = build_job(spec)
    body = "\n".join(gcode)
    assert "G1" in body  # de la gravure
    x0, _y0, x1, _y1 = prepared.bbox_mm
    assert x0 <= 6 and x1 >= 55  # bbox couvre les deux calques (~5..60)


def test_layer_cut_svg_vector() -> None:
    svg_b64 = base64.b64encode(SVG_RECT).decode("ascii")
    spec = JobSpec(
        layers=[
            Layer(
                data_b64=svg_b64,
                kind=LayerKind.svg,
                op=LayerOp.cut,
                placement=Placement(x_mm=10, y_mm=10, width_mm=30, height_mm=30),
            )
        ]
    )
    gcode, prepared = build_job(spec)
    assert "G1" in "\n".join(gcode)  # tracé de découpe
    x0, _y0, x1, _y1 = prepared.bbox_mm
    assert x0 >= 9 and x1 <= 41  # le rect remplit ~[10..40]


def test_layer_engrave_cut_does_both() -> None:
    """Un calque engrave_cut produit la gravure ET la découpe de sa silhouette."""
    black = _png_b64(color=0)
    pl = Placement(x_mm=10, y_mm=10, width_mm=20, height_mm=20)
    g_engrave, _ = build_job(
        JobSpec(layers=[Layer(data_b64=black, op=LayerOp.engrave, placement=pl)])
    )
    g_cut, _ = build_job(JobSpec(layers=[Layer(data_b64=black, op=LayerOp.cut, placement=pl)]))
    g_both, _ = build_job(
        JobSpec(layers=[Layer(data_b64=black, op=LayerOp.engrave_cut, placement=pl)])
    )
    # Le combiné contient plus de lignes que chacun des modes seuls (gravure + découpe).
    assert len(g_both) > len(g_engrave)
    assert len(g_both) > len(g_cut)


def test_layer_cut_shapes_rect_and_circle() -> None:
    """Les formes rect / circle suivent l'emprise du calque, pas la silhouette."""
    from app.engine import sources
    from app.models import LayerCutShape

    data = base64.b64decode(_png_b64(color=0))
    for shape in (LayerCutShape.rect, LayerCutShape.circle):
        polys = sources.layer_contours(
            data, LayerKind.raster, cut_shape=shape,
            x_mm=10, y_mm=10, width_mm=30, height_mm=20,
        )
        assert len(polys) == 1
        xs = [x for x, _ in polys[0]]
        ys = [y for _, y in polys[0]]
        # Emprise = [10..40] × [10..30] (à l'arrondi près).
        assert abs(min(xs) - 10) < 0.6 and abs(max(xs) - 40) < 0.6
        assert abs(min(ys) - 10) < 0.6 and abs(max(ys) - 30) < 0.6


def test_backward_compat_single_image() -> None:
    spec = JobSpec(image_b64=_png_b64(color=0), placement=Placement(width_mm=20, height_mm=20))
    gcode, _prepared = build_job(spec)
    assert any(ln.startswith(("G0", "G1")) for ln in gcode)


def test_empty_job_warns() -> None:
    spec = JobSpec(layers=[])  # ni calque ni image
    _gcode, prepared = build_job(spec)
    assert prepared.warnings
