"""Tests du formateur de G-code (§6.4 / §12 du contrat).

Vérifie ``fmt_move`` (formatage déterministe des mouvements) ainsi que le
``header`` et le ``footer`` du programme.
"""

from __future__ import annotations

from app.engine.gcode_builder import fmt_move, footer, header
from app.models import LaserMode


# --------------------------------------------------------------------------- #
# fmt_move                                                                     #
# --------------------------------------------------------------------------- #
def test_fmt_move_complet() -> None:
    """Exemple canonique du contrat : G + X/Y sur 3 décimales, F/S entiers."""
    assert fmt_move(1, x=10, y=5, f=3000, s=1000) == "G1 X10.000 Y5.000 F3000 S1000"


def test_fmt_move_g_str_ou_int() -> None:
    """Le code G accepte un entier ou une chaîne, sans changer le rendu."""
    assert fmt_move("0", x=0, y=0) == "G0 X0.000 Y0.000"
    assert fmt_move(0, x=0, y=0) == "G0 X0.000 Y0.000"


def test_fmt_move_omet_les_none() -> None:
    """Seuls les paramètres fournis (non None) apparaissent dans la ligne."""
    assert fmt_move(0, x=12.5) == "G0 X12.500"
    assert fmt_move(1, y=3.0, f=1500) == "G1 Y3.000 F1500"
    assert fmt_move(1, s=500) == "G1 S500"
    # Aucun mot d'axe / paramètre : seul le code G.
    assert fmt_move(1) == "G1"


def test_fmt_move_trois_decimales() -> None:
    """Les coordonnées sont arrondies à 3 décimales (sortie déterministe)."""
    assert fmt_move(1, x=1.23456, y=-2.0) == "G1 X1.235 Y-2.000"


def test_fmt_move_f_et_s_entiers_arrondis() -> None:
    """F et S sont des entiers arrondis (pas de décimales)."""
    assert fmt_move(1, f=2999.6, s=999.4) == "G1 F3000 S999"


def test_fmt_move_negatifs() -> None:
    """Les coordonnées négatives sont correctement formatées."""
    assert fmt_move(0, x=-5.5, y=-0.25) == "G0 X-5.500 Y-0.250"


# --------------------------------------------------------------------------- #
# header / footer                                                             #
# --------------------------------------------------------------------------- #
def test_header_modes_et_laser_off() -> None:
    """Le header établit G21/G90/G94 et coupe le laser (M5 + S0)."""
    lines = header(laser_mode=LaserMode.dynamic)
    assert lines == ["G21 G90 G94", "M5", "S0"]
    # Le laser n'est jamais allumé dans le header.
    assert not any(line in ("M3", "M4") for line in lines)


def test_header_identique_quel_que_soit_le_mode() -> None:
    """Le header ne dépend pas du mode laser (déterministe)."""
    assert header(laser_mode=LaserMode.dynamic) == header(laser_mode=LaserMode.constant)


def test_footer_avec_retour_origine() -> None:
    """Le footer coupe le laser puis retourne à l'origine si demandé."""
    lines = footer(return_home=True)
    assert lines[0] == "M5"
    assert lines[-1] == "G0 X0.000 Y0.000"


def test_footer_sans_retour_origine() -> None:
    """Sans retour origine : seul M5 (laser coupé)."""
    assert footer(return_home=False) == ["M5"]
