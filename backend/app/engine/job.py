"""Orchestration JobSpec -> programme G-code complet + métadonnées : §6.5 du contrat.

Décode l'image (data URL acceptée), exécute le pipeline image -> trame (gravure)
ou framing/découpe (cut), assemble header + corps + footer, calcule la bbox réelle
du placement, le nombre de lignes, l'estimation de durée et les avertissements de
débordement de la zone utile 100 x 100 mm.

Sortie déterministe : mêmes entrées -> mêmes lignes / mêmes métadonnées.
"""

from __future__ import annotations

import base64
import binascii
import math
import re
import uuid

from PIL import Image

from app.engine import contour, gcode_builder, image_pipeline, raster, relief, sources, vector
from app.engine import text as text_engine
from app.models import (
    CutShape,
    EngraveParams,
    LaserMode,
    LayerCutShape,
    HoleKind,
    HoleSpec,
    JobSpec,
    LayerEngraveMode,
    LayerKind,
    LayerOp,
    OpKind,
    PreparedJob,
)

# Zone utile de la Pixi 10W (mm). Tout débordement génère un avertissement.
BED_SIZE_MM = 100.0


# --------------------------------------------------------------------------- #
# Décodage de l'image                                                          #
# --------------------------------------------------------------------------- #
# data URL : "data:image/png;base64,XXXX". On capture la partie base64.
_DATA_URL_RE = re.compile(r"^data:[^;,]*(?:;[^,]*)*,(?P<payload>.*)$", re.DOTALL)


def _decode_image_b64(image_b64: str) -> bytes:
    """Décode une image base64, en acceptant le préfixe data URL.

    Lève ``ValueError`` si la chaîne n'est pas un base64 valide.
    """
    payload = image_b64.strip()
    match = _DATA_URL_RE.match(payload)
    if match:
        payload = match.group("payload")
    # Retire les espaces/sauts de ligne éventuels du base64.
    payload = "".join(payload.split())
    try:
        return base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"image_b64 invalide (base64 illisible) : {exc}") from exc


# --------------------------------------------------------------------------- #
# Estimation de durée                                                          #
# --------------------------------------------------------------------------- #
# Détecte un mot de mouvement G0..G3 en tête de ligne (raster et vector émettent
# "G0"/"G1" via fmt_move). Le second "G?" optionnel est une tolérance défensive ;
# le négatif lookahead évite de confondre G2x (ex. G21) avec un G2 (arc).
_MOVE_RE = re.compile(r"^G?G?(?P<mode>[0-3])(?![0-9])")
_X_RE = re.compile(r"X(-?\d+(?:\.\d+)?)")
_Y_RE = re.compile(r"Y(-?\d+(?:\.\d+)?)")
_F_RE = re.compile(r"F(\d+(?:\.\d+)?)")


def estimate_time(
    gcode: list[str], *, rapid_mm_min: float = 6000, accel_mm_s2: float | None = None
) -> float:
    """Estime la durée d'exécution (secondes) d'un programme G-code.

    Modèle simple mais déterministe : on cumule la longueur de chaque déplacement
    divisée par sa vitesse. Les déplacements rapides (G0) utilisent
    ``rapid_mm_min`` ; les tracés (G1/G2/G3) utilisent la dernière avance F vue
    (modale). On suit les coordonnées X/Y modales (G90 absolu). L'axe Z est ignoré
    (la Pixi n'en a pas). Les accélérations ne sont pas modélisées (estimation).

    :param gcode: lignes du programme (sans séparateur).
    :param rapid_mm_min: vitesse des déplacements rapides (mm/min).
    :param accel_mm_s2: accélération machine ($120). Si fournie, l'estimation tient
        compte des phases d'accélération / freinage (voir ``_estimate_with_accel``) :
        bien plus réaliste pour une gravure tramée (milliers d'allers-retours).
    :return: durée estimée en secondes (>= 0).
    """
    if accel_mm_s2 is not None and accel_mm_s2 > 0:
        return _estimate_with_accel(gcode, rapid_mm_min=rapid_mm_min, accel_mm_s2=accel_mm_s2)
    cur_x = 0.0
    cur_y = 0.0
    feed = 0.0  # avance modale courante (mm/min)
    total_min = 0.0  # temps cumulé en minutes
    rapid = max(1e-9, float(rapid_mm_min))

    for raw in gcode:
        line = raw.strip()
        if not line:
            continue
        move = _MOVE_RE.match(line)
        if not move:
            # Mise à jour de l'avance modale même hors ligne de mouvement (ex: "F3000").
            f_match = _F_RE.search(line)
            if f_match:
                feed = float(f_match.group(1))
            continue

        mode = move.group("mode")

        f_match = _F_RE.search(line)
        if f_match:
            feed = float(f_match.group(1))

        x_match = _X_RE.search(line)
        y_match = _Y_RE.search(line)
        new_x = float(x_match.group(1)) if x_match else cur_x
        new_y = float(y_match.group(1)) if y_match else cur_y

        dist = ((new_x - cur_x) ** 2 + (new_y - cur_y) ** 2) ** 0.5
        cur_x, cur_y = new_x, new_y

        if dist <= 0.0:
            continue

        if mode == "0":
            speed = rapid
        else:
            # Tracé : avance modale ; si jamais nulle, on retombe sur le rapide
            # pour éviter une division par zéro / une durée infinie.
            speed = feed if feed > 0.0 else rapid

        total_min += dist / speed

    return max(0.0, total_min * 60.0)


