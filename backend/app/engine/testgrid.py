"""Générateur de grille de test matière (calibration puissance/vitesse).

Grave une matrice de carrés : colonnes = puissance croissante (gauche->droite),
lignes = vitesse croissante (haut->bas). Chaque carré est rempli en raster avec
un lead-in laser éteint (overscan) pour que la mise en vitesse se fasse hors zone
brûlée : le rendu d'un carré reflète donc la VRAIE gravure à ce réglage (important
vu la faible accélération du Pixi + le mode M4 dynamique).

Les valeurs (puissance sous chaque colonne, vitesse à gauche de chaque ligne) sont
gravées avec une police 7 segments (M3 constant, pour des traits fins nets), afin
que la grille soit auto-documentée sur la matière.

Sortie déterministe.
"""

from __future__ import annotations

from ..models import (
    LaserMode,
    TestBidirSpec,
    TestFocusSpec,
    TestGridSpec,
    TestMinPowerSpec,
)
from .gcode_builder import fmt_move, footer, header
from .job import estimate_time

# --------------------------------------------------------------------------- #
# Police 7 segments : pour chaque chiffre, les segments allumés.              #
#   a=haut  b=haut-droit  c=bas-droit  d=bas  e=bas-gauche  f=haut-gauche  g=milieu
# --------------------------------------------------------------------------- #
_SEGMENTS: dict[str, str] = {
    "0": "abcdef",
    "1": "bc",
    "2": "abged",
    "3": "abgcd",
    "4": "fgbc",
    "5": "afgcd",
    "6": "afgedc",
    "7": "abc",
    "8": "abcdefg",
    "9": "abcdfg",
}

# Paramètres de gravure des étiquettes (traits fins, M3 constant = lisible).
_LABEL_S_RATIO = 0.45  # 45 % de puissance
_LABEL_FEED = 1200  # mm/min
_CHAR_H = 4.0  # hauteur d'un chiffre (mm)
_CHAR_W = 2.4  # largeur d'un chiffre (mm)
_CHAR_GAP = 1.2  # espace entre chiffres (mm)
_LABEL_PAD = 2.0  # marge entre étiquette et grille (mm)


def _linspace_int(a: int, b: int, n: int) -> list[int]:
    """n valeurs entières réparties linéairement de a à b inclus."""
    if n <= 1:
        return [int(round(a))]
    return [int(round(a + (b - a) * i / (n - 1))) for i in range(n)]


def _text_width(text: str) -> float:
    """Largeur totale (mm) d'une chaîne de chiffres rendue en 7 segments."""
    if not text:
        return 0.0
    return len(text) * _CHAR_W + (len(text) - 1) * _CHAR_GAP


def _digit_segments(ch: str, dx: float, dy: float) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Segments (paires de points) d'un chiffre au coin bas-gauche (dx, dy)."""
    w, h = _CHAR_W, _CHAR_H
    hm = dy + h / 2
    coords = {
        "a": ((dx, dy + h), (dx + w, dy + h)),
        "b": ((dx + w, dy + h), (dx + w, hm)),
        "c": ((dx + w, hm), (dx + w, dy)),
        "d": ((dx, dy), (dx + w, dy)),
        "e": ((dx, hm), (dx, dy)),
        "f": ((dx, dy + h), (dx, hm)),
        "g": ((dx, hm), (dx + w, hm)),
    }
    return [coords[s] for s in _SEGMENTS.get(ch, "")]


def _label_gcode(text: str, x: float, y: float, *, s: int, feed: int) -> list[str]:
    """G-code gravant ``text`` (chiffres) au coin bas-gauche (x, y), M3 constant."""
    lines: list[str] = ["M3 S0"]
    dx = x
    for ch in text:
        for (p0, p1) in _digit_segments(ch, dx, y):
            lines.append(fmt_move("0", x=p0[0], y=p0[1]))  # rejoint le début (laser off en mode laser)
            lines.append(fmt_move("1", x=p1[0], y=p1[1], f=feed, s=s))  # trace le segment
        dx += _CHAR_W + _CHAR_GAP
    lines.append("M5 S0")
    return lines


