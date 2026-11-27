"""Génération de G-code vectoriel : cadrage (framing) et chemins de découpe.

Source de vérité : §6.3 du contrat ARCHITECTURE.md.

Conventions :
  - Puissance S scalée sur ``s_max`` (= valeur de $30) : S = power% * s_max / 100.
  - Déplacements rapides laser éteint = G0 ; tracés de brûlure = G1 F<feed> S<...>.
  - Le mode laser (M4 dynamique / M3 constant) est activé avant la brûlure et
    coupé (M5) après, pour ne jamais laisser le laser allumé au repos.
  - Sortie déterministe (mêmes entrées -> mêmes lignes) pour des tests fiables.
"""

from __future__ import annotations

import math

from app.engine.gcode_builder import fmt_move
from app.models import EngraveParams, LaserMode


def circle_path(cx: float, cy: float, r: float, segments: int = 64) -> list[tuple[float, float]]:
    """Polyligne fermée approchant un cercle (centre cx,cy, rayon r) en mm.

    À Ø ≤ 8 mm, 64 segments rendent les facettes invisibles ; pas besoin de G2/G3.
    """
    r = max(0.05, r)
    n = max(12, int(segments))
    pts = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
    pts.append(pts[0])  # ferme
    return [(round(x, 3), round(y, 3)) for x, y in pts]


def ellipse_path(
    cx: float, cy: float, rx: float, ry: float, segments: int = 72
) -> list[tuple[float, float]]:
    """Polyligne fermée d'une ellipse (centre cx,cy, demi-axes rx, ry) en mm.

    rx == ry -> cercle parfait. Sert à la découpe « ronde » inscrite dans
    l'emprise d'un calque (rx = largeur/2, ry = hauteur/2).
    """
    rx = max(0.05, rx)
    ry = max(0.05, ry)
    n = max(16, int(segments))
    pts = [
        (cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n))
        for i in range(n)
    ]
    pts.append(pts[0])  # ferme
    return [(round(x, 3), round(y, 3)) for x, y in pts]


def rounded_rect_path(
    x0: float, y0: float, w: float, h: float, r: float, segments: int = 16
) -> list[tuple[float, float]]:
    """Polyligne fermée d'un rectangle à coins arrondis (coin bas-gauche x0,y0).

    ``r`` est borné à [0, min(w,h)/2]. Cas limites : r=0 -> rectangle vif ;
    r=min(w,h)/2 avec w=h -> cercle ; r=min(w,h)/2 avec w≠h -> pilule (capsule).
    ``segments`` = points par arc de 90°.
    """
    r = max(0.0, min(r, min(w, h) / 2.0))
    n = max(2, int(segments))
    pts: list[tuple[float, float]] = []

    def arc(cx: float, cy: float, a0: float, a1: float) -> None:
        for i in range(n + 1):
            a = a0 + (a1 - a0) * i / n
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))

    # Sens antihoraire : coin bas-droit -> haut-droit -> haut-gauche -> bas-gauche.
    arc(x0 + w - r, y0 + r, -math.pi / 2, 0.0)
    arc(x0 + w - r, y0 + h - r, 0.0, math.pi / 2)
    arc(x0 + r, y0 + h - r, math.pi / 2, math.pi)
    arc(x0 + r, y0 + r, math.pi, 3 * math.pi / 2)
    pts.append(pts[0])  # ferme
    return [(round(x, 3), round(y, 3)) for x, y in pts]


