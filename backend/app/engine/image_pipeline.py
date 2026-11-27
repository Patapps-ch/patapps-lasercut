"""Moteur image -> trame (§6.1 du contrat ARCHITECTURE.md).

Chargement d'image (alpha aplati sur fond blanc), ajustements
(luminosité/contraste/gamma/inversion) et tramage (diffusion d'erreur ou
seuil), le tout en numpy de façon déterministe.

Convention de sortie (impérative) : tableau ``uint8`` où
``0 = brûler le plus`` et ``255 = ne pas brûler`` (papier blanc).
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageFilter

from ..models import DitherMode, ImageAdjust

# Limite de sécurité sur le nombre total de pixels générés par la trame.
MAX_RASTER_PIXELS = 40_000_000

# --------------------------------------------------------------------------- #
# Noyaux de diffusion d'erreur                                                 #
# --------------------------------------------------------------------------- #
# Chaque noyau est décrit comme une liste de (dx, dy, poids) ; ``dy`` est
# positif vers les lignes suivantes (sens de balayage haut->bas du tableau).
# Le diviseur normalise la somme des poids. Tous déterministes.
_KERNELS: dict[str, tuple[list[tuple[int, int, float]], float]] = {
    # Floyd–Steinberg
    DitherMode.floyd.value: (
        [
            (1, 0, 7.0),
            (-1, 1, 3.0),
            (0, 1, 5.0),
            (1, 1, 1.0),
        ],
        16.0,
    ),
    # Atkinson (diffuse 6/8 de l'erreur, le reste est perdu volontairement)
    DitherMode.atkinson.value: (
        [
            (1, 0, 1.0),
            (2, 0, 1.0),
            (-1, 1, 1.0),
            (0, 1, 1.0),
            (1, 1, 1.0),
            (0, 2, 1.0),
        ],
        8.0,
    ),
    # Jarvis, Judice & Ninke
    DitherMode.jarvis.value: (
        [
            (1, 0, 7.0),
            (2, 0, 5.0),
            (-2, 1, 3.0),
            (-1, 1, 5.0),
            (0, 1, 7.0),
            (1, 1, 5.0),
            (2, 1, 3.0),
            (-2, 2, 1.0),
            (-1, 2, 3.0),
            (0, 2, 5.0),
            (1, 2, 3.0),
            (2, 2, 1.0),
        ],
        48.0,
    ),
    # Stucki
    DitherMode.stucki.value: (
        [
            (1, 0, 8.0),
            (2, 0, 4.0),
            (-2, 1, 2.0),
            (-1, 1, 4.0),
            (0, 1, 8.0),
            (1, 1, 4.0),
            (2, 1, 2.0),
            (-2, 2, 1.0),
            (-1, 2, 2.0),
            (0, 2, 4.0),
            (1, 2, 2.0),
            (2, 2, 1.0),
        ],
        42.0,
    ),
    # Sierra (Sierra-3, « complet »)
    DitherMode.sierra.value: (
        [
            (1, 0, 5.0),
            (2, 0, 3.0),
            (-2, 1, 2.0),
            (-1, 1, 4.0),
            (0, 1, 5.0),
            (1, 1, 4.0),
            (2, 1, 2.0),
            (-1, 2, 2.0),
            (0, 2, 3.0),
            (1, 2, 2.0),
        ],
        32.0,
    ),
}


# --------------------------------------------------------------------------- #
# Chargement                                                                   #
# --------------------------------------------------------------------------- #
def load_image(data: bytes) -> Image.Image:
    """Charge une image (PNG/JPG…) depuis des octets.

    L'éventuelle transparence est aplatie sur un fond **blanc** (le blanc =
    « ne pas brûler »), afin que les zones transparentes ne soient pas gravées.
    Retourne une image RGB.
    """
    img = Image.open(io.BytesIO(data))
    img.load()

    # Aplatissement de l'alpha sur fond blanc.
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        composited = Image.alpha_composite(background, rgba)
        return composited.convert("RGB")

    return img.convert("RGB")


def load_alpha(data: bytes, *, px_w: int, px_h: int) -> np.ndarray | None:
    """Canal alpha ORIGINAL de l'image, redimensionné à ``(px_w, px_h)``.

    Sert UNIQUEMENT à l'aperçu : les zones transparentes de l'image source restent
    transparentes à l'écran (on voit le calque de référence / le plateau au
    travers) au lieu d'être aplaties en blanc opaque. La gravure, elle, aplatit
    déjà la transparence sur blanc (= ne grave pas). Renvoie ``None`` si l'image
    est entièrement opaque (pas de canal alpha).
    """
    img = Image.open(io.BytesIO(data))
    img.load()
    has_alpha = (
        img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
    )
    if not has_alpha:
        return None
    alpha = img.convert("RGBA").getchannel("A")
    if px_w >= 1 and px_h >= 1 and alpha.size != (px_w, px_h):
        alpha = alpha.resize((px_w, px_h), Image.LANCZOS)
    return np.asarray(alpha, dtype=np.uint8)


# --------------------------------------------------------------------------- #
# Ajustements (numpy, déterministes)                                           #
# --------------------------------------------------------------------------- #
def _apply_adjustments(gray: np.ndarray, adjust: ImageAdjust) -> np.ndarray:
    """Applique luminosité, contraste, gamma puis inversion.

    Entrée et sortie : tableau float64 en niveaux de gris dans [0, 255].
    Convention d'entrée : 0 = noir (sera brûlé), 255 = blanc.
    """
    out = gray.astype(np.float64)

    # Luminosité : décalage additif. -100..100 -> -255..255.
    brightness = float(np.clip(adjust.brightness, -100.0, 100.0))
    out = out + brightness * 2.55

    # Contraste : pivot autour de 127.5. -100..100 -> facteur multiplicatif.
    contrast = float(np.clip(adjust.contrast, -100.0, 100.0))
    factor = (259.0 * (contrast + 255.0)) / (255.0 * (259.0 - contrast))
    out = factor * (out - 127.5) + 127.5

    out = np.clip(out, 0.0, 255.0)

    # Gamma : appliqué sur la valeur normalisée [0,1]. 0.1..3.0.
    gamma = float(np.clip(adjust.gamma, 0.1, 3.0))
    if gamma != 1.0:
        out = 255.0 * np.power(out / 255.0, 1.0 / gamma)
        out = np.clip(out, 0.0, 255.0)

    # Inversion (négatif).
    if adjust.invert:
        out = 255.0 - out

    return out


# --------------------------------------------------------------------------- #
# Tramage                                                                      #
# --------------------------------------------------------------------------- #
def _dither_error_diffusion(gray: np.ndarray, mode: str) -> np.ndarray:
    """Diffusion d'erreur (Floyd-Steinberg, Atkinson, Jarvis, Stucki, Sierra).

    Entrée : float64 [0,255]. Sortie : uint8 à 0 (noir) ou 255 (blanc).
    Implémentation déterministe ligne par ligne, gauche -> droite.

    Performance : on travaille sur des LISTES Python (l'indexation élément par
    élément d'un tableau NumPy est ~10x plus lente), avec exactement les mêmes
    opérations dans le même ordre : résultat identique au bit près.
    """
    offsets, divisor = _KERNELS[mode]
    taps = [(dx, dy, weight / divisor) for dx, dy, weight in offsets]
    height, width = gray.shape
    rows: list[list[float]] = gray.astype(np.float64).tolist()
    out = np.empty((height, width), dtype=np.uint8)

    for y in range(height):
        nexts = [rows[y + k] if y + k < height else None for k in range(3)]
        cur = nexts[0]
        line = bytearray(width)  # 0 = noir (brûler) par défaut
        for x in range(width):
            old = cur[x]
            if old >= 128.0:
                new = 255.0
                line[x] = 255
            else:
                new = 0.0
            err = old - new
            if err == 0.0:
                continue
            for dx, dy, w in taps:
                nx = x + dx
                if 0 <= nx < width:
                    target = nexts[dy]
                    if target is not None:
                        target[nx] += err * w
        out[y] = np.frombuffer(bytes(line), dtype=np.uint8)

    return out


def _dither(gray: np.ndarray, adjust: ImageAdjust) -> np.ndarray:
    """Applique le mode de tramage choisi et renvoie un tableau uint8.

    - ``none``       : niveaux de gris 0..255 (PWM line-to-line).
    - ``threshold``  : binaire 0/255 selon ``adjust.threshold``.
    - autres modes   : diffusion d'erreur binaire 0/255.
    """
    mode = adjust.dither.value

    if mode == DitherMode.none.value:
        # PWM (niveaux de gris) : on QUANTIFIE en ~24 niveaux. Ainsi les pixels
        # voisins partagent souvent la même puissance -> les segments G1 fusionnent
        # -> beaucoup moins de micro-déplacements (flux réseau fluide, gravure qui
        # ne bégaie pas). Le blanc (255) reste à 255 (= ne pas brûler).
        levels = 24
        g = np.clip(gray, 0.0, 255.0)
        q = np.rint(g / 255.0 * (levels - 1)) / (levels - 1) * 255.0
        return np.clip(np.rint(q), 0, 255).astype(np.uint8)

    if mode == DitherMode.threshold.value:
        thr = float(np.clip(adjust.threshold, 0, 255))
        # >= seuil -> blanc (255 = ne pas brûler), sinon noir (0 = brûler).
        return np.where(gray >= thr, 255, 0).astype(np.uint8)

    return _dither_error_diffusion(gray, mode)


# --------------------------------------------------------------------------- #
# Pipeline complet                                                             #
# --------------------------------------------------------------------------- #
def _gray_adjusted(
    img: Image.Image,
    *,
    width_mm: float,
    height_mm: float,
    line_interval_mm: float,
    adjust: ImageAdjust,
) -> np.ndarray:
    """Niveaux de gris AJUSTÉS en float64 [0,255], AVANT tramage.

    Redimensionne aux dimensions cibles (pixels carrés = pas de ligne), convertit
    en L, applique la netteté puis luminosité/contraste/gamma/inversion.
    Convention : 0 = noir (brûlé le plus), 255 = blanc.
    """
    if line_interval_mm <= 0:
        raise ValueError("line_interval_mm doit être strictement positif")

    px_w = max(1, int(round(width_mm / line_interval_mm)))
    px_h = max(1, int(round(height_mm / line_interval_mm)))
    if px_w * px_h > MAX_RASTER_PIXELS:
        raise ValueError(
            "Image trop grande pour cet intervalle de ligne : "
            "réduis la taille ou augmente l'intervalle"
        )
    resized = img.resize((px_w, px_h), Image.LANCZOS)

    gray_img = resized.convert("L")  # luminance ITU-R 601 (PIL "L")

    # Accentuation / netteté (masque flou) avant la courbe tonale. 0 = off.
    sharpen = float(np.clip(adjust.sharpen, 0.0, 100.0))
    if sharpen > 0.0:
        percent = int(round(sharpen * 3.0))  # 0..300 %
        gray_img = gray_img.filter(
            ImageFilter.UnsharpMask(radius=2, percent=percent, threshold=2)
        )

    gray = np.asarray(gray_img, dtype=np.float64)
    return _apply_adjustments(gray, adjust)


def to_gray(
    img: Image.Image,
    *,
    width_mm: float,
    height_mm: float,
    line_interval_mm: float,
    adjust: ImageAdjust,
) -> np.ndarray:
    """Niveaux de gris ajustés en ``uint8`` (SANS tramage).

    Sert de carte de profondeur pour la gravure RELIEF (``engine.relief``), qui
    quantifie ensuite en couches. Convention : 0 = noir, 255 = blanc.
    """
    gray = _gray_adjusted(
        img, width_mm=width_mm, height_mm=height_mm, line_interval_mm=line_interval_mm, adjust=adjust
    )
    return np.clip(np.rint(gray), 0, 255).astype(np.uint8)


def to_raster(
    img: Image.Image,
    *,
    width_mm: float,
    height_mm: float,
    line_interval_mm: float,
    adjust: ImageAdjust,
) -> np.ndarray:
    """Convertit une image PIL en trame ``uint8`` prête pour la gravure.

    Niveaux de gris ajustés (``_gray_adjusted``) puis tramage choisi.
    Convention de sortie : ``0 = brûler le plus``, ``255 = ne pas brûler``.
    """
    gray = _gray_adjusted(
        img, width_mm=width_mm, height_mm=height_mm, line_interval_mm=line_interval_mm, adjust=adjust
    )
    return _dither(gray, adjust)
