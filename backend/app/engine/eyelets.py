"""Détection d'objets séparés + placement d'un œillet d'accroche par objet.

Pour la découpe de plusieurs objets dans une même source (ex. deux boucles
d'oreille), on rasterise la source en masque binaire (pixels sombres = matière),
on isole chaque **composante connexe** (un objet = un blob), et on perce un petit
trou d'accroche près du HAUT de chaque objet, à l'intérieur de la matière.

Le trou est placé sur une ligne située ``diamètre/2 + anneau`` sous le bord haut
de l'objet, centré sur la plus large portion de matière à cette hauteur (garantit
un point intérieur, même pour une forme en V/chevron). Sortie déterministe.
"""

from __future__ import annotations

from collections import deque

import numpy as np
from PIL import Image

from . import vector


def _label(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """Étiquette les composantes connexes (8-connexité) d'un masque booléen."""
    h, w = mask.shape
    labels = np.zeros((h, w), dtype=np.int32)
    n = 0
    for i in range(h):
        for j in range(w):
            if mask[i, j] and labels[i, j] == 0:
                n += 1
                labels[i, j] = n
                dq: deque[tuple[int, int]] = deque([(i, j)])
                while dq:
                    y, x = dq.popleft()
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            ny, nx = y + dy, x + dx
                            if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and labels[ny, nx] == 0:
                                labels[ny, nx] = n
                                dq.append((ny, nx))
    return labels, n


def _widest_run_center(cols: np.ndarray) -> float:
    """Centre (px) de la plus large plage contiguë de colonnes présentes."""
    best_start = start = prev = int(cols[0])
    best_end = prev
    for c in cols[1:]:
        c = int(c)
        if c == prev + 1:
            prev = c
        else:
            if prev - start > best_end - best_start:
                best_start, best_end = start, prev
            start = prev = c
    if prev - start > best_end - best_start:
        best_start, best_end = start, prev
    return (best_start + best_end) / 2.0


def detect_object_eyelets(
    img: Image.Image,
    *,
    x_mm: float,
    y_mm: float,
    width_mm: float,
    height_mm: float,
    diameter_mm: float,
    ring_mm: float,
    threshold: int = 250,
    max_px: int = 220,
    min_area_frac: float = 0.02,
) -> list[list[tuple[float, float]]]:
    """Renvoie un cercle (polyligne mm) d'œillet par objet détecté dans ``img``.

    ``img`` est projeté sur l'emprise ``(x_mm, y_mm, width_mm, height_mm)`` avec
    inversion de l'axe Y (ligne 0 = haut). Les objets dont l'aire est < ``min_area_frac``
    de la matière totale sont ignorés (bruit/petits détails).
    """
    gray = img.convert("L")
    w, h = gray.size
    scale = min(1.0, max_px / max(1, max(w, h)))
    rw, rh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    arr = np.asarray(gray.resize((rw, rh), Image.LANCZOS))
    mask = arr < int(threshold)  # True = matière (objet)

    labels, n = _label(mask)
    if n == 0:
        return []
    total = int(mask.sum())
    min_area = max(20, int(total * float(min_area_frac)))

    r = max(0.2, diameter_mm / 2.0)
    px_per_mm_x = rw / max(1e-6, width_mm)
    px_per_mm_y = rh / max(1e-6, height_mm)
    offset_px = max(1, int(round((r + max(0.0, ring_mm)) * px_per_mm_y)))

    holes: list[list[tuple[float, float]]] = []
    for lab in range(1, n + 1):
        comp = labels == lab
        if int(comp.sum()) < min_area:
            continue
        rows = np.where(comp.any(axis=1))[0]
        if rows.size == 0:
            continue
        top, bottom = int(rows[0]), int(rows[-1])
        target = min(top + offset_px, bottom)
        cols = np.where(comp[target])[0]
        if cols.size:
            cx_px = _widest_run_center(cols)
            cy_px = float(target)
        else:  # repli : centroïde
            ys, xs = np.where(comp)
            cx_px, cy_px = float(xs.mean()), float(ys.mean())

        cx_mm = x_mm + cx_px / px_per_mm_x
        cy_mm = (y_mm + height_mm) - cy_px / px_per_mm_y  # flip Y
        holes.append(vector.circle_path(round(cx_mm, 3), round(cy_mm, 3), r))

    return holes
