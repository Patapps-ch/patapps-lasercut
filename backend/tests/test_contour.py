"""Tests de l'extraction de contour (engine/contour.py) sur formes synthétiques."""

from __future__ import annotations

import io

from PIL import Image, ImageDraw

from app.engine.contour import image_to_contours


def _img_bytes(rects: list[tuple[int, int, int, int]], w: int = 200, h: int = 200) -> bytes:
    """PNG niveaux de gris : fond blanc, rectangles noirs (le dessin)."""
    img = Image.new("L", (w, h), 255)
    draw = ImageDraw.Draw(img)
    for x0, y0, x1, y1 in rects:
        draw.rectangle([x0, y0, x1, y1], fill=0)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_carre_unique_un_contour() -> None:
    """Un carré noir centré -> un polygone fermé, bbox ~ centre de la zone."""
    data = _img_bytes([(50, 50, 150, 150)])  # 25%..75% de l'image 200px
    polys = image_to_contours(
        data, x_mm=0, y_mm=0, width_mm=100, height_mm=100, threshold=128, simplify_mm=1.0
    )
    assert len(polys) == 1
    poly = polys[0]
    assert poly[0] == poly[-1]  # fermé
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    # Rectangle 25..75 mm (tolérance large pour l'échantillonnage du bord).
    assert 20 <= min(xs) <= 30
    assert 70 <= max(xs) <= 80
    assert 20 <= min(ys) <= 30
    assert 70 <= max(ys) <= 80
    # Un rectangle se simplifie en peu de sommets.
    assert len(poly) <= 8


def test_deux_formes_deux_contours() -> None:
    """Deux carrés disjoints -> deux polygones."""
    data = _img_bytes([(20, 20, 80, 80), (120, 120, 180, 180)])
    polys = image_to_contours(
        data, x_mm=0, y_mm=0, width_mm=100, height_mm=100, threshold=128, simplify_mm=1.0
    )
    assert len(polys) == 2


def test_image_blanche_aucun_contour() -> None:
    """Une image entièrement blanche ne produit aucun contour."""
    data = _img_bytes([])
    polys = image_to_contours(
        data, x_mm=0, y_mm=0, width_mm=100, height_mm=100, threshold=128, simplify_mm=1.0
    )
    assert polys == []


def test_marge_agrandit_le_contour() -> None:
    """Une marge positive décale le contour vers l'extérieur (bbox plus grande)."""
    data = _img_bytes([(50, 50, 150, 150)])
    base = image_to_contours(
        data, x_mm=0, y_mm=0, width_mm=100, height_mm=100, threshold=128, simplify_mm=1.0, margin_mm=0.0
    )[0]
    grown = image_to_contours(
        data, x_mm=0, y_mm=0, width_mm=100, height_mm=100, threshold=128, simplify_mm=1.0, margin_mm=5.0
    )[0]
    assert max(p[0] for p in grown) > max(p[0] for p in base)
    assert min(p[0] for p in grown) < min(p[0] for p in base)


def test_deterministe() -> None:
    """Mêmes entrées -> mêmes polygones."""
    data = _img_bytes([(40, 40, 160, 160)])
    a = image_to_contours(data, x_mm=0, y_mm=0, width_mm=100, height_mm=100, threshold=128)
    b = image_to_contours(data, x_mm=0, y_mm=0, width_mm=100, height_mm=100, threshold=128)
    assert a == b


def test_marge_depasse_image() -> None:
    """La marge peut faire DÉPASSER le contour hors des bords de l'image (dessin plein cadre)."""
    data = _img_bytes([(0, 0, 199, 199)])  # image entièrement noire = silhouette plein cadre
    polys = image_to_contours(
        data, x_mm=10, y_mm=10, width_mm=40, height_mm=40,
        threshold=128, simplify_mm=1.0, smoothing=0, margin_mm=3.0,
    )
    assert polys
    xs = [p[0] for poly in polys for p in poly]
    # Sans marge le contour serait sur [10, 50] mm ; +3 mm de marge -> il déborde.
    assert min(xs) < 10.0  # dépasse à gauche du bord de l'image
    assert max(xs) > 50.0  # dépasse à droite


def test_lissage_courbe() -> None:
    """Le lissage (Chaikin) densifie le contour en courbe et le garde fermé."""
    data = _img_bytes([(50, 50, 150, 150)])
    angular = image_to_contours(
        data, x_mm=0, y_mm=0, width_mm=100, height_mm=100, threshold=128, simplify_mm=1.0, smoothing=0
    )[0]
    smooth = image_to_contours(
        data, x_mm=0, y_mm=0, width_mm=100, height_mm=100, threshold=128, simplify_mm=1.0, smoothing=2
    )[0]
    assert len(smooth) > len(angular)  # arrondi = plus de points
    assert smooth[0] == smooth[-1]  # toujours fermé
    # Reste dans la zone (pas d'aberration de lissage).
    assert all(0 <= x <= 100 and 0 <= y <= 100 for x, y in smooth)
