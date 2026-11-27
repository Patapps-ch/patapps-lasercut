"""Tests du pipeline image -> trame (§6.1 / §12 du contrat).

Couvre :
  - les dimensions de la trame selon ``line_interval_mm`` (pixels carrés) ;
  - le déterminisme d'un tramage (Floyd-Steinberg et autres noyaux) ;
  - la convention de sortie ``0 = brûler`` / ``255 = ne pas brûler``.

Toutes les images de test sont générées à la volée (aucune ressource externe).
"""

from __future__ import annotations

import numpy as np
from PIL import Image

from app.engine.image_pipeline import load_alpha, load_image, to_raster
from app.models import DitherMode, ImageAdjust


# --------------------------------------------------------------------------- #
# Helpers de génération d'images                                              #
# --------------------------------------------------------------------------- #
def _gradient_image(w: int = 64, h: int = 64) -> Image.Image:
    """Image RGB en dégradé horizontal (noir à gauche -> blanc à droite)."""
    cols = np.linspace(0, 255, w, dtype=np.uint8)
    arr = np.tile(cols, (h, 1))  # (h, w)
    rgb = np.stack([arr, arr, arr], axis=-1)
    return Image.fromarray(rgb, mode="RGB")


def _solid_image(value: int, w: int = 32, h: int = 32) -> Image.Image:
    """Image RGB uniforme d'intensité ``value``."""
    arr = np.full((h, w, 3), value, dtype=np.uint8)
    return Image.fromarray(arr, mode="RGB")


# --------------------------------------------------------------------------- #
# Dimensions                                                                  #
# --------------------------------------------------------------------------- #
def test_dimensions_selon_line_interval() -> None:
    """largeur_px = round(width_mm/li), hauteur_px = round(height_mm/li)."""
    img = _gradient_image(50, 50)
    raster = to_raster(
        img,
        width_mm=50.0,
        height_mm=30.0,
        line_interval_mm=0.10,
        adjust=ImageAdjust(dither=DitherMode.none),
    )
    # 50 / 0.10 = 500 colonnes ; 30 / 0.10 = 300 lignes.
    assert raster.shape == (300, 500)
    assert raster.dtype == np.uint8


def test_dimensions_pixels_carres() -> None:
    """Un pas plus grossier donne moins de pixels (pixels carrés = line_interval)."""
    img = _gradient_image()
    raster = to_raster(
        img,
        width_mm=20.0,
        height_mm=20.0,
        line_interval_mm=0.20,
        adjust=ImageAdjust(dither=DitherMode.threshold),
    )
    # 20 / 0.20 = 100 dans chaque dimension.
    assert raster.shape == (100, 100)


def test_dimensions_minimum_un_pixel() -> None:
    """Des dimensions très petites ne descendent jamais sous 1 px."""
    img = _solid_image(0)
    raster = to_raster(
        img,
        width_mm=0.05,
        height_mm=0.05,
        line_interval_mm=0.10,
        adjust=ImageAdjust(dither=DitherMode.none),
    )
    assert raster.shape == (1, 1)


# --------------------------------------------------------------------------- #
# Convention 0 = brûle / 255 = ne pas brûler                                  #
# --------------------------------------------------------------------------- #
def test_convention_noir_brule_blanc_pas() -> None:
    """Image noire -> 0 (brûle) ; image blanche -> 255 (ne brûle pas)."""
    adjust = ImageAdjust(dither=DitherMode.none)
    noir = to_raster(_solid_image(0), width_mm=5, height_mm=5,
                     line_interval_mm=0.5, adjust=adjust)
    blanc = to_raster(_solid_image(255), width_mm=5, height_mm=5,
                      line_interval_mm=0.5, adjust=adjust)
    assert int(noir.max()) == 0
    assert int(blanc.min()) == 255


def test_invert_inverse_la_convention() -> None:
    """L'inversion transforme le noir (brûle) en blanc (ne brûle pas)."""
    base = ImageAdjust(dither=DitherMode.none)
    inv = ImageAdjust(dither=DitherMode.none, invert=True)
    noir_normal = to_raster(_solid_image(0), width_mm=5, height_mm=5,
                            line_interval_mm=0.5, adjust=base)
    noir_inverse = to_raster(_solid_image(0), width_mm=5, height_mm=5,
                             line_interval_mm=0.5, adjust=inv)
    assert int(noir_normal.max()) == 0
    assert int(noir_inverse.min()) == 255


# --------------------------------------------------------------------------- #
# Tramages : sortie binaire / niveaux de gris                                 #
# --------------------------------------------------------------------------- #
def test_threshold_est_binaire() -> None:
    """Le mode threshold ne produit que 0 ou 255."""
    img = _gradient_image()
    raster = to_raster(
        img, width_mm=20, height_mm=20, line_interval_mm=0.5,
        adjust=ImageAdjust(dither=DitherMode.threshold, threshold=128),
    )
    assert set(np.unique(raster).tolist()).issubset({0, 255})


def test_floyd_est_binaire() -> None:
    """La diffusion d'erreur Floyd-Steinberg produit une trame 1-bit (0/255)."""
    img = _gradient_image()
    raster = to_raster(
        img, width_mm=20, height_mm=20, line_interval_mm=0.5,
        adjust=ImageAdjust(dither=DitherMode.floyd),
    )
    assert set(np.unique(raster).tolist()).issubset({0, 255})


def test_none_conserve_des_niveaux_de_gris() -> None:
    """Le mode none conserve des niveaux intermédiaires (PWM)."""
    img = _gradient_image()
    raster = to_raster(
        img, width_mm=20, height_mm=20, line_interval_mm=0.5,
        adjust=ImageAdjust(dither=DitherMode.none),
    )
    uniques = np.unique(raster)
    # Un dégradé doit produire plus que les deux valeurs extrêmes.
    assert len(uniques) > 2


