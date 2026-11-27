"""Tests du générateur de G-code raster (§6.2 / §12 du contrat).

Couvre : formes/structure de sortie, bbox des mouvements, mapping de puissance
(1-bit et PWM), présence de l'overscan, répétition des passes et déterminisme.

Les trames sont construites directement en numpy (uint8, 0 = brûle / 255 = off),
indépendamment du pipeline image, pour des assertions exactes.
"""

from __future__ import annotations

import re

import numpy as np

from app.engine.raster import raster_gcode
from app.models import EngraveParams, LaserMode

# --------------------------------------------------------------------------- #
# Helpers d'analyse du G-code                                                 #
# --------------------------------------------------------------------------- #
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _coords(lines: list[str]) -> tuple[list[float], list[float]]:
    """Extrait toutes les coordonnées X et Y présentes dans le G-code."""
    xs: list[float] = []
    ys: list[float] = []
    for line in lines:
        for token in line.split():
            if token.startswith("X"):
                xs.append(float(token[1:]))
            elif token.startswith("Y"):
                ys.append(float(token[1:]))
    return xs, ys


def _s_values(lines: list[str]) -> list[int]:
    """Valeurs S (puissance) trouvées sur les G1 (lignes de brûlure)."""
    vals: list[int] = []
    for line in lines:
        if line.startswith("G1"):
            for token in line.split():
                if token.startswith("S"):
                    vals.append(int(token[1:]))
    return vals


# --------------------------------------------------------------------------- #
# Structure / mode laser                                                       #
# --------------------------------------------------------------------------- #
def test_structure_mode_laser_et_extinction() -> None:
    """Le bloc raster active le mode laser à S0 et coupe (M5) en fin."""
    raster = np.array([[0, 0, 0]], dtype=np.uint8)
    params = EngraveParams(power=80, passes=1, laser_mode=LaserMode.dynamic,
                           overscan_mm=0.0)
    lines = raster_gcode(raster, origin_x=0, origin_y=0,
                         line_interval_mm=1.0, params=params, s_max=1000)
    assert lines[0] == "M4 S0"
    assert lines[-1] == "M5"


def test_mode_constant_m3() -> None:
    """Le mode constant émet M3 au lieu de M4."""
    raster = np.array([[0]], dtype=np.uint8)
    params = EngraveParams(laser_mode=LaserMode.constant, overscan_mm=0.0)
    lines = raster_gcode(raster, origin_x=0, origin_y=0,
                         line_interval_mm=1.0, params=params, s_max=1000)
    assert lines[0] == "M3 S0"


def test_trame_vide_renvoie_liste_vide() -> None:
    """Une trame vide ou non-2D ne produit aucun G-code."""
    params = EngraveParams()
    assert raster_gcode(np.array([], dtype=np.uint8), origin_x=0, origin_y=0,
                        line_interval_mm=0.1, params=params, s_max=1000) == []


def test_ligne_entierement_blanche_ignoree() -> None:
    """Une trame entièrement blanche (255) ne génère aucun mouvement G1."""
    raster = np.array([[255, 255, 255]], dtype=np.uint8)
    params = EngraveParams(power=50, overscan_mm=0.0)
    lines = raster_gcode(raster, origin_x=0, origin_y=0,
                         line_interval_mm=1.0, params=params, s_max=1000)
    # Seulement l'activation laser et l'extinction, aucun G1.
    assert not any(line.startswith("G1") for line in lines)


# --------------------------------------------------------------------------- #
# Bbox des mouvements                                                          #
# --------------------------------------------------------------------------- #
def test_bbox_sans_overscan() -> None:
    """Sans overscan, les X balaient toute la largeur de la trame brûlée.

    Trame 1x4 entièrement noire, pas de 1 mm, origine (10, 20). Les pixels sont
    centrés (centre = origin + col + 0.5), bords brûlés à 10.0 et 14.0.
    """
    raster = np.array([[0, 0, 0, 0]], dtype=np.uint8)
    params = EngraveParams(power=100, overscan_mm=0.0, auto_overscan=False,
                           bidirectional=False)
    lines = raster_gcode(raster, origin_x=10.0, origin_y=20.0,
                         line_interval_mm=1.0, params=params, s_max=1000)
    xs, ys = _coords(lines)
    assert min(xs) == 10.0
    assert max(xs) == 14.0
    # Une seule ligne -> Y constant, centré : 20 + 0.5 = 20.5.
    assert ys == [20.5]


