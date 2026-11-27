"""Extraction du contour d'un dessin pour la découpe.

À partir d'une image, on isole la silhouette (pixels plus sombres qu'un seuil),
on détecte les composantes connexes, on trace le bord extérieur de chacune
(balayage radial 8-connecté), on simplifie le polygone (Ramer-Douglas-Peucker),
et on convertit en millimètres dans le repère de la zone de travail.

Une marge optionnelle (décalage vers l'extérieur) est obtenue par dilatation
morphologique de la silhouette avant le tracé.

Sortie déterministe : mêmes entrées -> mêmes polygones.
"""

from __future__ import annotations

import numpy as np

from .image_pipeline import load_image

# Résolution maximale (px) utilisée pour la détection du contour. Plafonnée pour
# rester rapide et lisser le bord ; la précision de découpe vient surtout de la
# vitesse/puissance, pas d'un contour ultra-fin.
CONTOUR_MAX_PX = 360

# Voisinage 8-connecté, ordre HORAIRE : N, NE, E, SE, S, SO, O, NO.
_CW: list[tuple[int, int]] = [
    (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1),
]


def _silhouette_mask(
    img, *, width_mm: float, height_mm: float, threshold: int, contour_interval_mm: float
) -> np.ndarray:
    """Construit le masque booléen de la silhouette (True = dessin)."""
    w_px = max(1, round(width_mm / contour_interval_mm))
    h_px = max(1, round(height_mm / contour_interval_mm))
    scale = min(1.0, CONTOUR_MAX_PX / max(w_px, h_px))
    w_px = max(1, int(round(w_px * scale)))
    h_px = max(1, int(round(h_px * scale)))
    gray = img.convert("L").resize((w_px, h_px))
    arr = np.asarray(gray, dtype=np.uint8)
    return arr < int(threshold)  # sombre = dessin


def _dilate(mask: np.ndarray, iters: int) -> np.ndarray:
    """Dilatation morphologique 8-connectée (marge vers l'extérieur)."""
    m = mask
    for _ in range(max(0, iters)):
        d = m.copy()
        d[1:, :] |= m[:-1, :]
        d[:-1, :] |= m[1:, :]
        d[:, 1:] |= m[:, :-1]
        d[:, :-1] |= m[:, 1:]
        d[1:, 1:] |= m[:-1, :-1]
        d[1:, :-1] |= m[:-1, 1:]
        d[:-1, 1:] |= m[1:, :-1]
        d[:-1, :-1] |= m[1:, 1:]
        m = d
    return m


