"""Rendu de texte gravé : Pillow -> trame uint8, gravée via raster.raster_gcode.

Le texte est rendu dans une petite image à la résolution du job (1/line_interval),
seuillée en 1-bit (traits nets), puis renvoyée comme trame (0 = brûler, 255 = fond)
avec ses dimensions mm. ``job.build_job`` la grave à la position du texte.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# Polices candidates (dans l'ordre). En conteneur : fonts-dejavu-core installé.
# En dev local (Windows/macOS/Linux) : on tente des polices système usuelles.
_FONT_CANDIDATES: dict[bool, tuple[str, ...]] = {
    False: (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    ),
    True: (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "/Library/Fonts/Arial Bold.ttf",
    ),
}


def _load_font(size_px: int, bold: bool):
    """Charge une police TrueType à la taille voulue, sinon police par défaut."""
    for path in _FONT_CANDIDATES[bold]:
        try:
            return ImageFont.truetype(path, size_px)
        except Exception:
            continue
    # Repli : police par défaut. Sur Pillow >= 10.1, load_default(size) est
    # VECTORIELLE et mise à l'échelle ; sinon bitmap fixe (~10 px, dev seulement).
    try:
        return ImageFont.load_default(size=size_px)
    except TypeError:
        return ImageFont.load_default()


def render_text_raster(
    text: str, *, height_mm: float, line_interval_mm: float, bold: bool = False
) -> tuple[np.ndarray, float, float]:
    """Rend ``text`` en trame uint8 (0 = brûler, 255 = fond) + dimensions mm.

    Renvoie un tableau vide (taille 0) si le texte est vide ou non rendu.
    """
    content = (text or "").strip("\n")
    if not content.strip():
        return np.zeros((0, 0), dtype=np.uint8), 0.0, 0.0

    interval = max(0.01, line_interval_mm)
    target_cap_px = max(8, round(height_mm / interval))
    # Hauteur de capitale ≈ 0,7 × taille de police pour DejaVu/Arial.
    # Plafond de sécurité : évite une image démesurée (DecompressionBomb) sur une
    # hauteur aberrante. ~2000 px couvre très largement la zone 100 mm.
    size_px = max(8, min(2000, round(target_cap_px / 0.7)))
    font = _load_font(size_px, bold)
    spacing = max(1, round(size_px * 0.25))
    pad = 2
    empty = (np.zeros((0, 0), dtype=np.uint8), 0.0, 0.0)

    # Mesure + rendu sous garde : toute erreur (taille démesurée, DecompressionBomb,
    # police défaillante) renvoie une trame vide plutôt que de planter le job.
    try:
        probe = ImageDraw.Draw(Image.new("L", (8, 8), 255))
        bbox = probe.multiline_textbbox((0, 0), content, font=font, spacing=spacing)
        w = int(bbox[2] - bbox[0])
        h = int(bbox[3] - bbox[1])
        if w <= 0 or h <= 0:
            return empty
        img = Image.new("L", (w + 2 * pad, h + 2 * pad), 255)
        ImageDraw.Draw(img).multiline_text(
            (pad - bbox[0], pad - bbox[1]), content, fill=0, font=font, spacing=spacing
        )
        arr = np.asarray(img, dtype=np.uint8)
    except Exception:
        return empty

    # 1-bit : traits nets (gravure de texte = contour plein noir).
    arr = np.where(arr < 128, np.uint8(0), np.uint8(255))
    px_h, px_w = arr.shape
    return arr, px_w * interval, px_h * interval