def test_bbox_plusieurs_lignes_en_y() -> None:
    """Le balayage va du bas (Y faible) vers le haut (Y élevé)."""
    raster = np.array([[0, 0], [0, 0]], dtype=np.uint8)  # 2 lignes
    params = EngraveParams(power=100, overscan_mm=0.0, bidirectional=False)
    lines = raster_gcode(raster, origin_x=0.0, origin_y=0.0,
                         line_interval_mm=2.0, params=params, s_max=1000)
    _, ys = _coords(lines)
    # Lignes centrées à 1.0 (bas) puis 3.0 (haut), pas de 2 mm.
    assert min(ys) == 1.0
    assert max(ys) == 3.0
    # La première coordonnée Y émise est celle du bas.
    assert ys[0] == 1.0


# --------------------------------------------------------------------------- #
# Mapping de puissance                                                         #
# --------------------------------------------------------------------------- #
def test_mapping_puissance_1bit() -> None:
    """1-bit : un pixel noir grave à S = power% * s_max/100."""
    raster = np.array([[0]], dtype=np.uint8)
    params = EngraveParams(power=50, overscan_mm=0.0)
    lines = raster_gcode(raster, origin_x=0, origin_y=0,
                         line_interval_mm=1.0, params=params, s_max=1000)
    # 50 % de 1000 = 500.
    assert _s_values(lines) == [500]


def test_mapping_puissance_s_max_personnalise() -> None:
    """S est scalé sur s_max ($30) : power=100 % avec s_max=800 -> S800."""
    raster = np.array([[0]], dtype=np.uint8)
    params = EngraveParams(power=100, overscan_mm=0.0)
    lines = raster_gcode(raster, origin_x=0, origin_y=0,
                         line_interval_mm=1.0, params=params, s_max=800)
    assert _s_values(lines) == [800]


def test_mapping_pwm_niveaux_de_gris() -> None:
    """PWM : le noir (0) atteint la pleine puissance, le gris une valeur moindre.

    La trame contient des valeurs intermédiaires -> mode PWM. Le pixel le plus
    sombre (0) doit donner le S le plus élevé, le blanc (255) éteint le laser.
    """
    raster = np.array([[0, 128, 255]], dtype=np.uint8)
    params = EngraveParams(power=100, min_power=0, overscan_mm=0.0,
                           bidirectional=False)
    lines = raster_gcode(raster, origin_x=0, origin_y=0,
                         line_interval_mm=1.0, params=params, s_max=1000)
    s_vals = _s_values(lines)
    assert s_vals, "le PWM doit produire au moins un G1 avec S"
    # Pleine puissance atteinte sur le pixel noir.
    assert max(s_vals) == 1000
    # Aucun G1 ne dépasse s_full.
    assert all(0 < s <= 1000 for s in s_vals)


def test_pwm_min_power_plancher() -> None:
    """Le plancher min_power borne par le bas la puissance PWM."""
    raster = np.array([[0, 200]], dtype=np.uint8)  # valeurs -> PWM
    params = EngraveParams(power=100, min_power=20, overscan_mm=0.0,
                           bidirectional=False)
    lines = raster_gcode(raster, origin_x=0, origin_y=0,
                         line_interval_mm=1.0, params=params, s_max=1000)
    s_vals = _s_values(lines)
    # min_power=20 % -> plancher 200 ; tous les S de brûlure >= ~plancher.
    assert min(s_vals) >= 200


