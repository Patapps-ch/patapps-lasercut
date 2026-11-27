"""DXF -> raster (gravure) et DXF -> polylignes mm (découpe vectorielle).

Repose sur ``ezdxf`` (pur Python, aucune dépendance système). On explose
récursivement les entités (y compris les blocs INSERT), on aplati chaque entité
dessinable (LINE, ARC, CIRCLE, ELLIPSE, LWPOLYLINE, POLYLINE, SPLINE…) en
polylignes, puis :
  - ``dxf_to_png`` rasterise (remplissage even-odd des tracés fermés + traits) sur
    fond blanc, pour graver le DXF comme une image ;
  - ``dxf_to_contours`` met les mêmes polylignes à l'échelle du placement (mm)
    pour la découpe vectorielle.

⚠️ Le DXF est **Y-HAUT** (comme le monde/gcode), contrairement au SVG (Y-bas) :
la découpe ne fait donc PAS d'inversion d'axe, et la rasterisation en fait une
(image Y-bas). Gravure et découpe partagent la même emprise (bbox du contenu) et
s'alignent au même placement. Le texte (TEXT/MTEXT) est ignoré (rendu en boîte
englobante par le décomposeur, jamais en glyphes : inutile au laser). Sortie
déterministe.
"""

from __future__ import annotations

import io
import math

import ezdxf
import ezdxf.recover
from ezdxf import bbox as ezbbox
from ezdxf import disassemble
from PIL import Image, ImageChops, ImageDraw

# Entités non géométriques : le décomposeur les rend en boîte englobante, ce qui
# ajouterait de faux rectangles. On les écarte (le texte laser est vectorisé).
_SKIP = {"TEXT", "MTEXT", "ATTRIB", "ATTDEF"}


def _parse_dxf(data: bytes) -> tuple[list[list[tuple[float, float]]], tuple[float, float, float, float] | None]:
    """Parse un DXF -> (polylignes aplaties en unités DXF, bbox du contenu)."""
    try:
        doc, _auditor = ezdxf.recover.read(io.BytesIO(data))
    except Exception as exc:  # DXF illisible / corrompu au-delà du récupérable
        raise ValueError(f"DXF illisible : {exc}") from exc
    try:
        entities = list(doc.modelspace())
    except Exception as exc:
        raise ValueError(f"DXF sans espace-objet : {exc}") from exc

    # Explose récursivement (INSERT/blocs, DIMENSION…) puis écarte le texte.
    exploded = [e for e in disassemble.recursive_decompose(entities) if e.dxftype() not in _SKIP]

    # Distance d'aplatissement des courbes = fraction de la taille globale : fin
    # quel que soit le dessin (mm, m, pouces), sans exploser le nombre de points.
    flat = 0.05
    try:
        ext = ezbbox.extents(exploded, fast=True)
        if ext.has_data:
            diag = math.hypot(ext.size.x, ext.size.y)
            if diag > 0:
                flat = max(diag * 5e-4, 1e-9)
    except Exception:
        pass

    polylines: list[list[tuple[float, float]]] = []
    for prim in disassemble.to_primitives(exploded, max_flattening_distance=flat):
        try:
            verts = [(float(v.x), float(v.y)) for v in prim.vertices()]
        except Exception:  # primitive non sommetable (rare)
            continue
        if len(verts) >= 2:
            polylines.append(verts)

    xs = [x for pl in polylines for x, _ in pl]
    ys = [y for pl in polylines for _, y in pl]
    bbox = (min(xs), min(ys), max(xs), max(ys)) if xs else None
    return polylines, bbox


