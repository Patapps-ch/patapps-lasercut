"""SVG -> raster (gravure) et SVG -> polylignes mm (découpe vectorielle).

Tout repose sur ``svgelements`` (parse + transforms/viewBox) et ``Pillow`` : aucune
dépendance système (pas de cairo/reportlab). On aplati chaque forme du SVG en
polylignes, puis :
  - ``svg_to_png`` rasterise (remplissage even-odd + traits) sur fond blanc, pour
    graver le SVG comme une image ;
  - ``svg_to_contours`` met les mêmes polylignes à l'échelle du placement (mm),
    axe Y inversé (SVG y-bas -> monde y-haut), pour la découpe vectorielle.

Gravure et découpe partagent la MÊME emprise de référence (bbox du contenu) :
elles s'alignent donc exactement au même placement. Sortie déterministe.
"""

from __future__ import annotations

import io

from PIL import Image, ImageChops, ImageDraw
from svgelements import SVG, Path, Shape

# Un élément SVG aplati : sous-tracés (polylignes) + peintures (gris 0..255 ou None).
_Elem = dict


# --------------------------------------------------------------------------- #
# Parsing / aplatissement                                                      #
# --------------------------------------------------------------------------- #
def _num(v: object) -> float | None:
    try:
        return float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _color_to_gray(color: object) -> int | None:
    """Convertit une couleur svgelements en niveau de gris 0..255, ou None (= none)."""
    if color is None:
        return None
    try:
        if getattr(color, "value", None) is None:  # fill="none"
            return None
        if getattr(color, "alpha", 255) in (0, 0.0):  # totalement transparent
            return None
        r, g, b = color.red, color.green, color.blue
        if r is None or g is None or b is None:
            return None
        return int(round(0.299 * r + 0.587 * g + 0.114 * b))
    except Exception:
        return None


def _flatten_path(path: Path, *, samples: int = 24) -> list[list[tuple[float, float]]]:
    """Aplati un ``Path`` svgelements en polylignes (une par sous-tracé)."""
    polylines: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    start_pt: tuple[float, float] | None = None

    for seg in path:
        name = type(seg).__name__
        if name == "Move":
            if len(current) >= 2:
                polylines.append(current)
            e = seg.end
            start_pt = (float(e.x), float(e.y))
            current = [start_pt]
        elif name == "Close":
            if current and start_pt is not None:
                current.append(start_pt)
            if len(current) >= 2:
                polylines.append(current)
            current = []
            start_pt = None
        elif name == "Line":
            e = seg.end
            current.append((float(e.x), float(e.y)))
        else:  # CubicBezier, QuadraticBezier, Arc : échantillonnage
            for i in range(1, samples + 1):
                p = seg.point(i / samples)
                current.append((float(p.x), float(p.y)))

    if len(current) >= 2:
        polylines.append(current)
    return polylines


def _parse_svg(
    data: bytes,
) -> tuple[list[_Elem], tuple[float, float, float, float] | None, float | None, float | None]:
    """Parse un SVG -> (éléments aplatis, bbox contenu, largeur, hauteur viewport)."""
    try:
        svg = SVG.parse(io.BytesIO(data))
    except Exception as exc:  # XML/SVG invalide
        raise ValueError(f"SVG illisible : {exc}") from exc

    elems: list[_Elem] = []
    all_x: list[float] = []
    all_y: list[float] = []
    for el in svg.elements():
        if not isinstance(el, Shape):
            continue
        try:
            path = Path(el)
        except Exception:  # élément non convertible (texte, image…)
            continue
        subs = _flatten_path(path)
        if not subs:
            continue
        fill = _color_to_gray(getattr(el, "fill", None))
        stroke = _color_to_gray(getattr(el, "stroke", None))
        if fill is None and stroke is None:
            fill = 0  # défaut SVG : remplissage noir
        try:
            stroke_w = float(el.stroke_width) if el.stroke_width else 0.0
        except Exception:
            stroke_w = 0.0
        elems.append({"subs": subs, "fill": fill, "stroke": stroke, "stroke_w": stroke_w})
        for sub in subs:
            for x, y in sub:
                all_x.append(x)
                all_y.append(y)

    bbox = (min(all_x), min(all_y), max(all_x), max(all_y)) if all_x else None
    return elems, bbox, _num(getattr(svg, "width", None)), _num(getattr(svg, "height", None))


