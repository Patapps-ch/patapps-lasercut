"""Tests du générateur de grille de test matière (engine/testgrid.py)."""

from __future__ import annotations

from app.engine.testgrid import (
    build_bidir_test,
    build_focus_ramp,
    build_minpower_test,
    build_test_grid,
)
from app.models import TestBidirSpec as BidirSpec  # alias : évite la collecte pytest (préfixe "Test")
from app.models import TestFocusSpec as FocusSpec  # alias : évite la collecte pytest (préfixe "Test")
from app.models import TestGridSpec as GridSpec  # alias : évite la collecte pytest (préfixe "Test")
from app.models import TestMinPowerSpec as MinSpec  # alias : évite la collecte pytest (préfixe "Test")


def test_grille_defaut_structure() -> None:
    """La grille par défaut produit un gcode cohérent + légende correcte."""
    lines, meta = build_test_grid(GridSpec())
    assert isinstance(lines, list) and all(isinstance(x, str) for x in lines)
    assert lines[0].startswith("G21")  # en-tête
    assert meta["powers"] == [10, 30, 50, 70, 90]
    assert meta["speeds"] == [1000, 2000, 3000, 4000]
    assert meta["line_count"] == len(lines)
    assert meta["est_time_s"] > 0
    assert meta["warnings"] == []
    x0, y0, x1, y1 = meta["bbox"]
    assert x0 >= 0 and y0 >= 0 and x1 <= 100 and y1 <= 100
    assert x1 > x0 and y1 > y0


def test_puissances_dans_le_gcode() -> None:
    """Les valeurs S des cellules correspondent aux puissances (s_max=1000)."""
    lines, _ = build_test_grid(GridSpec())
    text = "\n".join(lines)
    assert "S900" in text  # colonne 90 %
    assert "S100" in text  # colonne 10 %


def test_vitesses_dans_le_gcode() -> None:
    """Les avances F correspondent aux vitesses des lignes."""
    lines, _ = build_test_grid(GridSpec())
    text = "\n".join(lines)
    assert "F1000" in text
    assert "F4000" in text


def test_deterministe() -> None:
    """Mêmes entrées -> même gcode."""
    a, _ = build_test_grid(GridSpec())
    b, _ = build_test_grid(GridSpec())
    assert a == b


def test_debordement_signale() -> None:
    """Une grille trop grande pour 100x100 produit un avertissement."""
    spec = GridSpec(power_steps=10, speed_steps=10, cell_mm=12.0, gap_mm=4.0)
    _, meta = build_test_grid(spec)
    assert meta["warnings"]


def test_sans_labels_pas_de_m3() -> None:
    """Sans étiquettes, le mode M3 (réservé aux labels) n'apparaît pas (cellules en M4)."""
    lines, _ = build_test_grid(GridSpec(labels=False))
    text = "\n".join(lines)
    assert "M3" not in text


# --------------------------------------------------------------------------- #
# Test de décalage bidirectionnel                                              #
# --------------------------------------------------------------------------- #
def test_bidir_test_structure() -> None:
    """Le test bidir par défaut produit un gcode cohérent + légende des offsets."""
    lines, meta = build_bidir_test(BidirSpec())
    assert lines[0].startswith("G21")  # en-tête
    assert len(meta["offsets"]) == 7
    assert meta["offsets"][0] == -0.30
    assert meta["offsets"][-1] == 0.30
    assert meta["line_count"] == len(lines)
    assert meta["est_time_s"] > 0
    assert meta["warnings"] == []
    x0, y0, x1, y1 = meta["bbox"]
    assert x0 >= 0 and y0 >= 0 and x1 <= 100 and y1 <= 100
    text = "\n".join(lines)
    assert "M3 S0" in text and "M5" in text


def test_bidir_test_offset_modifie_le_gcode() -> None:
    """Des offsets différents produisent un gcode différent (décalage appliqué)."""
    a, _ = build_bidir_test(BidirSpec(offset_min_mm=0.0, offset_max_mm=0.0, offset_steps=2))
    b, _ = build_bidir_test(BidirSpec(offset_min_mm=-0.2, offset_max_mm=0.2, offset_steps=2))
    assert a != b


def test_bidir_test_deterministe() -> None:
    """Mêmes entrées -> même gcode."""
    a, _ = build_bidir_test(BidirSpec())
    b, _ = build_bidir_test(BidirSpec())
    assert a == b


# --------------------------------------------------------------------------- #
# Test de seuil min-power                                                       #
# --------------------------------------------------------------------------- #
def test_minpower_test_structure() -> None:
    """Le test min-power par défaut produit un gcode cohérent + légende powers."""
    lines, meta = build_minpower_test(MinSpec())
    assert lines[0].startswith("G21")
    assert len(meta["powers"]) == 16
    assert meta["powers"][0] == 0
    assert meta["powers"][-1] == 30
    assert meta["line_count"] == len(lines)
    assert meta["est_time_s"] > 0
    assert meta["warnings"] == []
    x0, y0, x1, y1 = meta["bbox"]
    assert x0 >= 0 and y0 >= 0 and x1 <= 100 and y1 <= 100
    assert "M5" in "\n".join(lines)


def test_minpower_test_deterministe() -> None:
    a, _ = build_minpower_test(MinSpec())
    b, _ = build_minpower_test(MinSpec())
    assert a == b


# --------------------------------------------------------------------------- #
# Rampe de focus                                                               #
# --------------------------------------------------------------------------- #
def test_focus_ramp_structure() -> None:
    """La rampe de focus par défaut produit un gcode cohérent dans la zone."""
    lines, meta = build_focus_ramp(FocusSpec())
    assert lines[0].startswith("G21")
    assert meta["line_count"] == len(lines)
    assert meta["est_time_s"] > 0
    assert meta["warnings"] == []
    x0, y0, x1, y1 = meta["bbox"]
    assert x0 >= 0 and y0 >= 0 and x1 <= 100 and y1 <= 100
    text = "\n".join(lines)
    assert "M3 S0" in text and "M5" in text


def test_focus_ramp_deterministe() -> None:
    a, _ = build_focus_ramp(FocusSpec())
    b, _ = build_focus_ramp(FocusSpec())
    assert a == b