def _fill_cell(
    x0: float, y0: float, size: float, *, line_interval: float, s: int, feed: int,
    mode_word: str, overscan: float, passes: int,
) -> list[str]:
    """Remplit un carré en raster (unidirectionnel) avec lead-in laser éteint.

    Chaque ligne : G0 au début du lead-in (laser off), G1 jusqu'au bord du carré à
    S0 (mise en vitesse), puis G1 à travers le carré à la puissance S (zone brûlée).
    """
    lines: list[str] = [f"{mode_word} S0"]
    n = max(1, int(round(size / line_interval)))
    lead = max(0.0, overscan)
    for _ in range(max(1, passes)):
        for i in range(n + 1):
            yy = y0 + min(size, i * line_interval)
            lines.append(fmt_move("0", x=x0 - lead, y=yy))  # début du lead-in (laser off)
            if lead > 0:
                lines.append(fmt_move("1", x=x0, f=feed, s=0))  # accélération, laser éteint
            lines.append(fmt_move("1", x=x0 + size, f=feed, s=s))  # brûlure à pleine vitesse
    lines.append("M5 S0")
    return lines


def build_test_grid(spec: TestGridSpec) -> tuple[list[str], dict]:
    """Construit le G-code d'une grille de test + les métadonnées.

    :return: (lignes_gcode, meta) où meta = {bbox, line_count, est_time_s,
             warnings, powers, speeds}.
    """
    n_cols = max(1, spec.power_steps)
    n_rows = max(1, spec.speed_steps)
    powers = [max(1, min(100, p)) for p in _linspace_int(spec.power_min, spec.power_max, n_cols)]
    speeds = [max(1, s) for s in _linspace_int(spec.speed_min, spec.speed_max, n_rows)]

    cell = spec.cell_mm
    gap = spec.gap_mm
    ox, oy = spec.origin_x, spec.origin_y
    step = cell + gap
    mode_word = spec.laser_mode.value
    label_s = int(round(_LABEL_S_RATIO * spec.s_max))

    lines: list[str] = header(laser_mode=spec.laser_mode)

    # --- Remplissage des cellules ---
    for r in range(n_rows):
        # Ligne 0 = haut (vitesse min) ; le haut a le Y le plus grand.
        y0 = oy + (n_rows - 1 - r) * step
        feed = speeds[r]
        for c in range(n_cols):
            x0 = ox + c * step
            s_val = int(round(powers[c] / 100.0 * spec.s_max))
            lines += _fill_cell(
                x0, y0, cell, line_interval=spec.line_interval_mm, s=s_val, feed=feed,
                mode_word=mode_word, overscan=spec.overscan_mm, passes=spec.passes,
            )

    # --- Étiquettes (valeurs gravées en bordure) ---
    if spec.labels:
        # Puissances : sous chaque colonne, centrées.
        label_y_power = oy - _LABEL_PAD - _CHAR_H
        for c in range(n_cols):
            text = str(powers[c])
            cx = ox + c * step + cell / 2
            lx = cx - _text_width(text) / 2
            lines += _label_gcode(text, lx, label_y_power, s=label_s, feed=_LABEL_FEED)
        # Vitesses : à gauche de chaque ligne, alignées à droite.
        for r in range(n_rows):
            text = str(speeds[r])
            row_y = oy + (n_rows - 1 - r) * step + cell / 2 - _CHAR_H / 2
            lx = ox - _LABEL_PAD - _text_width(text)
            lines += _label_gcode(text, lx, row_y, s=label_s, feed=_LABEL_FEED)

    lines += footer(return_home=spec.return_home)

    # --- Bornes et validation zone 100x100 ---
    grid_right = ox + (n_cols - 1) * step + cell
    grid_top = oy + (n_rows - 1) * step + cell
    # Étiquettes : étendent vers la gauche (vitesses) et le bas (puissances).
    max_speed_w = max((_text_width(str(s)) for s in speeds), default=0.0)
    label_left = ox - _LABEL_PAD - max_speed_w if spec.labels else ox
    label_bottom = (oy - _LABEL_PAD - _CHAR_H) if spec.labels else oy
    min_x = min(ox - spec.overscan_mm, label_left)
    min_y = min(oy, label_bottom)
    bbox = (round(min_x, 3), round(min_y, 3), round(grid_right, 3), round(grid_top, 3))

    warnings: list[str] = []
    if min_x < 0 or min_y < 0 or grid_right > 100 or grid_top > 100:
        warnings.append(
            f"La grille déborde la zone 100x100 mm (emprise {min_x:.0f},{min_y:.0f} -> "
            f"{grid_right:.0f},{grid_top:.0f}). Réduire le nombre de pas, la taille des "
            f"carrés ou l'origine."
        )

    meta = {
        "bbox": bbox,
        "line_count": len(lines),
        "est_time_s": estimate_time(lines),
        "warnings": warnings,
        "powers": powers,
        "speeds": speeds,
    }
    return lines, meta