def slot_path(
    cx: float, cy: float, length: float, width: float, angle_deg: float = 0.0, segments: int = 24
) -> list[tuple[float, float]]:
    """Polyligne fermée d'une fente/capsule (longueur totale × largeur), tournée.

    ``length`` = longueur TOTALE (extrémités arrondies comprises), ``width`` =
    largeur (= diamètre des extrémités). Centre (cx, cy), axe tourné de ``angle_deg``.
    """
    width = max(0.05, width)
    r = width / 2.0
    half = max(0.0, (length - width) / 2.0)  # distance centre→centre des arcs
    n = max(6, int(segments))

    local: list[tuple[float, float]] = []
    # Arc de droite : de -90° à +90° autour de (+half, 0).
    for i in range(n + 1):
        a = -math.pi / 2 + math.pi * i / n
        local.append((half + r * math.cos(a), r * math.sin(a)))
    # Arc de gauche : de +90° à +270° autour de (-half, 0).
    for i in range(n + 1):
        a = math.pi / 2 + math.pi * i / n
        local.append((-half + r * math.cos(a), r * math.sin(a)))
    local.append(local[0])  # ferme

    ca, sa = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    return [
        (round(cx + lx * ca - ly * sa, 3), round(cy + lx * sa + ly * ca, 3))
        for lx, ly in local
    ]


def _scale_power(power_pct: float, s_max: int) -> int:
    """Convertit une puissance en % en valeur S GRBL, bornée à [0, s_max]."""
    s = round(power_pct * s_max / 100.0)
    return max(0, min(int(s), int(s_max)))


def frame_gcode(
    bbox: tuple[float, float, float, float],
    *,
    power_pct: float,
    feed: float,
    s_max: int,
    laser_mode: LaserMode,
) -> list[str]:
    """Trace le rectangle de cadrage de ``bbox`` à basse puissance.

    Parcours : (x0,y0) -> (x1,y0) -> (x1,y1) -> (x0,y1) -> (x0,y0).
    Sert à vérifier l'alignement de la pièce avant la gravure/découpe.

    ``bbox`` = (x0, y0, x1, y1) en mm. ``power_pct`` est typiquement faible
    (quelques %). Renvoie un programme complet (mode laser activé puis coupé).
    """
    x0, y0, x1, y1 = bbox
    s = _scale_power(power_pct, s_max)

    lines: list[str] = []
    # Déplacement rapide au premier coin, laser éteint.
    lines.append(fmt_move("0", x=x0, y=y0))
    # Active le mode laser choisi (M4 dynamique / M3 constant).
    lines.append("M4" if laser_mode.value == "auto" else laser_mode.value)
    # Tracé du rectangle à puissance de cadrage.
    lines.append(fmt_move("1", x=x1, y=y0, f=feed, s=s))
    lines.append(fmt_move("1", x=x1, y=y1, s=s))
    lines.append(fmt_move("1", x=x0, y=y1, s=s))
    lines.append(fmt_move("1", x=x0, y=y0, s=s))
    # Laser éteint en fin de cadrage.
    lines.append("M5")
    lines.append("S0")
    return lines


def cut_paths_gcode(
    paths: list[list[tuple[float, float]]],
    *,
    params: EngraveParams,
    s_max: int,
) -> list[str]:
    """Génère le G-code de découpe pour des polylignes multi-passes.

    ``paths`` = liste de polylignes, chaque polyligne étant une liste de points
    ``(x, y)`` en mm. Chaque polyligne est tracée à ``params.power`` /
    ``params.speed`` et répétée ``params.passes`` fois (multi-passes pour la
    découpe, le Pixi n'ayant pas d'axe Z).

    Pour chaque polyligne :
      - déplacement rapide (G0) jusqu'au premier point, laser éteint ;
      - activation du mode laser, puis tracé G1 des segments suivants ;
      - laser coupé (M5) à la fin de la polyligne avant le déplacement suivant.

    Les polylignes vides ou réduites à un seul point sont ignorées.
    Sortie déterministe.
    """
    s = _scale_power(params.power, s_max)
    feed = params.speed
    passes = max(1, int(params.passes))
    # « auto » n'est pas une commande GRBL : en découpe (tracé vectoriel) -> M4.
    mode = "M4" if params.laser_mode.value == "auto" else params.laser_mode.value

    lines: list[str] = []
    for path in paths:
        # Une polyligne doit comporter au moins deux points pour tracer un segment.
        if len(path) < 2:
            continue

        for _ in range(passes):
            start_x, start_y = path[0]
            # Déplacement rapide au point de départ, laser éteint.
            lines.append(fmt_move("0", x=start_x, y=start_y))
            # Active le mode laser pour la passe de découpe.
            lines.append(mode)
            # Trace chaque segment suivant à puissance/vitesse de découpe.
            for px, py in path[1:]:
                lines.append(fmt_move("1", x=px, y=py, f=feed, s=s))
            # Laser éteint en fin de polyligne.
            lines.append("M5")
            lines.append("S0")

    return lines


