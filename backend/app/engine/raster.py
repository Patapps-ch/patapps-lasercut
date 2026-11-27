"""Conversion d'une trame (ndarray) en G-code raster : §6.2 du contrat.

Balayage ligne par ligne en Y (du bas vers le haut), bidirectionnel optionnel.
Deux modes selon le tramage en amont (cf. ``image_pipeline.to_raster``) :

  - mode niveaux de gris (PWM)  : pixels 0..255, S est interpolé entre
    ``min_power`` et ``power`` ; 255 = laser éteint (déplacement rapide G0).
  - mode 1-bit (sortie 0 ou 255) : pixel 0 = brûle (S = power) ; 255 = éteint.

Convention de la trame (héritée du pipeline) : 0 = brûler le plus,
255 = ne pas brûler. La trame est indexée ``raster[row, col]`` avec ``row=0``
en haut de l'image ; on grave du bas vers le haut, donc on parcourt les lignes
de la dernière (bas) vers la première (haut).

Le G-code produit est **déterministe** : mêmes entrées -> même sortie.
"""

from __future__ import annotations

import numpy as np

from ..models import EngraveParams, LaserMode
from .gcode_builder import fmt_move


def raster_gcode(
    raster: "np.ndarray",
    *,
    origin_x: float,
    origin_y: float,
    line_interval_mm: float,
    params: EngraveParams,
    s_max: int,
    bed_mm: float | None = None,
) -> list[str]:
    """Génère le G-code de gravure raster d'une trame.

    :param raster: ndarray uint8 (lignes x colonnes), 0 = brûler, 255 = éteint.
    :param origin_x: X (mm) du coin bas-gauche de l'image dans la zone.
    :param origin_y: Y (mm) du coin bas-gauche de l'image.
    :param line_interval_mm: pas vertical/horizontal entre pixels (pixels carrés).
    :param params: paramètres de gravure (puissance, vitesse, passes, etc.).
    :param s_max: valeur de ``$30`` (S max = 100 %).
    :param bed_mm: largeur utile (mm) pour clamper l'overscan/le décalage bidir et
        éviter une sortie de zone (X négatif = alarme soft-limits). ``None`` =
        clamp uniquement les X négatifs.
    :return: liste de lignes G-code (sans séparateur).
    """
    arr = np.asarray(raster)
    lines: list[str] = []

    # Trame vide : rien à graver.
    if arr.ndim != 2 or arr.size == 0:
        return lines

    n_rows, n_cols = arr.shape

    # On déduit le mode depuis le contenu de la trame (le pipeline a déjà
    # appliqué le tramage) : trame purement 0/255 -> 1-bit, sinon PWM (gris).
    uniques = np.unique(arr)
    is_one_bit = bool(np.all((uniques == 0) | (uniques == 255)))
    pwm_mode = not is_one_bit

    s_full = max(0, round(params.power * s_max / 100.0))  # S pour pleine puissance
    s_floor = max(0, round(params.min_power * s_max / 100.0))  # plancher PWM

    def pixel_to_s(value: int) -> int:
        """Convertit une valeur de pixel (0..255) en valeur S GRBL.

        Renvoie 0 si le pixel ne doit pas brûler (laser éteint).
        """
        if pwm_mode:
            if value >= 255:
                return 0  # blanc -> éteint
            # 0 = noir = pleine puissance ; 254 -> proche du plancher.
            ratio = (255 - value) / 255.0  # 0..1 (1 = noir)
            s = s_floor + ratio * (s_full - s_floor)
            s_int = int(round(s))
            # Un pixel à brûler (value < 255) doit garder au moins S=1
            # pour ne pas être confondu avec un pixel éteint.
            return max(1, s_int) if s_full > 0 else 0
        # 1-bit : 0 -> brûle, 255 -> éteint.
        return s_full if value == 0 else 0

    # Choix du mode laser :
    #  - PWM (niveaux de gris) : TOUJOURS M3 (puissance CONSTANTE). En M4 la
    #    puissance suit la vitesse réelle ; sur une machine à faible accélération
    #    alimentée par le réseau, les micro-segments font chuter la puissance ~à
    #    zéro (gravure invisible). M3 garde la puissance quelle que soit la vitesse.
    #  - 1-bit (trait pur) + mode auto : M4 (gère l'accél, pas de sur-brûlure aux
    #    extrémités). Sinon on respecte le mode explicite (M3/M4) choisi.
    if pwm_mode:
        mode_word = "M3"
    elif params.laser_mode == LaserMode.auto:
        mode_word = "M4"
    else:
        mode_word = params.laser_mode.value
    feed = params.speed
    half_px = line_interval_mm / 2.0

    # Overscan : soit calculé depuis l'accélération (distance pour atteindre la
    # vitesse de consigne, d = v²/2a, + petite marge) afin que toute la zone brûlée
    # soit parcourue à vitesse CONSTANTE (sinon M3 sur-grave les bords en phase
    # d'accélération), soit la valeur manuelle. Clampé à la zone par ligne plus bas.
    if params.auto_overscan:
        v = max(1.0, float(feed) / 60.0)  # mm/s
        a = max(1.0, float(params.accel_mm_s2))  # mm/s²
        base_overscan = v * v / (2.0 * a) + 0.5
    else:
        base_overscan = max(0.0, params.overscan_mm)

    # Skip-white : seuil (mm) au-delà duquel une plage blanche INTERNE est franchie
    # en G0 rapide (gain de temps). En dessous, on la franchit en G1 à S0 (laser
    # éteint mais mouvement CONTINU) : sur une machine à faible accélération, éviter
    # le stop+rapide+stop d'un G0 réduit le stutter/banding entre les petits trous.
    skip_white = max(0.0, params.skip_white_mm)

    def _clamp_edge(x: float) -> float:
        """Borne un X extrême (lead-in/out) à la zone : jamais < 0, jamais > bed."""
        x = max(0.0, x)
        if bed_mm is not None:
            x = min(bed_mm, x)
        return x

    # En-tête de bloc : activer le laser à S0 (sécurité) puis graver.
    def col_center_x(col: int) -> float:
        """X (mm) du centre du pixel de colonne ``col``."""
        return origin_x + col * line_interval_mm + half_px

    def row_center_y(row: int) -> float:
        """Y (mm) du centre du pixel de ligne ``row`` (row 0 = haut)."""
        # La ligne du bas (row = n_rows-1) est la première gravée.
        return origin_y + (n_rows - 1 - row) * line_interval_mm + half_px

    # Construit les segments d'une ligne : liste de (col_start, col_end_excl, s).
    # Regroupe les pixels CONSECUTIFS de même valeur S.
    def line_segments(row_idx: int) -> list[tuple[int, int, int]]:
        row = arr[row_idx]
        segments: list[tuple[int, int, int]] = []
        seg_start = 0
        seg_s = pixel_to_s(int(row[0]))
        for col in range(1, n_cols):
            s = pixel_to_s(int(row[col]))
            if s != seg_s:
                segments.append((seg_start, col, seg_s))
                seg_start = col
                seg_s = s
        segments.append((seg_start, n_cols, seg_s))
        return segments

    # Génère le G-code d'une passe complète.
    def one_pass(pass_lines: list[str]) -> None:
        # On parcourt les lignes de la trame du bas (dernière) vers le haut.
        direction_lr = True  # True = gauche->droite, alterné si bidirectionnel
        for k in range(n_rows):
            row_idx = n_rows - 1 - k  # bas vers haut
            segments = line_segments(row_idx)
            # Ignore les lignes entièrement éteintes (rien à graver).
            if all(s == 0 for _, _, s in segments):
                # Inverser quand même le sens en bidirectionnel ? Non : on ne
                # se déplace pas, donc on garde le sens courant (déterministe).
                continue

            y = row_center_y(row_idx)

            # Bornes brûlées (en colonnes) pour calculer l'overscan.
            burn_cols = [(c0, c1) for (c0, c1, s) in segments if s != 0]
            first_burn_col = burn_cols[0][0]
            last_burn_col = burn_cols[-1][1] - 1  # dernière colonne brûlée (incluse)
            x_left = col_center_x(first_burn_col) - half_px  # bord gauche brûlé
            x_right = col_center_x(last_burn_col) + half_px  # bord droit brûlé

            # Décalage bidirectionnel : appliqué aux lignes « retour » (droite->gauche)
            # pour compenser la latence d'allumage du laser. À la bonne valeur, les
            # bords gravés en aller et en retour se réalignent (cf. test bidir).
            dx = params.bidir_offset_mm if (params.bidirectional and not direction_lr) else 0.0

            # Overscan clampé à la zone (jamais sous 0 à gauche ; jamais au-delà du
            # plateau à droite si bed_mm connu).
            ov_left = min(base_overscan, max(0.0, x_left))
            ov_right = base_overscan if bed_mm is None else min(base_overscan, max(0.0, bed_mm - x_right))

            if direction_lr:
                # Sens gauche -> droite.
                pass_lines.append(fmt_move("0", x=_clamp_edge(x_left - ov_left + dx), y=y))
                # Approche jusqu'au bord gauche de la zone brûlée (laser off).
                if ov_left > 0:
                    pass_lines.append(fmt_move("0", x=_clamp_edge(x_left + dx)))
                last_s: int | None = None
                for c0, c1, s in segments:
                    if c1 <= first_burn_col or c0 > last_burn_col:
                        continue  # hors zone brûlée (extrémités éteintes)
                    end_x = _clamp_edge(col_center_x(c1 - 1) + half_px + dx)
                    if s == 0:
                        # Plage blanche interne : G0 rapide si large, sinon G1 S0 continu.
                        if (c1 - c0) * line_interval_mm >= skip_white:
                            pass_lines.append(fmt_move("0", x=end_x))
                            last_s = None
                        elif last_s != 0:
                            pass_lines.append(fmt_move("1", x=end_x, f=feed, s=0))
                            last_s = 0
                        else:
                            pass_lines.append(fmt_move("1", x=end_x))
                    else:
                        if s != last_s:
                            pass_lines.append(fmt_move("1", x=end_x, f=feed, s=s))
                            last_s = s
                        else:
                            pass_lines.append(fmt_move("1", x=end_x))
                # Overscan de sortie (laser off).
                if ov_right > 0:
                    pass_lines.append(fmt_move("0", x=_clamp_edge(x_right + ov_right + dx)))
            else:
                # Sens droite -> gauche.
                pass_lines.append(fmt_move("0", x=_clamp_edge(x_right + ov_right + dx), y=y))
                if ov_right > 0:
                    pass_lines.append(fmt_move("0", x=_clamp_edge(x_right + dx)))
                last_s = None
                for c0, c1, s in reversed(segments):
                    if c1 <= first_burn_col or c0 > last_burn_col:
                        continue
                    start_seg_x = _clamp_edge(col_center_x(c0) - half_px + dx)
                    if s == 0:
                        # Plage blanche interne : G0 rapide si large, sinon G1 S0 continu.
                        if (c1 - c0) * line_interval_mm >= skip_white:
                            pass_lines.append(fmt_move("0", x=start_seg_x))
                            last_s = None
                        elif last_s != 0:
                            pass_lines.append(fmt_move("1", x=start_seg_x, f=feed, s=0))
                            last_s = 0
                        else:
                            pass_lines.append(fmt_move("1", x=start_seg_x))
                    else:
                        if s != last_s:
                            pass_lines.append(fmt_move("1", x=start_seg_x, f=feed, s=s))
                            last_s = s
                        else:
                            pass_lines.append(fmt_move("1", x=start_seg_x))
                if ov_left > 0:
                    pass_lines.append(fmt_move("0", x=_clamp_edge(x_left - ov_left + dx)))

            # Bidirectionnel : alterner le sens à la prochaine ligne brûlée.
            if params.bidirectional:
                direction_lr = not direction_lr

    # Mode laser : M4 (dynamique) ou M3 (constant), laser à S0 au départ.
    lines.append(f"{mode_word} S0")

    passes = max(1, params.passes)
    for _ in range(passes):
        one_pass(lines)

    # Coupe le laser en fin de bloc raster.
    lines.append("M5")
    return lines
