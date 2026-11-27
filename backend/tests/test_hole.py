"""Tests du trou d'accroche (œillet) : géométrie vectorielle + intégration job."""

from __future__ import annotations

import base64
import io
import math
import re

from PIL import Image

from app.engine.job import build_job
from app.engine.vector import circle_path, slot_path
from app.models import CutParams, HoleSpec, JobSpec, Placement


def _cut_block_spans(gcode: list[str]) -> list[float]:
    """Étendue en X de chaque bloc de découpe (entre M3 et M5)."""
    spans: list[float] = []
    xs: list[float] = []
    in_block = False
    for ln in gcode:
        if ln.startswith("M3"):
            in_block, xs = True, []
        elif ln.startswith("M5") and in_block:
            in_block = False
            if xs:
                spans.append(max(xs) - min(xs))
        elif in_block:
            m = re.search(r"X(-?\d+\.?\d*)", ln)
            if m:
                xs.append(float(m.group(1)))
    return spans


def _full_black_png(w: int = 40, h: int = 40) -> str:
    """PNG entièrement noir -> silhouette = cadre plein (contour unique)."""
    buf = io.BytesIO()
    Image.new("L", (w, h), 0).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_circle_path_ferme_et_rayon() -> None:
    """circle_path renvoie un anneau fermé dont tous les points sont au bon rayon."""
    p = circle_path(10.0, 10.0, 2.0)
    assert p[0] == p[-1]
    assert len(p) >= 13
    for x, y in p:
        assert abs(math.hypot(x - 10.0, y - 10.0) - 2.0) < 0.02


def test_slot_path_capsule() -> None:
    """slot_path renvoie une capsule fermée plus longue que large."""
    p = slot_path(0.0, 0.0, 12.0, 3.0)
    assert p[0] == p[-1]
    xs = [x for x, _ in p]
    ys = [y for _, y in p]
    assert (max(xs) - min(xs)) > (max(ys) - min(ys))
    assert abs((max(xs) - min(xs)) - 12.0) < 0.1  # longueur totale ~12
    assert abs((max(ys) - min(ys)) - 3.0) < 0.1  # largeur ~3


def test_job_oeillet_ajoute_de_la_decoupe() -> None:
    """En mode cut, ajouter un œillet ajoute un chemin de découpe au programme."""
    base = JobSpec(
        image_b64=_full_black_png(),
        op="cut",
        placement=Placement(x_mm=10, y_mm=10, width_mm=40, height_mm=40),
    )
    g_sans, _ = build_job(base)
    g_avec, prepared = build_job(
        base.model_copy(update={"hole": HoleSpec(kind="round", x_mm=30, y_mm=45, diameter_mm=4)})
    )
    assert "M3" in "\n".join(g_avec)  # découpe en puissance constante
    assert len(g_avec) > len(g_sans)  # l'œillet a bien ajouté des lignes
    assert prepared.line_count == len(g_avec)


def test_oeillet_perce_avant_contour_meme_si_plus_grand() -> None:
    """Sécurité : l'œillet est percé AVANT le contour même si son aire est plus grande."""
    spec = JobSpec(
        op="cut",
        placement=Placement(x_mm=20, y_mm=20, width_mm=10, height_mm=10),
        cut=CutParams(shape="rounded_rect", margin_mm=0, corner_radius_mm=0, power=100, speed=300, passes=1),
        hole=HoleSpec(kind="round", x_mm=25, y_mm=25, diameter_mm=20),  # œillet > pièce
    )
    g, prepared = build_job(spec)
    spans = _cut_block_spans(g)
    assert len(spans) == 2
    # Le 1er bloc découpé est l'œillet (Ø20 ≈ 20 mm), AVANT le contour (~10 mm).
    assert spans[0] > 15.0 and spans[0] > spans[1]
    # Et le débordement de l'œillet hors de la pièce est signalé.
    assert any("trou d'accroche" in w.lower() for w in prepared.warnings)


def test_oeillet_integre_au_contour() -> None:
    """Œillet intégré : l'anneau fusionne avec la silhouette -> le contour bombe autour du trou."""
    spec = JobSpec(
        image_b64=_full_black_png(),  # carré plein 40x40
        op="cut",
        placement=Placement(x_mm=10, y_mm=10, width_mm=40, height_mm=40),  # dessin sur [10..50]
        cut=CutParams(shape="silhouette", margin_mm=0, smoothing=0, power=100, speed=300, passes=1),
        hole=HoleSpec(kind="round", x_mm=30, y_mm=50, diameter_mm=4, integrate=True, ring_mm=3),
    )
    g, prepared = build_job(spec)
    _, _, _, y1 = prepared.bbox_mm
    # L'œillet (disque r=5 centré sur le bord haut y=50) fait DÉPASSER le contour vers le haut.
    assert y1 > 51.0
    # Deux blocs de découpe : le trou interne + le contour englobant (avec la bosse).
    assert len(_cut_block_spans(g)) == 2


def test_bbox_exclut_le_retour_origine() -> None:
    """La bbox du job reflète l'emprise réelle, sans l'étirer jusqu'à (0,0)."""
    spec = JobSpec(
        image_b64=_full_black_png(),
        op="engrave",
        placement=Placement(x_mm=40, y_mm=40, width_mm=30, height_mm=30),
        return_home=True,
    )
    _, prepared = build_job(spec)
    x0, y0, _, _ = prepared.bbox_mm
    # ~ placement (40,40) à l'overscan près (~2 mm en X) : surtout PAS étiré à (0,0).
    assert x0 >= 35.0 and y0 >= 38.0