# --------------------------------------------------------------------------- #
# Rasterisation (gravure)                                                      #
# --------------------------------------------------------------------------- #
def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def svg_to_png(data: bytes, *, px_w: int, px_h: int) -> bytes:
    """Rasterise un SVG en PNG (fond blanc) à la taille (px_w, px_h).

    Le contenu du SVG est étiré pour remplir exactement l'image (mêmes bornes que
    ``svg_to_contours``). Remplissage even-odd (gère les trous), puis traits.
    """
    tw, th = max(1, int(px_w)), max(1, int(px_h))
    canvas = Image.new("L", (tw, th), 255)  # blanc = ne pas brûler
    elems, bbox, _vw, _vh = _parse_svg(data)
    if bbox is None:
        return _png_bytes(canvas)

    minx, miny, maxx, maxy = bbox
    sw = max(1e-6, maxx - minx)
    sh = max(1e-6, maxy - miny)

    def to_px(pt: tuple[float, float]) -> tuple[float, float]:
        # Image = axe Y vers le BAS, comme le SVG : pas d'inversion ici.
        return ((pt[0] - minx) / sw * tw, (pt[1] - miny) / sh * th)

    draw = ImageDraw.Draw(canvas)
    for el in elems:
        subs_px = [[to_px(p) for p in sub] for sub in el["subs"]]
        if el["fill"] is not None:
            mask = Image.new("1", (tw, th), 0)
            for sp in subs_px:
                if len(sp) >= 3:
                    m2 = Image.new("1", (tw, th), 0)
                    ImageDraw.Draw(m2).polygon(sp, fill=1)
                    mask = ImageChops.logical_xor(mask, m2)  # even-odd
            gray = Image.new("L", (tw, th), el["fill"])
            canvas = Image.composite(gray, canvas, mask)
            draw = ImageDraw.Draw(canvas)
        if el["stroke"] is not None and el["stroke_w"] > 0:
            wpx = max(1, int(round(el["stroke_w"] * tw / sw)))
            for sp in subs_px:
                if len(sp) >= 2:
                    draw.line(sp, fill=el["stroke"], width=wpx)
    return _png_bytes(canvas)


def svg_size(data: bytes) -> tuple[float, float]:
    """Taille de l'emprise du CONTENU (mêmes bornes que le rendu), sinon viewport.

    On privilégie l'emprise du contenu pour que le ratio initial côté client
    corresponde EXACTEMENT à ce que ``svg_to_png`` / ``svg_to_contours`` rendent
    (le contenu est étiré pour remplir le placement).
    """
    try:
        _elems, bbox, vw, vh = _parse_svg(data)
    except ValueError:
        return (1.0, 1.0)
    if bbox is not None:
        return (max(1e-6, bbox[2] - bbox[0]), max(1e-6, bbox[3] - bbox[1]))
    if vw and vh and vw > 0 and vh > 0:
        return (vw, vh)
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


def svg_to_contours(
    data: bytes,
    *,
    x_mm: float,
    y_mm: float,
    width_mm: float,
    height_mm: float,
    simplify_mm: float = 0.3,
    smoothing: int = 2,  # accepté pour parité d'API (vecteur déjà lisse)
) -> list[list[tuple[float, float]]]:
    """Extrait les polylignes (mm) d'un SVG, étirées pour remplir le placement.

    L'emprise du CONTENU est mappée vers ``(width_mm, height_mm)`` au coin
    ``(x_mm, y_mm)``, avec inversion de l'axe Y (SVG y-bas -> monde y-haut).
    """
    elems, bbox, _vw, _vh = _parse_svg(data)
    if bbox is None:
        return []
    minx, miny, maxx, maxy = bbox
    sw = max(1e-6, maxx - minx)
    sh = max(1e-6, maxy - miny)

    out: list[list[tuple[float, float]]] = []
    for el in elems:
        for sub in el["subs"]:
            mapped = [
                (
                    round(x_mm + (px - minx) / sw * width_mm, 3),
                    round(y_mm + (maxy - py) / sh * height_mm, 3),  # flip Y
                )
                for px, py in sub
            ]
            if simplify_mm > 0:
                mapped = _rdp(mapped, simplify_mm)
            if len(mapped) >= 2:
                out.append(mapped)
    return out