# --------------------------------------------------------------------------- #
# Overscan                                                                     #
# --------------------------------------------------------------------------- #
def test_overscan_present() -> None:
    """Avec overscan manuel, le déplacement déborde de overscan_mm de chaque côté.

    Trame 1x2 noire, pas 1 mm, origine 10 : bords brûlés 10.0 et 12.0.
    Overscan 2 mm (auto désactivé) -> X min = 8.0, X max = 14.0.
    """
    raster = np.array([[0, 0]], dtype=np.uint8)
    params = EngraveParams(power=100, overscan_mm=2.0, auto_overscan=False,
                           bidirectional=False)
    lines = raster_gcode(raster, origin_x=10.0, origin_y=0.0,
                         line_interval_mm=1.0, params=params, s_max=1000)
    xs, _ = _coords(lines)
    assert min(xs) == 8.0
    assert max(xs) == 14.0


def test_overscan_absent_si_zero() -> None:
    """Sans overscan (0 mm, auto off), aucun débordement hors de la zone brûlée."""
    raster = np.array([[0, 0]], dtype=np.uint8)
    params = EngraveParams(power=100, overscan_mm=0.0, auto_overscan=False,
                           bidirectional=False)
    lines = raster_gcode(raster, origin_x=0.0, origin_y=0.0,
                         line_interval_mm=1.0, params=params, s_max=1000)
    xs, _ = _coords(lines)
    assert min(xs) == 0.0
    assert max(xs) == 2.0


def test_overscan_g0_laser_eteint() -> None:
    """Les mouvements d'overscan sont des G0 (laser éteint)."""
    raster = np.array([[0, 0]], dtype=np.uint8)
    params = EngraveParams(power=100, overscan_mm=2.0, auto_overscan=False,
                           bidirectional=False)
    lines = raster_gcode(raster, origin_x=10.0, origin_y=0.0,
                         line_interval_mm=1.0, params=params, s_max=1000)
    # La position d'overscan extrême (X8.0 ou X14.0) n'apparaît que sur des G0.
    for line in lines:
        if "X8.000" in line or "X14.000" in line:
            assert line.startswith("G0"), f"overscan doit être un G0 : {line}"


# --------------------------------------------------------------------------- #
# Passes répétées                                                              #
# --------------------------------------------------------------------------- #
def test_passes_repetees() -> None:
    """passes=3 répète exactement 3 fois le bloc de gravure."""
    raster = np.array([[0, 0, 0]], dtype=np.uint8)
    p1 = EngraveParams(power=70, passes=1, overscan_mm=0.0, bidirectional=False)
    p3 = EngraveParams(power=70, passes=3, overscan_mm=0.0, bidirectional=False)
    lines1 = raster_gcode(raster, origin_x=0, origin_y=0,
                          line_interval_mm=1.0, params=p1, s_max=1000)
    lines3 = raster_gcode(raster, origin_x=0, origin_y=0,
                          line_interval_mm=1.0, params=p3, s_max=1000)
    # Le nombre de G1 de brûlure est multiplié par 3.
    g1_1 = sum(1 for line in lines1 if line.startswith("G1"))
    g1_3 = sum(1 for line in lines3 if line.startswith("G1"))
    assert g1_3 == g1_1 * 3


def test_passes_zero_traite_comme_une() -> None:
    """passes<=0 est borné à au moins une passe (défense en profondeur : l'API
    refuse déjà passes=0 à la validation, on contourne ici la validation)."""
    raster = np.array([[0]], dtype=np.uint8)
    params = EngraveParams(power=100, overscan_mm=0.0).model_copy(update={"passes": 0})
    lines = raster_gcode(raster, origin_x=0, origin_y=0,
                         line_interval_mm=1.0, params=params, s_max=1000)
    assert any(line.startswith("G1") for line in lines)


