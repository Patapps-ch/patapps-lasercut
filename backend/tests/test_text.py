"""Tests du texte gravé (rendu Pillow -> trame) et de son intégration au job."""

from __future__ import annotations

from app.engine.job import build_job
from app.engine.text import render_text_raster
from app.models import JobSpec, Placement, TextSpec


def test_render_text_produit_des_pixels() -> None:
    """Un texte non vide produit une trame 2D avec des pixels à brûler (0)."""
    arr, w, h = render_text_raster("AB12", height_mm=8.0, line_interval_mm=0.2)
    assert arr.ndim == 2 and arr.size > 0
    assert (arr == 0).any()  # au moins quelques pixels noirs (traits du texte)
    assert w > 0 and h > 0


def test_render_text_hauteur_enorme_sans_crash() -> None:
    """Une hauteur aberrante est plafonnée et ne fait PAS planter (pas de DecompressionBomb)."""
    arr, w, h = render_text_raster("TEXTE LONG", height_mm=500.0, line_interval_mm=0.1)
    assert arr.ndim == 2  # rendu borné ou trame vide, jamais d'exception


def test_render_text_vide() -> None:
    """Un texte vide / espaces renvoie une trame vide (ignorée par le job)."""
    arr, w, h = render_text_raster("   \n  ", height_mm=8.0, line_interval_mm=0.2)
    assert arr.size == 0
    assert w == 0 and h == 0


def test_job_texte_sans_image() -> None:
    """En gravure, un texte seul (sans image) produit bien du G-code de gravure."""
    spec = JobSpec(
        op="engrave",
        placement=Placement(x_mm=10, y_mm=10, width_mm=40, height_mm=40),
        text=TextSpec(text="Bonjour", x_mm=10, y_mm=10, height_mm=6.0),
    )
    g, prepared = build_job(spec)
    assert prepared.line_count > 0
    joined = "\n".join(g)
    assert "M4" in joined  # mode laser de gravure activé
    assert "G1" in joined  # lignes de gravure


def test_job_image_plus_texte() -> None:
    """Ajouter un texte à une gravure d'image augmente le nombre de lignes."""
    import base64
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("L", (24, 24), 0).save(buf, "PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    base = JobSpec(
        image_b64=b64,
        op="engrave",
        placement=Placement(x_mm=10, y_mm=10, width_mm=30, height_mm=30),
    )
    g_sans, _ = build_job(base)
    g_avec, _ = build_job(base.model_copy(update={"text": TextSpec(text="X", x_mm=5, y_mm=5, height_mm=6.0)}))
    assert len(g_avec) > len(g_sans)