# --------------------------------------------------------------------------- #
# Test de décalage bidirectionnel (scanning offset)                            #
# --------------------------------------------------------------------------- #
def _linspace_float(a: float, b: float, n: int) -> list[float]:
    """n valeurs flottantes réparties linéairement de a à b inclus."""
    if n <= 1:
        return [float(a)]
    return [a + (b - a) * i / (n - 1) for i in range(n)]


def _bidir_bar(
    x0: float, y0: float, width: float, height: float, offset: float, *,
    line_interval: float, s: int, feed: int, lead: float,
) -> list[str]:
    """Grave une barre verticale pleine en balayage ALLER-RETOUR.

    Les lignes « retour » (droite->gauche) sont décalées de ``offset`` en X. À la
    bonne valeur, les bords gauche/droit de la barre sont nets ; sinon ils sont
    dédoublés en dents de scie. Lead-in laser éteint pour graver à vitesse établie.
    """
    lines: list[str] = ["M3 S0"]
    n = max(1, int(round(height / line_interval)))
    x1 = x0 + width
    direction_lr = True
    for i in range(n + 1):
        yy = y0 + min(height, i * line_interval)
        dx = offset if not direction_lr else 0.0
        if direction_lr:
            lines.append(fmt_move("0", x=x0 - lead + dx, y=yy))
            if lead > 0:
                lines.append(fmt_move("1", x=x0 + dx, f=feed, s=0))
            lines.append(fmt_move("1", x=x1 + dx, f=feed, s=s))
        else:
            lines.append(fmt_move("0", x=x1 + lead + dx, y=yy))
            if lead > 0:
                lines.append(fmt_move("1", x=x1 + dx, f=feed, s=0))
            lines.append(fmt_move("1", x=x0 + dx, f=feed, s=s))
        direction_lr = not direction_lr
    lines.append("M5 S0")
    return lines


