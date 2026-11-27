"""Import DXF -> raster (gravure) + polylignes mm (découpe vectorielle)."""

from __future__ import annotations

import io

import ezdxf
import numpy as np
from PIL import Image

from app.engine import dxf, sources
from app.models import LayerCutShape, LayerKind


def _make_dxf() -> bytes:
    """DXF de test : carré fermé 40×30, cercle, + un bloc inséré (explosion)."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (40, 0), (40, 30), (0, 30)], close=True)
    msp.add_circle((20, 15), radius=8)
    blk = doc.blocks.new(name="TRI")
    blk.add_lwpolyline([(0, 0), (3, 6), (6, 0)], close=True)
    msp.add_blockref("TRI", (5, 5))
    text = io.StringIO()
    doc.write(text)
    return text.getvalue().encode("utf-8")


def test_dxf_size_ratio() -> None:
    w, h = dxf.dxf_size(_make_dxf())
    assert abs(w - 40.0) < 1e-3
    assert abs(h - 30.0) < 1e-3


def test_dxf_contours_fill_placement_no_yflip() -> None:
    # DXF y-haut : le bord BAS du dessin (y=0) reste en bas du placement (y_mm).
    polys = dxf.dxf_to_contours(_make_dxf(), x_mm=10, y_mm=20, width_mm=40, height_mm=30)
    assert len(polys) >= 3  # carré + cercle + triangle (bloc explosé)
    xs = [x for p in polys for x, _ in p]
    ys = [y for p in polys for _, y in p]
    assert 10 - 1e-6 <= min(xs) and max(xs) <= 50 + 1e-6
    assert 20 - 1e-6 <= min(ys) and max(ys) <= 50 + 1e-6
    assert max(xs) > 49 and max(ys) > 49  # atteint les bords opposés


def test_dxf_raster_fills_closed_shapes() -> None:
    png = dxf.dxf_to_png(_make_dxf(), px_w=200, px_h=150)
    arr = np.array(Image.open(io.BytesIO(png)).convert("L"))
    assert (arr < 128).sum() > 1000  # carré fermé rempli -> beaucoup d'encre


def test_dxf_via_sources_dispatch() -> None:
    data = _make_dxf()
    img = sources.rasterize_source(data, LayerKind.dxf, px_w=200, px_h=150)
    assert img.size == (200, 150)
    polys = sources.layer_contours(
        data,
        LayerKind.dxf,
        cut_shape=LayerCutShape.silhouette,
        x_mm=0,
        y_mm=0,
        width_mm=40,
        height_mm=30,
    )
    assert len(polys) >= 3
    pages, aspect = sources.source_info(data, LayerKind.dxf)
    assert pages == 1
    assert abs(aspect - 40.0 / 30.0) < 1e-2


def test_dxf_illisible_ne_crashe_pas() -> None:
    # Fichier non-DXF : soit ValueError (illisible, -> 400 côté API), soit rien
    # extrait : jamais une exception non gérée qui planterait la requête.
    try:
        polys = dxf.dxf_to_contours(b"pas du tout un dxf", x_mm=0, y_mm=0, width_mm=10, height_mm=10)
    except ValueError:
        return
    assert polys == []


def test_dxf_marge_de_decoupe_appliquee() -> None:
    data = _make_dxf()
    sans = sources.layer_contours(
        data, LayerKind.dxf, cut_shape=LayerCutShape.silhouette,
        x_mm=10, y_mm=10, width_mm=40, height_mm=30,
    )
    avec = sources.layer_contours(
        data, LayerKind.dxf, cut_shape=LayerCutShape.silhouette,
        x_mm=10, y_mm=10, width_mm=40, height_mm=30, margin_mm=2.0,
    )
    xs_sans = [x for p in sans for x, _ in p]
    xs_avec = [x for p in avec for x, _ in p]
    # La marge élargit le contour d'environ 2 mm de chaque côté.
    assert min(xs_avec) < min(xs_sans) - 1.5
    assert max(xs_avec) > max(xs_sans) + 1.5