# --------------------------------------------------------------------------- #
# Ponts de maintien                                                            #
# --------------------------------------------------------------------------- #
def _point_in_polygon(pt: tuple[float, float], poly: list[tuple[float, float]]) -> bool:
    """Test pair-impair (lancer de rayon) : True si ``pt`` est dans ``poly``."""
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xi > x:
                inside = not inside
    return inside


def _split_with_gaps(
    poly: list[tuple[float, float]], tabs: int, gap: float
) -> list[list[tuple[float, float]]]:
    """Découpe un contour FERMÉ en ``tabs`` tronçons séparés de ponts de largeur ``gap``."""
    seg = [math.dist(poly[i], poly[i + 1]) for i in range(len(poly) - 1)]
    perim = sum(seg)
    if perim <= 0 or perim < tabs * gap * 4:  # pièce trop petite : pas de pont
        return [poly]
    cum = [0.0]
    for d in seg:
        cum.append(cum[-1] + d)

    def at(s: float) -> tuple[float, float]:
        for i, d in enumerate(seg):
            if s <= cum[i + 1] or i == len(seg) - 1:
                t = 0.0 if d == 0 else (s - cum[i]) / d
                t = min(1.0, max(0.0, t))
                (ax, ay), (bx, by) = poly[i], poly[i + 1]
                return (round(ax + (bx - ax) * t, 3), round(ay + (by - ay) * t, 3))
        return poly[-1]

    def piece(a: float, b: float) -> list[tuple[float, float]]:
        pts = [at(a)]
        pts += [poly[i] for i in range(1, len(poly) - 1) if a < cum[i] < b]
        pts.append(at(b))
        return pts

    step = perim / tabs
    out: list[list[tuple[float, float]]] = []
    for k in range(tabs):
        # Tronçon découpé entre la fin du pont k et le début du pont k+1.
        a = k * step + gap / 2.0
        b = (k + 1) * step - gap / 2.0
        if b <= perim:
            out.append(piece(a, b))
        else:  # le dernier tronçon repasse par le point de départ
            out.append(piece(a, perim) + piece(0.0, b - perim)[1:])
    return [p for p in out if len(p) >= 2]


def add_tabs(
    paths: list[list[tuple[float, float]]],
    *,
    tabs: int,
    tab_width_mm: float,
    holes: int = 0,
) -> list[list[tuple[float, float]]]:
    """Ajoute des ponts de maintien aux contours EXTÉRIEURS.

    Les ``holes`` premiers chemins (trous percés avant) et tout contour CONTENU
    dans un autre (intérieur d'une lettre, anneau) restent découpés entièrement :
    ils doivent tomber. Les tracés ouverts sont laissés tels quels.
    """
    if tabs <= 0:
        return paths
    head, outlines = paths[:holes], paths[holes:]
    closed = [len(p) >= 4 and math.dist(p[0], p[-1]) < 1e-6 for p in outlines]
    out = list(head)
    for i, p in enumerate(outlines):
        # Profondeur d'imbrication : 0 = pièce, 1 = trou (intérieur d'une lettre),
        # 2 = îlot dans ce trou (le point du « ® ») = de nouveau une pièce, etc.
        # Point testé : milieu du premier segment (évite un sommet posé sur un bord).
        probe = ((p[0][0] + p[1][0]) / 2.0, (p[0][1] + p[1][1]) / 2.0) if len(p) > 1 else p[0]
        depth = sum(
            1 for j in range(len(outlines)) if j != i and closed[j] and _point_in_polygon(probe, outlines[j])
        )
        # Pièces = profondeur paire (le pochoir est géré dans contour.py).
        if closed[i] and depth % 2 == 0:
            out += _split_with_gaps(p, tabs, tab_width_mm)
        else:
            out.append(p)
    return out