def build_bidir_test(spec: TestBidirSpec) -> tuple[list[str], dict]:
    """Construit le G-code d'un test de décalage bidirectionnel + métadonnées.

    Peigne de barres verticales gravées en aller-retour, chacune avec un décalage
    candidat différent. La barre aux bords les plus nets donne le ``bidir_offset_mm``
    à reporter dans les réglages de gravure.

    :return: (lignes_gcode, meta) où meta = {bbox, line_count, est_time_s,
             warnings, offsets}.
    """
    n = max(2, spec.offset_steps)
    offsets = [round(o, 3) for o in _linspace_float(spec.offset_min_mm, spec.offset_max_mm, n)]

    ox, oy = spec.origin_x, spec.origin_y
    bw = max(0.3, spec.bar_width_mm)
    bh = max(2.0, spec.bar_height_mm)
    gap = max(0.0, spec.gap_mm)
    step = bw + gap
    feed = max(1, spec.speed)
    s_val = int(round(max(1, min(100, spec.power)) / 100.0 * spec.s_max))
    li = max(0.02, spec.line_interval_mm)
    lead = 5.0  # lead-in laser éteint : grave à vitesse établie (offset = pure latence)
    label_s = int(round(_LABEL_S_RATIO * spec.s_max))

    lines: list[str] = header(laser_mode=LaserMode.constant)

    for i, off in enumerate(offsets):
        x0 = ox + i * step
        lines += _bidir_bar(
            x0, oy, bw, bh, off, line_interval=li, s=s_val, feed=feed, lead=lead
        )
        if spec.labels:
            # Étiquette = NUMÉRO de barre (1..N) ; la légende des offsets est
            # renvoyée dans la réponse (le '-' n'existe pas en 7 segments).
            label = str(i + 1)
            cx = x0 + bw / 2
            lx = cx - _text_width(label) / 2
            lines += _label_gcode(
                label, lx, oy - _LABEL_PAD - _CHAR_H, s=label_s, feed=_LABEL_FEED
            )

    lines += footer(return_home=spec.return_home)

    # --- Bornes et validation zone 100x100 ---
    grid_right = ox + (n - 1) * step + bw
    max_off = max(abs(o) for o in offsets) if offsets else 0.0
    min_x = ox - lead - max_off
    max_x = grid_right + lead + max_off
    min_y = (oy - _LABEL_PAD - _CHAR_H) if spec.labels else oy
    grid_top = oy + bh
    bbox = (round(min_x, 3), round(min_y, 3), round(max_x, 3), round(grid_top, 3))

    warnings: list[str] = []
    if min_x < 0 or min_y < 0 or max_x > 100 or grid_top > 100:
        warnings.append(
            f"Le test déborde la zone 100x100 mm (emprise {min_x:.0f},{min_y:.0f} -> "
            f"{max_x:.0f},{grid_top:.0f}). Réduire le nombre de barres, leur taille "
            f"ou l'origine."
        )

    meta = {
        "bbox": bbox,
        "line_count": len(lines),
        "est_time_s": estimate_time(lines),
        "warnings": warnings,
        "offsets": offsets,
    }
    return lines, meta


# --------------------------------------------------------------------------- #
# Test du seuil min-power (point d'amorçage)                                   #
# --------------------------------------------------------------------------- #
def build_minpower_test(spec: TestMinPowerSpec) -> tuple[list[str], dict]:
    """Construit le G-code d'un test de seuil min-power + métadonnées.

    Peigne de barres pleines à puissance croissante, vitesse fixe. La première
    barre laissant une marque visible donne le seuil d'amorçage du matériau.
    """
    n = max(2, spec.power_steps)
    powers = [max(0, min(100, p)) for p in _linspace_int(spec.power_min, spec.power_max, n)]
    ox, oy = spec.origin_x, spec.origin_y
    bw = max(0.5, spec.bar_width_mm)
    bh = max(2.0, spec.bar_height_mm)
    gap = max(0.0, spec.gap_mm)
    step = bw + gap
    feed = max(1, spec.speed)
    li = max(0.02, spec.line_interval_mm)
    lead = 5.0
    label_s = int(round(_LABEL_S_RATIO * spec.s_max))

    lines: list[str] = header(laser_mode=LaserMode.constant)

    for i, p in enumerate(powers):
        x0 = ox + i * step
        s_val = int(round(p / 100.0 * spec.s_max))
        if s_val > 0:  # 0 % = aucune marque : on laisse la case vide (juste l'étiquette)
            lines += _bidir_bar(
                x0, oy, bw, bh, 0.0, line_interval=li, s=s_val, feed=feed, lead=lead
            )
        if spec.labels:
            text = str(p)
            cx = x0 + bw / 2
            lx = cx - _text_width(text) / 2
            lines += _label_gcode(
                text, lx, oy - _LABEL_PAD - _CHAR_H, s=label_s, feed=_LABEL_FEED
            )

    lines += footer(return_home=spec.return_home)

    grid_right = ox + (n - 1) * step + bw
    min_x = ox - lead
    max_x = grid_right + lead
    min_y = (oy - _LABEL_PAD - _CHAR_H) if spec.labels else oy
    grid_top = oy + bh
    bbox = (round(min_x, 3), round(min_y, 3), round(max_x, 3), round(grid_top, 3))

    warnings: list[str] = []
    if min_x < 0 or min_y < 0 or max_x > 100 or grid_top > 100:
        warnings.append(
            f"Le test déborde la zone 100x100 mm (emprise {min_x:.0f},{min_y:.0f} -> "
            f"{max_x:.0f},{grid_top:.0f}). Réduire le nombre de barres ou l'origine."
        )

    meta = {
        "bbox": bbox,
        "line_count": len(lines),
        "est_time_s": estimate_time(lines),
        "warnings": warnings,
        "powers": powers,
    }
    return lines, meta


