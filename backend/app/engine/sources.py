"""Dispatch d'une source (raster / SVG / PDF) selon l'usage.

Point d'entrée unique pour les calques :
  - ``rasterize_source`` : source -> image PIL RGB (pour la GRAVURE, à faire
    passer ensuite dans ``image_pipeline.to_raster``).
  - ``source_to_contours`` : source -> polylignes mm (pour la DÉCOUPE). SVG =
    vrai vectoriel ; PDF = rasterisation de la page puis silhouette ; raster =
    silhouette directe.
  - ``source_info`` : (nombre de pages, ratio largeur/hauteur naturel) pour
    initialiser le placement côté client.
"""

from __future__ import annotations

import io

from PIL import Image

from ..models import LayerCutShape, LayerKind
from . import dxf, eyelets, image_pipeline, pdf, svg, vector
from .contour import image_to_contours


# Rotation par QUARTS DE TOUR dans le sens horaire (le seul cas utile au laser :
# orienter une pièce). PIL tourne dans le sens trigo : 90° horaire = ROTATE_270.
_CW_TRANSPOSE = {
    1: Image.Transpose.ROTATE_270,
    2: Image.Transpose.ROTATE_180,
    3: Image.Transpose.ROTATE_90,
}


def quarter_turns(rotation_deg: float) -> int:
    """Nombre de quarts de tour horaires (0..3) le plus proche de ``rotation_deg``."""
    return int(round((rotation_deg or 0.0) / 90.0)) % 4


def _rotate_points_cw(
    polys: list[list[tuple[float, float]]], cx: float, cy: float, q: int
) -> list[list[tuple[float, float]]]:
    """Tourne des polylignes mm de ``q`` quarts de tour horaires autour de (cx, cy)."""
    out = polys
    for _ in range(q):
        out = [[(round(cx + (y - cy), 3), round(cy - (x - cx), 3)) for x, y in p] for p in out]
    return out


def rasterize_source(
    data: bytes,
    kind: LayerKind,
    *,
    px_w: int,
    px_h: int,
    pdf_page: int = 0,
    rotation_deg: float = 0.0,
) -> Image.Image:
    """Rasterise une source en image RGB (fond blanc = ne pas brûler).

    ``px_w`` / ``px_h`` = taille FINALE sur la plaque. Avec une rotation d'un quart
    de tour impair, la source est rendue côtés inversés puis tournée (sens horaire).
    """
    q = quarter_turns(rotation_deg)
    rw, rh = (px_h, px_w) if q % 2 else (px_w, px_h)
    img = _rasterize(data, kind, px_w=rw, px_h=rh, pdf_page=pdf_page)
    return img.transpose(_CW_TRANSPOSE[q]) if q else img


def _rasterize(data: bytes, kind: LayerKind, *, px_w: int, px_h: int, pdf_page: int) -> Image.Image:
    if kind == LayerKind.raster:
        return image_pipeline.load_image(data)
    if kind == LayerKind.svg:
        png = svg.svg_to_png(data, px_w=px_w, px_h=px_h)
        return image_pipeline.load_image(png)
    if kind == LayerKind.dxf:
        png = dxf.dxf_to_png(data, px_w=px_w, px_h=px_h)
        return image_pipeline.load_image(png)
    if kind == LayerKind.pdf:
        return pdf.pdf_to_image(data, page=pdf_page, px_w=px_w, px_h=px_h)
    raise ValueError(f"Type de source inconnu : {kind}")


def _pil_to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def source_to_contours(
    data: bytes,
    kind: LayerKind,
    *,
    x_mm: float,
    y_mm: float,
    width_mm: float,
    height_mm: float,
    threshold: int = 250,
    margin_mm: float = 0.0,
    simplify_mm: float = 0.3,
    smoothing: int = 2,
    eyelet: tuple[float, float, float] | None = None,
    pdf_page: int = 0,
    stencil_bridges: int = 0,
    bridge_mm: float = 1.0,
) -> list[list[tuple[float, float]]]:
    """Extrait les polylignes de découpe (mm) d'une source selon son type."""
    if kind in (LayerKind.svg, LayerKind.dxf) and (margin_mm > 0 or stencil_bridges > 0):
        # Marge demandée : un tracé vectoriel ne se « gonfle » pas simplement. On
        # passe par la silhouette du RENDU (~8 px/mm), dilatée de la marge, comme
        # pour un PNG/PDF : même résultat quel que soit le format de l'élément.
        render_w = max(64, int(width_mm * 8))
        render_h = max(64, int(height_mm * 8))
        img = rasterize_source(data, kind, px_w=render_w, px_h=render_h)
        data = _pil_to_png_bytes(img)
        kind = LayerKind.raster
    if kind == LayerKind.svg:
        return svg.svg_to_contours(
            data,
            x_mm=x_mm,
            y_mm=y_mm,
            width_mm=width_mm,
            height_mm=height_mm,
            simplify_mm=simplify_mm,
            smoothing=smoothing,
        )
    if kind == LayerKind.dxf:
        return dxf.dxf_to_contours(
            data,
            x_mm=x_mm,
            y_mm=y_mm,
            width_mm=width_mm,
            height_mm=height_mm,
            simplify_mm=simplify_mm,
            smoothing=smoothing,
        )
    if kind == LayerKind.pdf:
        # Rasterise la page (~8 px/mm) puis extrait la silhouette (contours).
        render_w = max(64, int(width_mm * 8))
        render_h = max(64, int(height_mm * 8))
        img = pdf.pdf_to_image(data, page=pdf_page, px_w=render_w, px_h=render_h)
        data = _pil_to_png_bytes(img)
    return image_to_contours(
        data,
        x_mm=x_mm,
        y_mm=y_mm,
        width_mm=width_mm,
        height_mm=height_mm,
        threshold=threshold,
        margin_mm=margin_mm,
        simplify_mm=simplify_mm,
        smoothing=smoothing,
        eyelet=eyelet,
        stencil_bridges=stencil_bridges,
        bridge_mm=bridge_mm,
    )


