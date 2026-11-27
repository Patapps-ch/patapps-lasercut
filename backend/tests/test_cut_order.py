"""Tests de l'ordonnancement des chemins de découpe (trous internes avant contour)."""

from __future__ import annotations

from app.engine.job import _order_cut_paths, _polygon_area

# Grand contour externe (50x50 = aire 2500).
OUTER = [(0, 0), (50, 0), (50, 50), (0, 50), (0, 0)]
# Petit trou (5x5 = aire 25) et trou moyen (10x10 = aire 100), internes.
HOLE_SMALL = [(10, 10), (15, 10), (15, 15), (10, 15), (10, 10)]
HOLE_MED = [(30, 30), (40, 30), (40, 40), (30, 40), (30, 40), (30, 30)]


def test_aire_polygone() -> None:
    """L'aire (shoelace) est correcte, polygone fermé ou non."""
    assert _polygon_area(OUTER) == 2500.0
    assert _polygon_area(HOLE_SMALL) == 25.0


def test_trous_internes_avant_contour() -> None:
    """Les chemins internes (petite aire) sont émis AVANT le contour externe."""
    ordered = _order_cut_paths([OUTER, HOLE_MED, HOLE_SMALL])
    # Le grand contour externe doit être le DERNIER émis (pièce libérée en dernier).
    assert ordered[-1] == OUTER
    # Les trous passent avant le contour.
    assert ordered.index(HOLE_SMALL) < ordered.index(OUTER)
    assert ordered.index(HOLE_MED) < ordered.index(OUTER)
    # Entre internes : du plus petit au plus grand.
    assert ordered.index(HOLE_SMALL) < ordered.index(HOLE_MED)


def test_mono_contour_inchange() -> None:
    """Un seul contour : l'ordre est inchangé (pas de régression du cas courant)."""
    assert _order_cut_paths([OUTER]) == [OUTER]