# --------------------------------------------------------------------------- #
# Déterminisme                                                                #
# --------------------------------------------------------------------------- #
def test_determinisme_floyd() -> None:
    """Mêmes entrées -> même trame Floyd-Steinberg (bit à bit)."""
    img = _gradient_image()
    kwargs = dict(width_mm=25, height_mm=25, line_interval_mm=0.25,
                  adjust=ImageAdjust(dither=DitherMode.floyd))
    r1 = to_raster(img, **kwargs)
    r2 = to_raster(img, **kwargs)
    assert np.array_equal(r1, r2)


def test_determinisme_tous_les_noyaux() -> None:
    """Chaque noyau de diffusion d'erreur est reproductible à l'identique."""
    img = _gradient_image()
    for mode in (DitherMode.atkinson, DitherMode.jarvis,
                 DitherMode.stucki, DitherMode.sierra):
        kwargs = dict(width_mm=20, height_mm=20, line_interval_mm=0.4,
                      adjust=ImageAdjust(dither=mode))
        r1 = to_raster(img, **kwargs)
        r2 = to_raster(img, **kwargs)
        assert np.array_equal(r1, r2), f"Tramage non déterministe : {mode}"
        assert set(np.unique(r1).tolist()).issubset({0, 255})


# --------------------------------------------------------------------------- #
# load_image : alpha aplati sur blanc                                         #
# --------------------------------------------------------------------------- #
def test_load_image_alpha_sur_blanc() -> None:
    """Les zones transparentes deviennent blanches (= ne pas brûler)."""
    # Image RGBA : pixel opaque noir + pixel totalement transparent.
    rgba = Image.new("RGBA", (2, 1), (0, 0, 0, 255))
    rgba.putpixel((1, 0), (0, 0, 0, 0))  # transparent
    png_bytes = _to_png_bytes(rgba)

    img = load_image(png_bytes)
    assert img.mode == "RGB"
    # Pixel opaque noir reste noir ; pixel transparent devient blanc.
    assert img.getpixel((0, 0)) == (0, 0, 0)
    assert img.getpixel((1, 0)) == (255, 255, 255)


def test_load_image_png_simple() -> None:
    """Chargement d'un PNG RGB de base."""
    img = load_image(_to_png_bytes(_solid_image(128, 4, 4)))
    assert img.mode == "RGB"
    assert img.size == (4, 4)


def _to_png_bytes(img: Image.Image) -> bytes:
    """Encode une image PIL en octets PNG."""
    import io

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# Accentuation / netteté (unsharp mask)                                       #
# --------------------------------------------------------------------------- #
def _two_tone_image(w: int = 64, h: int = 64) -> Image.Image:
    """Image RGB à deux gris (100 à gauche, 160 à droite) : un bord en mi-tons."""
    arr = np.full((h, w), 100, dtype=np.uint8)
    arr[:, w // 2:] = 160
    rgb = np.stack([arr, arr, arr], axis=-1)
    return Image.fromarray(rgb, mode="RGB")


def test_sharpen_modifie_la_trame() -> None:
    """L'accentuation (sharpen>0) change le rendu près d'un bord en mi-tons."""
    img = _two_tone_image()
    base = to_raster(
        img, width_mm=10.0, height_mm=10.0, line_interval_mm=0.2,
        adjust=ImageAdjust(dither=DitherMode.none, sharpen=0.0),
    )
    sharp = to_raster(
        img, width_mm=10.0, height_mm=10.0, line_interval_mm=0.2,
        adjust=ImageAdjust(dither=DitherMode.none, sharpen=80.0),
    )
    assert base.shape == sharp.shape
    assert not np.array_equal(base, sharp)


def test_sharpen_zero_est_neutre() -> None:
    """sharpen=0 ne modifie pas la trame (comportement par défaut inchangé)."""
    img = _two_tone_image()
    a = to_raster(
        img, width_mm=10.0, height_mm=10.0, line_interval_mm=0.2,
        adjust=ImageAdjust(dither=DitherMode.none, sharpen=0.0),
    )
    b = to_raster(
        img, width_mm=10.0, height_mm=10.0, line_interval_mm=0.2,
        adjust=ImageAdjust(dither=DitherMode.none),
    )
    assert np.array_equal(a, b)


# --------------------------------------------------------------------------- #
# Transparence (aperçu) : load_alpha                                          #
# --------------------------------------------------------------------------- #
def _rgba_with_transparent_corner(w: int = 32, h: int = 32) -> Image.Image:
    """Image RGBA noire, quart haut-gauche transparent."""
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[..., 3] = 255  # opaque par défaut
    arr[: h // 2, : w // 2, 3] = 0  # coin haut-gauche transparent
    return Image.fromarray(arr, "RGBA")


def test_load_alpha_preserve_transparence() -> None:
    """load_alpha renvoie le masque alpha (≈0 où transparent, ≈255 où opaque)."""
    alpha = load_alpha(_to_png_bytes(_rgba_with_transparent_corner()), px_w=16, px_h=16)
    assert alpha is not None
    assert alpha.shape == (16, 16)
    assert alpha[0, 0] < 30  # coin transparent
    assert alpha[-1, -1] > 220  # coin opaque


def test_load_alpha_image_opaque_renvoie_none() -> None:
    """Une image sans transparence renvoie None (aperçu en niveaux de gris)."""
    assert load_alpha(_to_png_bytes(_solid_image(128)), px_w=10, px_h=10) is None