# Au-delà de ce changement de direction (cos 30°), GRBL ralentit fortement au
# virage : on le modélise comme un arrêt. En deçà, la vitesse est conservée.
_JUNCTION_COS = 0.866


def _estimate_with_accel(gcode: list[str], *, rapid_mm_min: float, accel_mm_s2: float) -> float:
    """Durée (s) avec un profil trapézoïdal par « course ».

    Une course = suite de déplacements de même type (G0 / G1) et de direction quasi
    identique : GRBL les enchaîne sans freiner (ex. une ligne de trame découpée en
    segments de puissance différente). Chaque course part et finit à l'arrêt, à la
    vitesse ``v`` (avance modale, ou rapide en G0) :
    t = L / v + v / a si la course est assez longue pour atteindre ``v``, sinon
    t = 2 * sqrt(L / a) (profil triangulaire).
    """
    a = float(accel_mm_s2)
    rapid = max(1e-9, float(rapid_mm_min)) / 60.0  # mm/s
    cur_x = cur_y = 0.0
    feed = 0.0
    total = 0.0
    run_len = 0.0
    run_v = 0.0
    run_mode = ""
    run_dir: tuple[float, float] | None = None

    def close_run() -> float:
        if run_len <= 0.0 or run_v <= 0.0:
            return 0.0
        if run_len >= run_v * run_v / a:
            return run_len / run_v + run_v / a
        return 2.0 * (run_len / a) ** 0.5

    for raw in gcode:
        line = raw.strip()
        if not line:
            continue
        f_match = _F_RE.search(line)
        if f_match:
            feed = float(f_match.group(1))
        move = _MOVE_RE.match(line)
        if not move:
            continue
        mode = move.group("mode")
        x_match = _X_RE.search(line)
        y_match = _Y_RE.search(line)
        new_x = float(x_match.group(1)) if x_match else cur_x
        new_y = float(y_match.group(1)) if y_match else cur_y
        dx, dy = new_x - cur_x, new_y - cur_y
        dist = (dx * dx + dy * dy) ** 0.5
        cur_x, cur_y = new_x, new_y
        if dist <= 0.0:
            continue
        v = rapid if mode == "0" else ((feed / 60.0) if feed > 0.0 else rapid)
        direction = (dx / dist, dy / dist)
        same = (
            run_dir is not None
            and mode == run_mode
            and direction[0] * run_dir[0] + direction[1] * run_dir[1] >= _JUNCTION_COS
        )
        if same:
            run_len += dist
            run_v = min(run_v, v)
        else:
            total += close_run()
            run_len, run_v, run_mode = dist, v, mode
        run_dir = direction
    total += close_run()
    return max(0.0, total)


# --------------------------------------------------------------------------- #
# Calcul de la bbox réelle                                                     #
# --------------------------------------------------------------------------- #
def _gcode_bbox(gcode: list[str]) -> tuple[float, float, float, float] | None:
    """Calcule la bbox (x0, y0, x1, y1) des points atteints par le programme.

    Suit les coordonnées modales X/Y. Renvoie ``None`` si aucun point n'est
    rencontré (programme sans mouvement).
    """
    cur_x = 0.0
    cur_y = 0.0
    seen = False
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")

    for raw in gcode:
        line = raw.strip()
        if not _MOVE_RE.match(line):
            continue
        x_match = _X_RE.search(line)
        y_match = _Y_RE.search(line)
        if x_match:
            cur_x = float(x_match.group(1))
        if y_match:
            cur_y = float(y_match.group(1))
        # On ne comptabilise que les lignes portant au moins une coordonnée.
        if x_match or y_match:
            seen = True
            min_x = min(min_x, cur_x)
            min_y = min(min_y, cur_y)
            max_x = max(max_x, cur_x)
            max_y = max(max_y, cur_y)

    if not seen:
        return None
    return (min_x, min_y, max_x, max_y)