# --------------------------------------------------------------------------- #
# Rampe de focus (sans axe Z) : trait fin + règle graduée                      #
# --------------------------------------------------------------------------- #
def build_focus_ramp(spec: TestFocusSpec) -> tuple[list[str], dict]:
    """Construit le G-code d'une rampe de focus + métadonnées.

    Trait vertical fin (sa largeur révèle la mise au point) + graduation en mm.
    L'utilisateur incline la matière le long du trait : la portion la plus FINE
    donne la hauteur de focus optimale, lue sur la règle.
    """
    cx = spec.origin_x
    y0 = spec.origin_y
    length = max(5.0, spec.length_mm)
    feed = max(1, spec.speed)
    s_val = int(round(max(1, min(100, spec.power)) / 100.0 * spec.s_max))
    tick = max(1.0, spec.tick_every_mm)
    label_s = int(round(_LABEL_S_RATIO * spec.s_max))

    lines: list[str] = header(laser_mode=LaserMode.constant)

    # Trait vertical fin (multi-passes optionnel pour bien le marquer).
    lines.append("M3 S0")
    for _ in range(max(1, spec.passes)):
        lines.append(fmt_move("0", x=cx, y=y0))
        lines.append(fmt_move("1", x=cx, y=y0 + length, f=feed, s=s_val))
    lines.append("M5 S0")

    # Graduations : tick à droite + valeur mm gravée, tous les ``tick`` mm.
    n_ticks = int(length // tick)
    for k in range(n_ticks + 1):
        mm = k * tick
        ty = y0 + mm
        lines.append("M3 S0")
        lines.append(fmt_move("0", x=cx + 1.0, y=ty))
        lines.append(fmt_move("1", x=cx + 4.0, y=ty, f=_LABEL_FEED, s=label_s))
        lines.append("M5 S0")
        if spec.labels:
            txt = str(int(round(mm)))
            lines += _label_gcode(
                txt, cx + 5.0, ty - _CHAR_H / 2.0, s=label_s, feed=_LABEL_FEED
            )

    lines += footer(return_home=spec.return_home)

    label_w = _text_width("00")
    min_x = cx - 1.0
    max_x = cx + 5.0 + (label_w if spec.labels else 0.0)
    min_y = y0 - _CHAR_H / 2.0
    max_y = y0 + length + _CHAR_H / 2.0
    bbox = (round(min_x, 3), round(min_y, 3), round(max_x, 3), round(max_y, 3))

    warnings: list[str] = []
    if min_x < 0 or min_y < 0 or max_x > 100 or max_y > 100:
        warnings.append(
            f"La rampe déborde la zone 100x100 mm (emprise {min_x:.0f},{min_y:.0f} -> "
            f"{max_x:.0f},{max_y:.0f}). Réduire la longueur ou l'origine."
        )

    meta = {
        "bbox": bbox,
        "line_count": len(lines),
        "est_time_s": estimate_time(lines),
        "warnings": warnings,
    }
    return lines, meta
