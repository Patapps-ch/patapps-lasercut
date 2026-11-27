"""Gravure RELIEF : multi-couches de profondeur à partir d'un niveau de gris.

L'image en niveaux de gris est vue comme une **carte de profondeur** : on grave
en ``levels`` passes ; à la passe k on brûle le masque des pixels qui doivent
atteindre AU MOINS cette profondeur. Un pixel de profondeur L est donc brûlé L
fois -> creusé d'autant. Deux usages (même moteur, sens de profondeur inversé) :

  - **relief 3D tactile** (bois) : ``deep_is_dark=True`` -> les zones sombres se
    creusent (les claires restent en surface).
  - **lithophane** (acrylique translucide, rétroéclairé) : ``deep_is_dark=False``
    -> les zones CLAIRES se creusent (matière fine -> laisse passer la lumière).

Chaque passe est un masque 1-bit envoyé à ``raster.raster_gcode`` (pleine
puissance) ; la profondeur vient du NOMBRE de passes, pas de la modulation de
puissance. Sortie déterministe.
"""

from __future__ import annotations

import numpy as np

from app.engine import raster
from app.models import EngraveParams


def relief_gcode(
    gray: np.ndarray,
    *,
    origin_x: float,
    origin_y: float,
    line_interval_mm: float,
    params: EngraveParams,
    s_max: int,
    levels: int,
    deep_is_dark: bool,
    bed_mm: float | None = None,
) -> list[str]:
    """Génère le G-code d'une gravure relief (``levels`` passes cumulées).

    :param gray: niveaux de gris uint8 (0=noir..255=blanc), carte de profondeur.
    :param levels: nombre de couches de profondeur (2..24).
    :param deep_is_dark: True = sombre creusé (relief bois) ; False = clair creusé
        (lithophane).
    """
    levels = max(2, min(int(levels), 24))
    b = gray.astype(np.float64) / 255.0  # 0=noir..1=blanc
    intensity = (1.0 - b) if deep_is_dark else b  # 0..1 (1 = plus profond)
    depth = np.clip(np.rint(intensity * levels), 0, levels).astype(np.int32)

    # Le nombre de passes vient des NIVEAUX ; on force 1 passe par couche.
    pass_params = params.model_copy(update={"passes": 1})

    lines: list[str] = []
    for k in range(1, levels + 1):
        burn = depth >= k  # pixels devant atteindre au moins la profondeur k
        if not bool(burn.any()):
            continue
        # Convention raster : 0 = brûler, 255 = ne pas brûler.
        mask = np.where(burn, 0, 255).astype(np.uint8)
        lines += raster.raster_gcode(
            mask,
            origin_x=origin_x,
            origin_y=origin_y,
            line_interval_mm=line_interval_mm,
            params=pass_params,
            s_max=s_max,
            bed_mm=bed_mm,
        )
    return lines


def preview_render(
    gray: np.ndarray,
    *,
    levels: int,
    deep_is_dark: bool,
    lithophane: bool = False,
) -> np.ndarray:
    """Rendu VISUEL du relief pour l'aperçu (jamais gravé) : HxWx3 uint8.

    Convertit le gris en profondeur quantifiée (mêmes ``levels`` que la gravure)
    puis en fait un aperçu lisible de ce que la pièce donnera :

      - **relief** : ombrage directionnel (emboss, lumière haut-gauche) -> aspect
        3D gravé, teinte bois ; les « marches » du relief ressortent en ressauts.
      - **lithophane** : rendu rétroéclairé -> plus la matière est fine (creusée),
        plus ça laisse passer la lumière (clair chaud sur fond sombre).
    """
    levels = max(2, min(int(levels), 24))
    b = gray.astype(np.float64) / 255.0
    intensity = (1.0 - b) if deep_is_dark else b
    depth = np.clip(np.rint(intensity * levels), 0, levels) / levels  # 0..1 (1 = creusé)

    if lithophane:
        glow = depth  # matière fine (creusée) = lumineuse une fois rétroéclairée
        rgb = np.stack(
            [0.14 + 0.86 * glow, 0.12 + 0.80 * glow, 0.09 + 0.66 * glow], axis=-1
        )
        return np.clip(rgb * 255.0, 0, 255).astype(np.uint8)

    # Emboss : surface = 1-profondeur ; ombrage par la normale sous lumière haut-gauche.
    height = 1.0 - depth
    if height.shape[0] < 2 or height.shape[1] < 2:  # garde-fou np.gradient
        height = np.atleast_2d(height)
    gy, gx = np.gradient(height)
    z = 4.0  # exagération verticale (les ressauts ressortent bien)
    nx, ny, nz = -gx * z, -gy * z, np.ones_like(height)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz)
    nx, ny, nz = nx / norm, ny / norm, nz / norm
    lx, ly, lz = -0.45, -0.55, 0.70  # lumière venant du haut-gauche
    lnorm = float(np.sqrt(lx * lx + ly * ly + lz * lz))
    lx, ly, lz = lx / lnorm, ly / lnorm, lz / lnorm
    shade = np.clip(nx * lx + ny * ly + nz * lz, 0.0, 1.0)
    lit = 0.35 + 0.65 * shade  # ambiante : ne pas noyer les creux dans le noir
    lit = lit * (1.0 - 0.30 * depth)  # creux un peu assombris (lecture de profondeur)
    tint = np.array([0.83, 0.66, 0.45])  # bois clair
    rgb = lit[..., None] * tint[None, None, :]
    return np.clip(rgb * 255.0, 0, 255).astype(np.uint8)