# --------------------------------------------------------------------------- #
# Avertissements de zone                                                       #
# --------------------------------------------------------------------------- #
def _zone_warnings(bbox: tuple[float, float, float, float]) -> list[str]:
    """Génère les avertissements si la bbox déborde de la zone 100 x 100 mm."""
    warnings: list[str] = []
    x0, y0, x1, y1 = bbox
    if x0 < 0.0 or y0 < 0.0:
        warnings.append(
            "Le tracé sort de la zone (coordonnées négatives) : "
            f"coin bas-gauche ({x0:.1f}, {y0:.1f}) mm."
        )
    if x1 > BED_SIZE_MM or y1 > BED_SIZE_MM:
        warnings.append(
            "Le tracé dépasse la zone utile 100 x 100 mm : "
            f"coin haut-droit ({x1:.1f}, {y1:.1f}) mm."
        )
    return warnings


# --------------------------------------------------------------------------- #
# Ordonnancement des chemins de découpe (sécurité pièce)                       #
# --------------------------------------------------------------------------- #
def _polygon_area(path: list[tuple[float, float]]) -> float:
    """Aire absolue d'un polygone (formule du lacet / shoelace)."""
    pts = path[:-1] if len(path) > 1 and path[0] == path[-1] else path
    n = len(pts)
    if n < 3:
        return 0.0
    acc = 0.0
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        acc += x0 * y1 - x1 * y0
    return abs(acc) / 2.0


def _order_cut_paths(
    paths: list[list[tuple[float, float]]],
) -> list[list[tuple[float, float]]]:
    """Ordonne un GROUPE de chemins par aire croissante (le plus petit d'abord).

    Utilisé séparément sur les trous internes puis sur les contours externes :
    l'appelant émet TOUJOURS le groupe « trous » avant le groupe « contours »
    (cf. build_job), garantissant le perçage des trous avant la libération de la
    pièce, indépendamment des aires relatives. Tri stable -> déterministe.
    """
    return sorted(paths, key=_polygon_area)


def _paths_bbox(
    paths: list[list[tuple[float, float]]],
) -> tuple[float, float, float, float] | None:
    """Boîte englobante (x0,y0,x1,y1) d'un ensemble de polylignes, ou None si vide."""
    xs = [x for path in paths for x, _ in path]
    ys = [y for path in paths for _, y in path]
    if not xs or not ys:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _bbox_inside(
    inner: tuple[float, float, float, float],
    outer: tuple[float, float, float, float],
    *,
    guard: float = 0.0,
) -> bool:
    """Vrai si ``inner`` est contenu dans ``outer`` rétréci de ``guard`` (mm)."""
    ix0, iy0, ix1, iy1 = inner
    ox0, oy0, ox1, oy1 = outer
    return ix0 >= ox0 + guard and iy0 >= oy0 + guard and ix1 <= ox1 - guard and iy1 <= oy1 - guard


# --------------------------------------------------------------------------- #
# Corps multi-calques                                                          #
# --------------------------------------------------------------------------- #
def _mirror_axis(spec: JobSpec) -> float | None:
    """Axe du miroir (x -> axe - x) : centre de l'emprise des éléments, ou None."""
    if not (spec.mirror and spec.layers):
        return None
    xs0 = min(ly.placement.x_mm for ly in spec.layers)
    xs1 = max(ly.placement.x_mm + ly.placement.width_mm for ly in spec.layers)
    return xs0 + xs1


def _mirror_polys(polys: list[list[tuple[float, float]]], axis: float | None) -> list[list[tuple[float, float]]]:
    if axis is None:
        return polys
    return [[(round(axis - x, 3), y) for x, y in p] for p in polys]