# --------------------------------------------------------------------------- #
# Déterminisme                                                                 #
# --------------------------------------------------------------------------- #
def test_determinisme() -> None:
    """Mêmes entrées -> G-code identique ligne par ligne."""
    rng = np.random.default_rng(42)
    raster = rng.choice([0, 255], size=(8, 8)).astype(np.uint8)
    params = EngraveParams(power=60, passes=2, overscan_mm=1.5,
                           bidirectional=True, laser_mode=LaserMode.dynamic)
    a = raster_gcode(raster, origin_x=3.0, origin_y=4.0,
                     line_interval_mm=0.2, params=params, s_max=1000)
    b = raster_gcode(raster, origin_x=3.0, origin_y=4.0,
                     line_interval_mm=0.2, params=params, s_max=1000)
    assert a == b


# --------------------------------------------------------------------------- #
# Auto-overscan (calculé depuis l'accélération) + clamp zone                   #
# --------------------------------------------------------------------------- #
def test_auto_overscan_depuis_accel() -> None:
    """auto_overscan calcule d = v²/2a + 0.5 et déborde de cette distance.

    speed 3000 mm/min = 50 mm/s, accel 300 mm/s² -> d = 50²/600 + 0.5 ≈ 4.667 mm.
    Trame 1x2 à l'origine 20 (assez loin des bords pour ne pas clamper).
    """
    raster = np.array([[0, 0]], dtype=np.uint8)
    params = EngraveParams(power=100, speed=3000, accel_mm_s2=300.0,
                           auto_overscan=True, bidirectional=False)
    lines = raster_gcode(raster, origin_x=20.0, origin_y=0.0, line_interval_mm=1.0,
                         params=params, s_max=1000, bed_mm=100.0)
    xs, _ = _coords(lines)
    assert abs(min(xs) - (20.0 - 4.667)) < 0.01  # bord gauche - overscan
    assert abs(max(xs) - (22.0 + 4.667)) < 0.01  # bord droit + overscan


def test_overscan_clamp_pas_de_x_negatif() -> None:
    """L'overscan ne produit jamais de X négatif (sortie de zone = alarme)."""
    raster = np.array([[0, 0]], dtype=np.uint8)
    params = EngraveParams(power=100, overscan_mm=5.0, auto_overscan=False,
                           bidirectional=False)
    lines = raster_gcode(raster, origin_x=0.0, origin_y=0.0, line_interval_mm=1.0,
                         params=params, s_max=1000, bed_mm=100.0)
    xs, _ = _coords(lines)
    assert min(xs) >= 0.0


def test_overscan_clamp_bord_droit_zone() -> None:
    """L'overscan de droite ne dépasse pas la largeur utile (bed_mm)."""
    raster = np.array([[0, 0]], dtype=np.uint8)
    params = EngraveParams(power=100, overscan_mm=5.0, auto_overscan=False,
                           bidirectional=False)
    # Bord droit brûlé à 100 (origine 98, 2 px de 1 mm) : pas d'overscan à droite.
    lines = raster_gcode(raster, origin_x=98.0, origin_y=0.0, line_interval_mm=1.0,
                         params=params, s_max=1000, bed_mm=100.0)
    xs, _ = _coords(lines)
    assert max(xs) <= 100.0


# --------------------------------------------------------------------------- #
# Mode laser auto (M4 trait / M3 gris)                                         #
# --------------------------------------------------------------------------- #
def test_mode_auto_choisit_m4_pour_trait() -> None:
    """En mode auto, une trame 1-bit (trait pur) grave en M4 (dynamique)."""
    raster = np.array([[0, 255, 0]], dtype=np.uint8)
    params = EngraveParams(laser_mode=LaserMode.auto, overscan_mm=0.0,
                           auto_overscan=False)
    lines = raster_gcode(raster, origin_x=0, origin_y=0, line_interval_mm=1.0,
                         params=params, s_max=1000)
    assert lines[0] == "M4 S0"