def _is_closed(pl: list[tuple[float, float]], tol: float) -> bool:
    return len(pl) >= 3 and math.hypot(pl[0][0] - pl[-1][0], pl[0][1] - pl[-1][1]) <= tol


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# Rasterisation (gravure)                                                      #
# --------------------------------------------------------------------------- #
def dxf_to_png(data: bytes, *, px_w: int, px_h: int) -> bytes:
    """Rasterise un DXF en PNG (fond blanc) à la taille (px_w, px_h).

    Le contenu est étiré pour remplir l'image (mêmes bornes que ``dxf_to_contours``).
    Les tracés FERMÉS sont remplis en even-odd (gère les trous / anneaux) ; tous
    les tracés sont ensuite tracés en trait fin (les contours ouverts restent
    visibles). Inversion de l'axe Y (DXF y-haut -> image y-bas).
    """
    tw, th = max(1, int(px_w)), max(1, int(px_h))
    canvas = Image.new("L", (tw, th), 255)  # blanc = ne pas brûler
    polylines, bbox = _parse_dxf(data)
    if bbox is None:
        return _png_bytes(canvas)

    minx, miny, maxx, maxy = bbox
    sw = max(1e-6, maxx - minx)
    sh = max(1e-6, maxy - miny)

    def to_px(pt: tuple[float, float]) -> tuple[float, float]:
        return ((pt[0] - minx) / sw * tw, (maxy - pt[1]) / sh * th)  # flip Y

    subs_px = [[to_px(p) for p in pl] for pl in polylines]

    # Remplissage even-odd des seuls tracés fermés.
    tol = max(sw, sh) * 1e-3
    mask = Image.new("1", (tw, th), 0)
    any_fill = False
    for pl, sp in zip(polylines, subs_px):
        if len(sp) >= 3 and _is_closed(pl, tol):
            m2 = Image.new("1", (tw, th), 0)
            ImageDraw.Draw(m2).polygon(sp, fill=1)
            mask = ImageChops.logical_xor(mask, m2)  # even-odd
            any_fill = True
    if any_fill:
        canvas = Image.composite(Image.new("L", (tw, th), 0), canvas, mask)

    # Traits (tous les tracés) : le contour reste net même sur un dessin ouvert.
    draw = ImageDraw.Draw(canvas)
    lw = max(1, int(round(min(tw, th) * 0.004)))
    for sp in subs_px:
        if len(sp) >= 2:
            draw.line(sp, fill=0, width=lw)
    return _png_bytes(canvas)


def dxf_size(data: bytes) -> tuple[float, float]:
    """Taille de l'emprise du CONTENU (mêmes bornes que le rendu)."""
    try:
        _polylines, bbox = _parse_dxf(data)
    except ValueError:
        return (1.0, 1.0)
    if bbox is not None:
        return (max(1e-6, bbox[2] - bbox[0]), max(1e-6, bbox[3] - bbox[1]))
    return (1.0, 1.0)


# --------------------------------------------------------------------------- #
# Extraction vectorielle (découpe)                                            #
# --------------------------------------------------------------------------- #
def _rdp(points: list[tuple[float, float]], epsilon: float) -> list[tuple[float, float]]:
    """Simplification Ramer–Douglas–Peucker (itérative), garde les extrémités."""
    n = len(points)
    if n < 3 or epsilon <= 0:
        return points
    keep = [False] * n
    keep[0] = keep[n - 1] = True
    stack = [(0, n - 1)]
    while stack:
        first, last = stack.pop()
        ax, ay = points[first]
        bx, by = points[last]
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        dmax = 0.0
        index = first
        for i in range(first + 1, last):
            px, py = points[i]
            if seg2 == 0.0:
                dist = ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
                projx, projy = ax + t * dx, ay + t * dy
                dist = ((px - projx) ** 2 + (py - projy) ** 2) ** 0.5
            if dist > dmax:
                dmax = dist
                index = i
        if dmax > epsilon:
            keep[index] = True
            stack.append((first, index))
            stack.append((index, last))
    return [points[i] for i in range(n) if keep[i]]


def dxf_to_contours(
    data: bytes,
    *,
    x_mm: float,
    y_mm: float,
    width_mm: float,
    height_mm: float,
    simplify_mm: float = 0.3,
    smoothing: int = 2,  # accepté pour parité d'API (vecteur déjà lisse)
) -> list[list[tuple[float, float]]]:
    """Extrait les polylignes (mm) d'un DXF, étirées pour remplir le placement.

    L'emprise du CONTENU est mappée vers ``(width_mm, height_mm)`` au coin
    ``(x_mm, y_mm)`` SANS inversion d'axe (DXF y-haut = monde y-haut).
    """
    polylines, bbox = _parse_dxf(data)
    if bbox is None:
        return []
    minx, miny, maxx, maxy = bbox
    sw = max(1e-6, maxx - minx)
    sh = max(1e-6, maxy - miny)

    out: list[list[tuple[float, float]]] = []
    for pl in polylines:
        mapped = [
            (
                round(x_mm + (px - minx) / sw * width_mm, 3),
                round(y_mm + (py - miny) / sh * height_mm, 3),  # pas de flip (y-haut)
            )
            for px, py in pl
        ]
        if simplify_mm > 0:
            mapped = _rdp(mapped, simplify_mm)
        if len(mapped) >= 2:
            out.append(mapped)
    return out
