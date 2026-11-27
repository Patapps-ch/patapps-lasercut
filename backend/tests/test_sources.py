"""Tests des sources SVG/PDF et du dispatch multi-formats (sources.py)."""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageDraw

from app.engine import pdf as pdf_engine
from app.engine import sources
from app.engine.svg import svg_to_contours, svg_to_png
from app.models import LayerKind

SVG_RECT = b"""<?xml version="1.0"?>
<svg xmlns="http://www.w3.org/2000/svg" width="100" height="60" viewBox="0 0 100 60">
  <rect x="10" y="10" width="80" height="40" fill="black"/>
</svg>"""


def _make_pdf(pages: int = 1) -> bytes:
    """Génère un PDF simple (rectangle noir sur blanc) via Pillow, en mémoire.

    Pillow enregistre à 72 dpi : une image 200x100 px -> page 200x100 pt.
    """
    imgs: list[Image.Image] = []
    for _ in range(pages):
        im = Image.new("RGB", (200, 100), "white")
        ImageDraw.Draw(im).rectangle([20, 20, 180, 80], fill="black")
        imgs.append(im)
    buf = io.BytesIO()
    imgs[0].save(buf, format="PDF", save_all=True, append_images=imgs[1:])
    return buf.getvalue()


SVG_CIRCLE = b"""<?xml version="1.0"?>
<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">
  <circle cx="50" cy="50" r="40" fill="black"/>
</svg>"""


def test_svg_to_png_produces_dark_and_white() -> None:
    # Un disque (bbox carrée) : le centre grave, les coins restent blancs.
    png = svg_to_png(SVG_CIRCLE, px_w=200, px_h=200)
    arr = np.asarray(Image.open(io.BytesIO(png)).convert("L"))
    assert arr.min() < 60  # le disque noir grave
    assert arr.max() > 200  # coins blancs (le disque ne remplit pas le carré)
    assert arr[100, 100] < 60  # centre = noir


def test_svg_to_contours_maps_into_placement() -> None:
    polys = svg_to_contours(SVG_RECT, x_mm=10.0, y_mm=20.0, width_mm=40.0, height_mm=30.0)
    assert polys, "au moins un contour"
    xs = [x for p in polys for x, _ in p]
    ys = [y for p in polys for _, y in p]
    # Le contenu (le rect) remplit l'emprise [10..50] x [20..50] (à l'arrondi près).
    assert 9.5 <= min(xs) and max(xs) <= 50.5
    assert 19.5 <= min(ys) and max(ys) <= 50.5


def test_pdf_page_count_and_render() -> None:
    data = _make_pdf(pages=2)
    assert pdf_engine.pdf_page_count(data) == 2
    img = pdf_engine.pdf_to_image(data, page=0, px_w=200, px_h=100)
    assert img.width >= 200 and img.height >= 100
    assert np.asarray(img.convert("L")).min() < 80  # le rectangle noir


def test_source_info_all_kinds() -> None:
    pages, aspect = sources.source_info(SVG_RECT, LayerKind.svg)
    assert pages == 1 and aspect > 1.0  # 100x60 -> ratio ~1.67

    pdf_data = _make_pdf(1)
    pages, aspect = sources.source_info(pdf_data, LayerKind.pdf)
    assert pages == 1 and aspect > 1.0  # 200x100 -> ratio 2.0

    png = io.BytesIO()
    Image.new("L", (40, 20), 0).save(png, format="PNG")
    pages, aspect = sources.source_info(png.getvalue(), LayerKind.raster)
    assert pages == 1 and abs(aspect - 2.0) < 0.01


def test_source_to_contours_pdf_silhouette() -> None:
    data = _make_pdf(1)
    polys = sources.source_to_contours(
        data, LayerKind.pdf, x_mm=0.0, y_mm=0.0, width_mm=40.0, height_mm=20.0
    )
    assert polys, "silhouette du rectangle PDF"