def test_mode_auto_force_m3_pour_gris() -> None:
    """En mode auto, une trame en niveaux de gris (PWM) grave en M3 (constant)."""
    raster = np.array([[0, 128, 255]], dtype=np.uint8)
    params = EngraveParams(laser_mode=LaserMode.auto, overscan_mm=0.0,
                           auto_overscan=False, bidirectional=False)
    lines = raster_gcode(raster, origin_x=0, origin_y=0, line_interval_mm=1.0,
                         params=params, s_max=1000)
    assert lines[0] == "M3 S0"


# --------------------------------------------------------------------------- #
# Compensation du décalage bidirectionnel                                      #
# --------------------------------------------------------------------------- #
def test_bidir_offset_decale_lignes_retour() -> None:
    """Le décalage bidir s'applique aux lignes « retour », pas aux lignes « aller ».

    Trame 2x2 noire, origine 0. Ligne aller (bas, dx=0) : brûlure jusqu'à X2.0.
    Ligne retour (haut, dx=0.5) : brûlure jusqu'à X0.5 (= 0.0 + offset).
    """
    raster = np.array([[0, 0], [0, 0]], dtype=np.uint8)
    params = EngraveParams(power=100, overscan_mm=0.0, auto_overscan=False,
                           bidirectional=True, bidir_offset_mm=0.5)
    lines = raster_gcode(raster, origin_x=0.0, origin_y=0.0, line_interval_mm=1.0,
                         params=params, s_max=1000)
    g1x = [
        float(t[1:])
        for line in lines if line.startswith("G1")
        for t in line.split() if t.startswith("X")
    ]
    assert 2.0 in g1x  # ligne aller : bord non décalé
    assert 0.5 in g1x  # ligne retour : bord décalé de l'offset


def test_bidir_offset_ignore_si_unidirectionnel() -> None:
    """Sans bidirectionnel, le décalage n'est jamais appliqué (toutes lignes aller)."""
    raster = np.array([[0, 0], [0, 0]], dtype=np.uint8)
    params = EngraveParams(power=100, overscan_mm=0.0, auto_overscan=False,
                           bidirectional=False, bidir_offset_mm=0.5)
    lines = raster_gcode(raster, origin_x=0.0, origin_y=0.0, line_interval_mm=1.0,
                         params=params, s_max=1000)
    g1x = [
        float(t[1:])
        for line in lines if line.startswith("G1")
        for t in line.split() if t.startswith("X")
    ]
    assert g1x == [2.0, 2.0]  # mêmes bornes, aucun décalage


# --------------------------------------------------------------------------- #
# Skip-white (gestion des plages blanches internes)                            #
# --------------------------------------------------------------------------- #
def test_skip_white_petit_gap_burn_through() -> None:
    """Un petit trou blanc (< seuil) est franchi en G1 S0 (continu, pas de G0)."""
    raster = np.array([[0, 255, 0]], dtype=np.uint8)  # trou interne de 1 mm
    params = EngraveParams(power=100, skip_white_mm=4.0, overscan_mm=0.0,
                           auto_overscan=False, bidirectional=False)
    lines = raster_gcode(raster, origin_x=0.0, origin_y=0.0, line_interval_mm=1.0,
                         params=params, s_max=1000)
    assert any(line.startswith("G1") and "S0" in line for line in lines)


def test_skip_white_grand_gap_rapide() -> None:
    """Un grand trou blanc (>= seuil) est franchi en G0 rapide (laser éteint)."""
    raster = np.array([[0, 0, 255, 255, 255, 255, 255, 0, 0]], dtype=np.uint8)  # trou 5 mm
    params = EngraveParams(power=100, skip_white_mm=4.0, overscan_mm=0.0,
                           auto_overscan=False, bidirectional=False)
    lines = raster_gcode(raster, origin_x=0.0, origin_y=0.0, line_interval_mm=1.0,
                         params=params, s_max=1000)
    assert any(line.startswith("G0") and "X7.000" in line for line in lines)
    assert not any(line.startswith("G1") and "S0" in line for line in lines)


def test_passes_zero_refuse_a_la_validation() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        EngraveParams(passes=0)