def _label_components(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """Étiquetage des composantes connexes (8-connecté) par remplissage."""
    h, w = mask.shape
    labels = np.zeros((h, w), dtype=np.int32)
    cur = 0
    for sy in range(h):
        for sx in range(w):
            if mask[sy, sx] and labels[sy, sx] == 0:
                cur += 1
                stack = [(sy, sx)]
                labels[sy, sx] = cur
                while stack:
                    y, x = stack.pop()
                    for dy, dx in _CW:
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and labels[ny, nx] == 0:
                            labels[ny, nx] = cur
                            stack.append((ny, nx))
    return labels, cur


def _dir_index(frm: tuple[int, int], to: tuple[int, int]) -> int:
    """Indice (0..7) dans ``_CW`` du déplacement de ``frm`` vers ``to`` (adjacents)."""
    return _CW.index((to[0] - frm[0], to[1] - frm[1]))


def _trace_boundary(comp: np.ndarray) -> list[tuple[int, int]]:
    """Trace le bord extérieur d'une composante (balayage radial horaire).

    Retourne la liste ordonnée des pixels (row, col) du contour. Le contour est
    fermé (le dernier pixel est voisin du premier).
    """
    ys, xs = np.where(comp)
    if len(ys) == 0:
        return []
    h, w = comp.shape
    start = (int(ys[0]), int(xs[0]))  # premier en balayage (haut puis gauche)

    def fg(y: int, x: int) -> bool:
        return 0 <= y < h and 0 <= x < w and bool(comp[y, x])

    boundary = [start]
    cur = start
    prev = (start[0], start[1] - 1)  # ouest (fond) pour orienter le 1er balayage
    max_steps = 8 * len(ys) + 8
    for _ in range(max_steps):
        try:
            back = _dir_index(cur, prev)
        except ValueError:
            back = 6  # ouest par défaut (cas dégénéré)
        nxt: tuple[int, int] | None = None
        for k in range(1, 9):  # balaye à partir de la direction après le retour
            idx = (back + k) % 8
            ny, nx = cur[0] + _CW[idx][0], cur[1] + _CW[idx][1]
            if fg(ny, nx):
                nxt = (ny, nx)
                break
        if nxt is None:
            break  # pixel isolé
        if nxt == start:
            break  # boucle bouclée
        boundary.append(nxt)
        prev = cur
        cur = nxt
    return boundary


def _perp_dist(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distance perpendiculaire du point ``p`` au segment ``[a, b]``."""
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    seg2 = dx * dx + dy * dy
    if seg2 <= 1e-12:
        return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
    # Distance point-droite (a, b).
    return abs(dy * px - dx * py + bx * ay - by * ax) / (seg2 ** 0.5)


def _rdp(points: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    """Simplification Ramer-Douglas-Peucker (itérative) d'une polyligne."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        dmax, index = 0.0, -1
        for i in range(first + 1, last):
            d = _perp_dist(points[i], points[first], points[last])
            if d > dmax:
                dmax, index = d, i
        if dmax > eps and index != -1:
            keep[index] = True
            stack.append((first, index))
            stack.append((index, last))
    return [p for p, k in zip(points, keep) if k]


def _chaikin(ring: list[tuple[float, float]], iterations: int) -> list[tuple[float, float]]:
    """Lisse un polygone FERMÉ par découpe de coins (Chaikin) -> courbe continue.

    ``ring`` est fermé (``ring[0] == ring[-1]``). Chaque itération remplace chaque
    sommet par deux points à 1/4 et 3/4 des arêtes adjacentes : les angles
    s'arrondissent et la ligne devient lisse. ~2 itérations suffisent visuellement.
    Renvoie un anneau fermé.
    """
    if iterations <= 0 or len(ring) < 4:
        return ring
    pts = ring[:-1]  # retire le point de fermeture dupliqué (on traite un anneau)
    for _ in range(max(1, iterations)):
        new: list[tuple[float, float]] = []
        n = len(pts)
        for i in range(n):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % n]
            new.append((0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1))
            new.append((0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1))
        pts = new
    pts.append(pts[0])  # referme l'anneau
    return [(round(x, 3), round(y, 3)) for x, y in pts]


def image_to_contours(
    data: bytes,
    *,
    x_mm: float,
    y_mm: float,
    width_mm: float,
    height_mm: float,
    threshold: int = 250,
    margin_mm: float = 0.0,
    simplify_mm: float = 0.3,
    smoothing: int = 0,
    eyelet: tuple[float, float, float] | None = None,
    contour_interval_mm: float = 0.3,
    inner_holes: bool = True,
    min_hole_mm2: float = 1.5,
    stencil_bridges: int = 0,
    bridge_mm: float = 1.0,
) -> list[list[tuple[float, float]]]:
    """Extrait les contours (polygones fermés, en mm) de la silhouette de l'image.

    Repère mm : (x_mm, y_mm) = coin bas-gauche du placement ; l'axe Y croît vers
    le haut (row 0 de l'image = haut). Chaque polygone commence et finit au même
    point (fermé). Les composantes trop petites (bruit) sont ignorées.

    ``inner_holes`` : découpe aussi les TROUS intérieurs (zones de fond entourées
    de matière : intérieur d'un « O », d'un anneau…), sinon ils resteraient
    attachés à la pièce. Les trous plus petits que ``min_hole_mm2`` (poussières,
    bruit de l'image) sont ignorés. Un trou est plus petit que la pièce qui le
    contient : le tri par aire de ``job._order_cut_paths`` le découpe AVANT elle.
    """
    img = load_image(data)
    mask = _silhouette_mask(
        img, width_mm=width_mm, height_mm=height_mm,
        threshold=threshold, contour_interval_mm=contour_interval_mm,
    )
    n_rows, n_cols = mask.shape
    # Taille mm d'un pixel du masque (à la résolution de détection).
    px_w_mm = (width_mm / n_cols) if n_cols else 0.0
    px_h_mm = (height_mm / n_rows) if n_rows else 0.0
    px_per_mm = (n_cols / width_mm) if width_mm > 0 else 0.0

    iters = int(round(max(0.0, margin_mm) * px_per_mm))

    # Marge de rembourrage : assez pour la dilatation ET pour contenir un œillet
    # intégré qui dépasserait l'image.
    extra_mm = 0.0
    if eyelet is not None:
        ex, ey, er = eyelet
        extra_mm = max(
            0.0,
            x_mm - (ex - er),
            (ex + er) - (x_mm + width_mm),
            y_mm - (ey - er),
            (ey + er) - (y_mm + height_mm),
        )
    extra_px = int(np.ceil(extra_mm / px_w_mm)) if px_w_mm else 0

    pad = 0
    if iters > 0 or eyelet is not None:
        # On REMBOURRE le masque : la marge/œillet peut DÉPASSER les bords de
        # l'image (le contour s'étend hors du dessin).
        pad = max(iters, extra_px) + 2
        mask = np.pad(mask, pad, mode="constant", constant_values=False)
        # Œillet RENFORCÉ : on fusionne un disque (anneau) dans le masque AVANT
        # dilatation -> le contour extérieur incorpore une boucle autour du trou.
        if eyelet is not None and px_w_mm > 0:
            col_c = (ex - x_mm) / px_w_mm - 0.5 + pad
            row_c = (height_mm - (ey - y_mm)) / px_h_mm - 0.5 + pad
            r_px = er / px_w_mm
            rows = np.arange(mask.shape[0])[:, None]
            cols = np.arange(mask.shape[1])[None, :]
            mask = mask | ((cols - col_c) ** 2 + (rows - row_c) ** 2 <= r_px * r_px)
        if iters > 0:
            mask = _dilate(mask, iters)

    # POCHOIR : ponts qui TRAVERSENT le trait de la lettre pour relier chaque îlot
    # (intérieur d'un « O », d'un « A ») à la plaque. On retire de la zone découpée
    # de fines bandes ; les contours contournent alors ces ponts.
    if stencil_bridges > 0 and px_w_mm > 0:
        half = max(1, int(round(bridge_mm / 2.0 / px_w_mm)))
        mask = _stencil_bridges(mask, bridges=stencil_bridges, half_px=half)

    labels, count = _label_components(mask)

    def px_to_mm(point: tuple[int, int]) -> tuple[float, float]:
        row, col = point
        # (col - pad) = colonne dans l'image source ; la taille pixel mm reste
        # celle de l'image (le rembourrage ne change pas l'échelle).
        x = x_mm + (col - pad + 0.5) * px_w_mm
        y = y_mm + height_mm - (row - pad + 0.5) * px_h_mm
        return (round(x, 3), round(y, 3))

    polygons: list[list[tuple[float, float]]] = []
    for lab in range(1, count + 1):
        comp = labels == lab
        if int(comp.sum()) < 4:
            continue  # tache de bruit
        boundary = _trace_boundary(comp)
        if len(boundary) < 3:
            continue
        ring = [px_to_mm(p) for p in boundary]
        ring.append(ring[0])  # ferme le polygone
        simplified = _rdp(ring, max(1e-3, simplify_mm))
        # Lissage en courbe continue (Chaikin) : arrondit l'escalier de pixels.
        smoothed = _chaikin(simplified, smoothing)
        if len(smoothed) >= 4:  # triangle fermé minimum
            polygons.append(smoothed)

    if inner_holes and px_w_mm > 0 and px_h_mm > 0:
        polygons += _hole_polygons(
            mask,
            px_to_mm,
            min_px=max(4, int(min_hole_mm2 / (px_w_mm * px_h_mm))),
            simplify_mm=simplify_mm,
            smoothing=smoothing,
        )

    # Plus grands contours d'abord (le sujet principal en tête).
    polygons.sort(key=_polygon_extent, reverse=True)
    return polygons


def _stencil_bridges(mask: np.ndarray, *, bridges: int, half_px: int) -> np.ndarray:
    """Retire du masque (zone découpée) des bandes verticales reliant chaque îlot au
    fond extérieur : vers le haut, puis vers le bas si ``bridges`` >= 2."""
    out = mask.copy()
    bg, n = _label_components(~mask)
    h, w = mask.shape
    border = set(np.unique(bg[0, :])) | set(np.unique(bg[-1, :]))
    border |= set(np.unique(bg[:, 0])) | set(np.unique(bg[:, -1]))
    for lab in range(1, n + 1):
        if lab in border:
            continue  # fond extérieur : pas un îlot
        rows, cols = np.nonzero(bg == lab)
        if rows.size < 4:
            continue  # poussière
        # Colonne de l'îlot la plus proche de sa médiane (îlot non convexe : on reste dedans).
        med = float(np.median(cols))
        c = int(cols[int(np.argmin(np.abs(cols - med)))])
        in_col = rows[cols == c]
        for step, start in ((-1, int(in_col.min())), (1, int(in_col.max())))[: max(1, min(2, bridges))]:
            r = start + step
            while 0 <= r < h and out[r, c]:
                out[r, max(0, c - half_px) : min(w, c + half_px + 1)] = False
                r += step
    return out


def _hole_polygons(
    mask: np.ndarray,
    px_to_mm,
    *,
    min_px: int,
    simplify_mm: float,
    smoothing: int,
) -> list[list[tuple[float, float]]]:
    """Contours des TROUS : composantes du fond qui ne touchent pas le bord."""
    labels, count = _label_components(~mask)
    border = set(np.unique(labels[0, :])) | set(np.unique(labels[-1, :]))
    border |= set(np.unique(labels[:, 0])) | set(np.unique(labels[:, -1]))
    out: list[list[tuple[float, float]]] = []
    for lab in range(1, count + 1):
        if lab in border:
            continue  # fond extérieur (relié au bord) : pas un trou
        comp = labels == lab
        if int(comp.sum()) < min_px:
            continue  # trou minuscule : bruit
        boundary = _trace_boundary(comp)
        if len(boundary) < 3:
            continue
        ring = [px_to_mm(pt) for pt in boundary]
        ring.append(ring[0])
        smoothed = _chaikin(_rdp(ring, max(1e-3, simplify_mm)), smoothing)
        if len(smoothed) >= 4:
            out.append(smoothed)
    return out


def _polygon_extent(poly: list[tuple[float, float]]) -> float:
    """Aire approximative (bbox) d'un polygone, pour le tri."""
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return (max(xs) - min(xs)) * (max(ys) - min(ys))