def _build_layers_body(
    spec: JobSpec,
) -> tuple[list[str], list[list[tuple[float, float]]], list[list[tuple[float, float]]], list[str]]:
    """Gravure des calques + chemins de découpe des calques (sans les émettre).

    Grave chaque calque à sa position (ordre de la liste) et RENVOIE ses chemins
    de découpe (œillets auto = trous, contours = extérieurs) : c'est ``build_job``
    qui émet TOUTES les découpes du job en une fois, APRÈS toute la gravure
    (calques, image principale, texte), trous avant contours. Sinon une pièce
    découpée pourrait tomber avant d'avoir été gravée.
    Renvoie ``(engrave_body, hole_polys, cut_polys, warnings)``.
    """
    params = spec.params
    body: list[str] = []
    warnings: list[str] = []

    # engrave_cut appartient aux DEUX groupes : gravé d'abord, découpé ensuite.
    engrave_layers = [ly for ly in spec.layers if ly.op in (LayerOp.engrave, LayerOp.engrave_cut)]
    cut_layers = [ly for ly in spec.layers if ly.op in (LayerOp.cut, LayerOp.engrave_cut)]

    # Un élément qui DÉPASSE du plateau serait rogné en silence (la gravure raster
    # borne X) : on refuse clairement, comme pour le tracé hors plateau.
    for ly in spec.layers:
        pl = ly.placement
        if (
            pl.x_mm < -0.05
            or pl.y_mm < -0.05
            or pl.x_mm + pl.width_mm > BED_SIZE_MM + 0.05
            or pl.y_mm + pl.height_mm > BED_SIZE_MM + 0.05
        ):
            raise ValueError(
                f"L'élément « {ly.name or ly.kind.value} » dépasse du plateau "
                f"{BED_SIZE_MM:.0f} × {BED_SIZE_MM:.0f} mm : utilise « Ramener dans la plaque »."
            )

    # Miroir : symétrie verticale autour du centre de l'emprise des éléments
    # (x -> axe - x), pour que la composition reste au même endroit du plateau.
    mirror_axis = _mirror_axis(spec)

    # 1) Gravure de chaque calque à sa position/taille.
    for ly in engrave_layers:
        try:
            ldata = _decode_image_b64(ly.data_b64)
        except ValueError:
            warnings.append("Un calque a une source illisible (ignoré).")
            continue
        pl = ly.placement
        if ly.engrave_mode == LayerEngraveMode.trace:
            # Tracé au trait : le laser SUIT les traits du dessin (vecteur exact
            # pour SVG/DXF, contours de la silhouette pour une image) au lieu de
            # balayer toute la surface. Bien plus rapide et net pour du dessin au trait.
            try:
                polys = sources.layer_contours(
                    ldata,
                    ly.kind,
                    cut_shape=LayerCutShape.silhouette,
                    x_mm=pl.x_mm,
                    y_mm=pl.y_mm,
                    width_mm=pl.width_mm,
                    height_mm=pl.height_mm,
                    threshold=spec.cut.threshold,
                    margin_mm=0.0,
                    simplify_mm=min(spec.cut.simplify_mm, 0.1),
                    smoothing=spec.cut.smoothing,
                    pdf_page=ly.pdf_page,
                    rotation_deg=pl.rotation_deg,
                )
            except Exception as exc:  # source illisible : on signale sans planter
                warnings.append(f"Tracé d'un élément impossible : {exc}")
                continue
            trace_ep = EngraveParams(
                power=params.power, speed=params.speed, passes=params.passes, laser_mode=LaserMode.dynamic
            )
            body += vector.cut_paths_gcode(
                _order_cut_paths(_mirror_polys(polys, mirror_axis)), params=trace_ep, s_max=spec.s_max
            )
            continue
        px_w = max(1, round(pl.width_mm / params.line_interval_mm))
        px_h = max(1, round(pl.height_mm / params.line_interval_mm))
        img = sources.rasterize_source(
            ldata, ly.kind, px_w=px_w, px_h=px_h, pdf_page=ly.pdf_page, rotation_deg=pl.rotation_deg
        )
        if mirror_axis is not None:
            img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            pl = pl.model_copy(update={"x_mm": mirror_axis - (pl.x_mm + pl.width_mm)})
        if ly.engrave_mode == LayerEngraveMode.normal:
            trame = image_pipeline.to_raster(
                img,
                width_mm=pl.width_mm,
                height_mm=pl.height_mm,
                line_interval_mm=params.line_interval_mm,
                adjust=ly.adjust,
            )
            body += raster.raster_gcode(
                trame,
                origin_x=pl.x_mm,
                origin_y=pl.y_mm,
                line_interval_mm=params.line_interval_mm,
                params=params,
                s_max=spec.s_max,
                bed_mm=BED_SIZE_MM,
            )
        else:
            # Relief multi-couches : carte de profondeur (niveaux de gris non tramés).
            # relief -> sombre creusé ; lithophane -> clair creusé ; invert bascule.
            gray = image_pipeline.to_gray(
                img,
                width_mm=pl.width_mm,
                height_mm=pl.height_mm,
                line_interval_mm=params.line_interval_mm,
                adjust=ly.adjust,
            )
            deep_is_dark = (ly.engrave_mode == LayerEngraveMode.relief) != ly.relief_invert
            body += relief.relief_gcode(
                gray,
                origin_x=pl.x_mm,
                origin_y=pl.y_mm,
                line_interval_mm=params.line_interval_mm,
                params=params,
                s_max=spec.s_max,
                levels=ly.relief_levels,
                deep_is_dark=deep_is_dark,
                bed_mm=BED_SIZE_MM,
            )

    # NB : le TEXTE gravé global n'est PAS émis ici : il appartient à la branche
    # gravure principale de build_job (émise dès que op inclut la gravure), sinon
    # il sortirait en double quand calques et image principale coexistent.

    # Le trou d'accroche GLOBAL est géré par build_job (une seule fois, et
    # seulement si le job contient une découpe).
    hole_polys: list[list[tuple[float, float]]] = []

    # 2) Découpe de chaque calque (contours), partageant spec.cut.
    cut = spec.cut
    cut_polys: list[list[tuple[float, float]]] = []
    for ly in cut_layers:
        try:
            ldata = _decode_image_b64(ly.data_b64)
        except ValueError:
            warnings.append("Un calque a une source illisible (ignoré).")
            continue
        pl = ly.placement
        try:
            polys = sources.layer_contours(
                ldata,
                ly.kind,
                cut_shape=ly.cut_shape,
                x_mm=pl.x_mm,
                y_mm=pl.y_mm,
                width_mm=pl.width_mm,
                height_mm=pl.height_mm,
                threshold=cut.threshold,
                margin_mm=cut.margin_mm,
                simplify_mm=cut.simplify_mm,
                smoothing=cut.smoothing,
                pdf_page=ly.pdf_page,
                rotation_deg=pl.rotation_deg,
                stencil_bridges=cut.tabs if cut.tabs_target == "islands" else 0,
                bridge_mm=cut.tab_width_mm,
            )
        except Exception as exc:  # source vecto/PDF illisible : on signale sans planter
            warnings.append(f"Découpe d'un calque impossible : {exc}")
            continue
        cut_polys += polys

        # Œillets AUTO PROPRES au calque : 1 trou d'accroche par objet séparé.
        if ly.auto_eyelet:
            try:
                hole_polys += sources.source_eyelets(
                    ldata,
                    ly.kind,
                    x_mm=pl.x_mm,
                    y_mm=pl.y_mm,
                    width_mm=pl.width_mm,
                    height_mm=pl.height_mm,
                    diameter_mm=ly.auto_eyelet_diameter_mm,
                    ring_mm=ly.auto_eyelet_ring_mm,
                    threshold=cut.threshold,
                    pdf_page=ly.pdf_page,
                    rotation_deg=pl.rotation_deg,
                )
            except Exception:  # œillets auto non bloquants
                pass

    return (
        body,
        _mirror_polys(hole_polys, mirror_axis),
        _mirror_polys(cut_polys, mirror_axis),
        warnings,
    )