def layer_contours(
    data: bytes,
    kind: LayerKind,
    *,
    cut_shape: LayerCutShape,
    x_mm: float,
    y_mm: float,
    width_mm: float,
    height_mm: float,
    margin_mm: float = 0.0,
    threshold: int = 250,
    simplify_mm: float = 0.3,
    smoothing: int = 2,
    pdf_page: int = 0,
    rotation_deg: float = 0.0,
    stencil_bridges: int = 0,
    bridge_mm: float = 1.0,
) -> list[list[tuple[float, float]]]:
    """Contour(s) de découpe d'un calque selon sa forme (silhouette / rect / cercle).

    - ``silhouette`` : suit le dessin (``source_to_contours``). Avec rotation, les
      contours sont calculés dans l'orientation d'origine puis tournés autour du
      centre de l'emprise : ils restent alignés sur la gravure.
    - ``rect`` : rectangle net autour de l'emprise + marge.
    - ``circle`` : ellipse inscrite dans l'emprise + marge (cercle si carré).
    """
    if cut_shape == LayerCutShape.silhouette:
        q = quarter_turns(rotation_deg)
        cx, cy = x_mm + width_mm / 2.0, y_mm + height_mm / 2.0
        uw, uh = (height_mm, width_mm) if q % 2 else (width_mm, height_mm)
        polys = source_to_contours(
            data,
            kind,
            x_mm=cx - uw / 2.0,
            y_mm=cy - uh / 2.0,
            width_mm=uw,
            height_mm=uh,
            threshold=threshold,
            margin_mm=margin_mm,
            simplify_mm=simplify_mm,
            smoothing=smoothing,
            pdf_page=pdf_page,
            stencil_bridges=stencil_bridges,
            bridge_mm=bridge_mm,
        )
        return _rotate_points_cw(polys, cx, cy, q)
    m = max(0.0, margin_mm)
    sx, sy = x_mm - m, y_mm - m
    sw, sh = width_mm + 2 * m, height_mm + 2 * m
    if cut_shape == LayerCutShape.rect:
        return [vector.rounded_rect_path(sx, sy, sw, sh, 0.0)]
    # circle : ellipse inscrite dans l'emprise (centre = centre de l'emprise).
    cx, cy = x_mm + width_mm / 2.0, y_mm + height_mm / 2.0
    return [vector.ellipse_path(cx, cy, sw / 2.0, sh / 2.0)]


def source_eyelets(
    data: bytes,
    kind: LayerKind,
    *,
    x_mm: float,
    y_mm: float,
    width_mm: float,
    height_mm: float,
    diameter_mm: float,
    ring_mm: float,
    threshold: int = 250,
    pdf_page: int = 0,
    rotation_deg: float = 0.0,
) -> list[list[tuple[float, float]]]:
    """Rasterise la source (orientation finale) et détecte 1 œillet par objet séparé."""
    render_w = max(64, int(width_mm * 6))
    render_h = max(64, int(height_mm * 6))
    img = rasterize_source(
        data, kind, px_w=render_w, px_h=render_h, pdf_page=pdf_page, rotation_deg=rotation_deg
    )
    return eyelets.detect_object_eyelets(
        img,
        x_mm=x_mm,
        y_mm=y_mm,
        width_mm=width_mm,
        height_mm=height_mm,
        diameter_mm=diameter_mm,
        ring_mm=ring_mm,
        threshold=threshold,
    )


def source_info(data: bytes, kind: LayerKind, *, pdf_page: int = 0) -> tuple[int, float]:
    """Renvoie ``(pages, aspect)`` : nb de pages et ratio largeur/hauteur naturel."""
    if kind == LayerKind.pdf:
        pages = pdf.pdf_page_count(data)
        w, h = pdf.pdf_page_size(data, page=pdf_page)
        return (pages, (w / h) if h else 1.0)
    if kind == LayerKind.svg:
        w, h = svg.svg_size(data)
        return (1, (w / h) if h else 1.0)
    if kind == LayerKind.dxf:
        w, h = dxf.dxf_size(data)
        return (1, (w / h) if h else 1.0)
    img = image_pipeline.load_image(data)
    w, h = img.size
    return (1, (w / h) if h else 1.0)