def _global_hole_polys(hole: HoleSpec) -> list[list[tuple[float, float]]]:
    """Chemin du trou d'accroche global (rond ou fente), vide si aucun."""
    if hole.kind == HoleKind.round:
        return [vector.circle_path(hole.x_mm, hole.y_mm, max(0.2, hole.diameter_mm) / 2.0)]
    if hole.kind == HoleKind.slot:
        return [
            vector.slot_path(
                hole.x_mm, hole.y_mm, hole.slot_length_mm, hole.slot_width_mm, hole.angle_deg
            )
        ]
    return []


# --------------------------------------------------------------------------- #
# Construction du job                                                          #
# --------------------------------------------------------------------------- #
def build_job(spec: JobSpec) -> tuple[list[str], PreparedJob]:
    """Construit le programme G-code complet et ses métadonnées à partir du spec.

    - **Gravure** (``op == engrave``) : décode l'image, exécute le pipeline
      image -> trame (``image_pipeline.to_raster``), puis ``raster.raster_gcode``.
      L'image est obligatoire ; son absence lève ``ValueError``.
    - **Découpe** (``op == cut``) : extrait le CONTOUR de la silhouette du dessin
      (``contour.image_to_contours``) et le découpe en multi-passes
      (``vector.cut_paths_gcode``). Une image est obligatoire.
    - **Gravure + découpe** (``op == engrave_cut``) : grave l'image puis découpe
      son contour dans la foulée.

    Le programme est encadré par ``gcode_builder.header`` / ``footer``.

    :return: ``(gcode_lines, PreparedJob)``.
    :raises ValueError: image manquante en gravure, ou base64 illisible.
    """
    placement = spec.placement
    params = spec.params

    origin_x = placement.x_mm
    origin_y = placement.y_mm
    width_mm = placement.width_mm
    height_mm = placement.height_mm

    # En-tête commun (G21/G90/G94 + laser éteint).
    body: list[str] = []
    warnings_extra: list[str] = []  # avertissements métier (œillet, contenu vide…)

    # Image décodée si fournie. Elle est REQUISE pour la gravure et pour la
    # découpe en mode silhouette ; une forme paramétrique (étiquette) se découpe
    # sans image.
    data = _decode_image_b64(spec.image_b64) if spec.image_b64 else None

    # Calques supplémentaires : ADDITIFS à l'image principale (gravés/découpés
    # en plus). Émis d'abord ; l'image principale + texte/œillet suivent.
    # Découpes de TOUT le job, émises en une fois après toute la gravure.
    all_holes: list[list[tuple[float, float]]] = []
    all_outlines: list[list[tuple[float, float]]] = []
    if spec.layers:
        layers_body, layer_holes, layer_cuts, layers_warn = _build_layers_body(spec)
        body += layers_body
        all_holes += layer_holes
        all_outlines += layer_cuts
        warnings_extra += layers_warn
    elif spec.mirror:
        warnings_extra.append("Miroir ignoré : il ne s'applique qu'aux éléments de la plaque.")
    if spec.mirror and spec.layers and data is not None:
        warnings_extra.append(
            "Miroir : l'image principale (ancien format de projet) n'est PAS retournée ; "
            "transforme-la en élément pour la graver en miroir."
        )

    # 1) Gravure (trame raster) pour les modes engrave et engrave_cut.
    if spec.op in (OpKind.engrave, OpKind.engrave_cut):
        # Image gravée (si fournie ; l'image est optionnelle si un texte est gravé).
        if data is not None:
            img = image_pipeline.load_image(data)
            trame = image_pipeline.to_raster(
                img,
                width_mm=width_mm,
                height_mm=height_mm,
                line_interval_mm=params.line_interval_mm,
                adjust=spec.adjust,
            )
            body += raster.raster_gcode(
                trame,
                origin_x=origin_x,
                origin_y=origin_y,
                line_interval_mm=params.line_interval_mm,
                params=params,
                s_max=spec.s_max,
                bed_mm=BED_SIZE_MM,
            )
        # Texte gravé (si non vide) : rendu Pillow -> sa propre trame à sa position.
        if spec.text.text.strip():
            t_arr, _, _ = text_engine.render_text_raster(
                spec.text.text,
                height_mm=spec.text.height_mm,
                line_interval_mm=params.line_interval_mm,
                bold=spec.text.bold,
            )
            text_x = spec.text.x_mm
            axis = _mirror_axis(spec)
            if axis is not None and t_arr.size:
                # Miroir : le texte est retourné autour du MÊME axe que les éléments
                # (la plaque entière est vue de dos).
                t_arr = t_arr[:, ::-1].copy()
                text_x = axis - (spec.text.x_mm + t_arr.shape[1] * params.line_interval_mm)
            if t_arr.size:
                body += raster.raster_gcode(
                    t_arr,
                    origin_x=text_x,
                    origin_y=spec.text.y_mm,
                    line_interval_mm=params.line_interval_mm,
                    params=params,
                    s_max=spec.s_max,
                    bed_mm=BED_SIZE_MM,
                )

    # 2) Découpe pour les modes cut et engrave_cut (après la gravure si combiné).
    if spec.op in (OpKind.cut, OpKind.engrave_cut):
        cut = spec.cut
        hole = spec.hole

        # Œillet RENFORCÉ (intégré) : disque extérieur (anneau) fusionné au contour
        # silhouette. outer_r = rayon du trou + largeur de matière (ring_mm).
        eyelet = None
        if hole.kind != HoleKind.none and hole.integrate:
            if hole.kind == HoleKind.round:
                inner_r = max(0.2, hole.diameter_mm) / 2.0
            else:  # slot
                inner_r = max(hole.slot_length_mm, hole.slot_width_mm) / 2.0
            eyelet = (hole.x_mm, hole.y_mm, inner_r + max(0.0, hole.ring_mm))

        if cut.shape == CutShape.silhouette:
            # Contour suivant la silhouette du dessin (nécessite l'image).
            if data is None:
                raise ValueError(
                    "Aucune image fournie : requise pour la découpe du contour (silhouette)."
                )
            polys = contour.image_to_contours(
                data,
                x_mm=origin_x,
                y_mm=origin_y,
                width_mm=width_mm,
                height_mm=height_mm,
                threshold=cut.threshold,
                margin_mm=cut.margin_mm,
                simplify_mm=cut.simplify_mm,
                smoothing=cut.smoothing,
                eyelet=eyelet,
            )
        else:
            # Forme paramétrique (étiquette) autour de l'emprise du dessin + marge.
            m = max(0.0, cut.margin_mm)
            sx, sy = origin_x - m, origin_y - m
            sw, sh = width_mm + 2 * m, height_mm + 2 * m
            if cut.shape == CutShape.rounded_rect:
                polys = [vector.rounded_rect_path(sx, sy, sw, sh, cut.corner_radius_mm)]
            elif cut.shape == CutShape.pill:
                polys = [vector.rounded_rect_path(sx, sy, sw, sh, min(sw, sh) / 2.0)]
            else:  # circle : cercle CIRCONSCRIT (diamètre = diagonale de l'emprise)
                diameter = math.hypot(sw, sh)
                cx = origin_x + width_mm / 2.0
                cy = origin_y + height_mm / 2.0
                polys = [
                    vector.rounded_rect_path(
                        cx - diameter / 2.0, cy - diameter / 2.0, diameter, diameter, diameter / 2.0
                    )
                ]

        outline_polys = polys  # contour(s) externe(s) : silhouette ou forme paramétrique

        # Trous propres à l'image principale (le trou GLOBAL est ajouté plus bas,
        # une seule fois pour tout le job).
        hole_polys: list[list[tuple[float, float]]] = []
        global_hole = _global_hole_polys(hole)

        # Œillets AUTO : 1 trou d'accroche par objet séparé (silhouette uniquement).
        if cut.auto_eyelet and cut.shape == CutShape.silhouette and data is not None:
            hole_polys += sources.source_eyelets(
                data,
                LayerKind.raster,
                x_mm=origin_x,
                y_mm=origin_y,
                width_mm=width_mm,
                height_mm=height_mm,
                diameter_mm=cut.auto_eyelet_diameter_mm,
                ring_mm=cut.auto_eyelet_ring_mm,
                threshold=cut.threshold,
            )

        all_holes += hole_polys
        all_outlines += outline_polys

        # Garde-fou : signaler un œillet qui déborde de la pièce / trop près du bord.
        hbox = _paths_bbox(hole_polys + global_hole)
        pbox = _paths_bbox(outline_polys)
        if hbox is not None and pbox is not None and not _bbox_inside(hbox, pbox, guard=2.0):
            warnings_extra.append(
                "Le trou d'accroche déborde de la pièce ou est à moins de 2 mm du bord."
            )

    # 3) Trou d'accroche GLOBAL : seulement s'il y a réellement une découpe.
    has_cut = spec.op in (OpKind.cut, OpKind.engrave_cut) or any(
        ly.op in (LayerOp.cut, LayerOp.engrave_cut) for ly in spec.layers
    )
    if has_cut:
        all_holes = _mirror_polys(_global_hole_polys(spec.hole), _mirror_axis(spec)) + all_holes
    elif spec.hole.kind != HoleKind.none:
        warnings_extra.append("Trou d'accroche ignoré : le job ne contient aucune découpe.")

    # 4) TOUTES les découpes, après TOUTE la gravure. Sécurité pièce : trous
    # internes AVANT contours externes (tri par aire dans chaque groupe), sinon
    # la pièce se détache avant d'être percée.
    if all_holes or all_outlines:
        cut = spec.cut
        cut_ep = EngraveParams(
            power=cut.power,
            speed=cut.speed,
            passes=cut.passes,
            laser_mode=cut.laser_mode,
        )
        ordered = _order_cut_paths(all_holes) + _order_cut_paths(all_outlines)
        if cut.tabs > 0 and cut.tabs_target == "pieces":
            # (Mode pochoir : les ponts sont déjà dans la géométrie des contours.)
            closed_before = sum(1 for p in ordered if len(p) >= 4 and math.dist(p[0], p[-1]) < 1e-6)
            ordered = vector.add_tabs(
                ordered,
                tabs=cut.tabs,
                tab_width_mm=cut.tab_width_mm,
                holes=len(all_holes),
            )
            closed_after = sum(1 for p in ordered if len(p) >= 4 and math.dist(p[0], p[-1]) < 1e-6)
            if closed_after == closed_before:
                warnings_extra.append(
                    f"Aucun pont de maintien n'a pu être placé ({cut.tabs} × {cut.tab_width_mm:g} mm) : "
                    "pièces trop petites ou contours ouverts. Réduis le nombre ou la largeur des ponts."
                )
        body += vector.cut_paths_gcode(ordered, params=cut_ep, s_max=spec.s_max)

    # Assemblage header + corps + footer.
    gcode: list[str] = []
    gcode.extend(gcode_builder.header(laser_mode=params.laser_mode))
    gcode.extend(body)
    gcode.extend(gcode_builder.footer(return_home=spec.return_home))

    # Métadonnées.
    line_count = len(gcode)
    est_time_s = estimate_time(gcode, rapid_mm_min=6000, accel_mm_s2=params.accel_mm_s2)

    # bbox d'après le CORPS uniquement (hors footer : le retour origine G0 X0 Y0
    # ne doit PAS étirer l'emprise jusqu'à (0,0)). Repli sur l'emprise théorique
    # du placement si le corps est vide.
    bbox = _gcode_bbox(body)
    if bbox is None:
        if spec.layers:
            xs0 = [ly.placement.x_mm for ly in spec.layers]
            ys0 = [ly.placement.y_mm for ly in spec.layers]
            xs1 = [ly.placement.x_mm + ly.placement.width_mm for ly in spec.layers]
            ys1 = [ly.placement.y_mm + ly.placement.height_mm for ly in spec.layers]
            bbox = (min(xs0), min(ys0), max(xs1), max(ys1)) if xs0 else (0.0, 0.0, 0.0, 0.0)
        else:
            bbox = (origin_x, origin_y, origin_x + width_mm, origin_y + height_mm)

    # Un tracé hors du plateau ferait buter la machine (ou déclencher une alarme
    # en plein job, après avoir déjà brûlé une partie) : refus net et explicite.
    if body:
        x0, y0, x1, y1 = bbox
        tol = 0.05
        if x0 < -tol or y0 < -tol or x1 > BED_SIZE_MM + tol or y1 > BED_SIZE_MM + tol:
            raise ValueError(
                f"Le tracé sort du plateau {BED_SIZE_MM:.0f} × {BED_SIZE_MM:.0f} mm "
                f"(de X{x0:.1f} Y{y0:.1f} à X{x1:.1f} Y{y1:.1f}). "
                "Déplace ou réduis l'élément concerné (marge de découpe et œillets compris)."
            )
    warnings = _zone_warnings(bbox) + warnings_extra
    # Avertissement spécifique : corps vide (rien à graver/découper).
    if not body:
        if spec.layers:
            warnings.append("Aucun calque à graver/découper (sources vides ?).")
        elif spec.op == OpKind.cut:
            warnings.append(
                "Aucun contour détecté : vérifier le seuil de silhouette ou l'image."
            )
        elif data is None and not spec.text.text.strip():
            warnings.append("Rien à graver : ajoutez une image ou un texte.")
        else:
            warnings.append(
                "L'image traitée ne contient aucun pixel à graver : programme vide."
            )

    prepared = PreparedJob(
        gcode_id=uuid.uuid4().hex,
        line_count=line_count,
        est_time_s=est_time_s,
        bbox_mm=bbox,
        warnings=warnings,
    )
    return gcode, prepared
