"""Helpers de construction de G-code : header/footer + formatage des mouvements.

Source de vérité : §6.4 du contrat ARCHITECTURE.md.

Conventions matérielles (Pixi 10W, GRBL 1.1) :
  - Unités en mm (G21), positionnement absolu (G90), avance en mm/min (G94).
  - Laser éteint en début/fin de programme (M5 + S0) pour la sécurité.
  - Coordonnées formatées sur 3 décimales (résolution suffisante, sortie déterministe).
"""

from __future__ import annotations

from app.models import LaserMode


def header(*, laser_mode: LaserMode) -> list[str]:
    """Lignes d'en-tête d'un programme G-code.

    Établit les modes G21 (mm) / G90 (absolu) / G94 (avance en mm/min), coupe le
    laser (M5) et remet la puissance à zéro (S0). Le ``laser_mode`` (M3/M4) n'est
    pas activé ici : il est émis par les générateurs de mouvement (raster/vector)
    au moment où la brûlure commence, afin de ne pas allumer le laser au repos.

    Le paramètre ``laser_mode`` est conservé dans la signature pour respecter le
    contrat ; il sert aux générateurs en aval, le header restant laser éteint.
    """
    # ``laser_mode`` documenté par le contrat ; non utilisé directement dans le
    # header car la mise sous tension du laser revient aux générateurs de
    # mouvement (raster/vector). Référence explicite pour éviter tout avertissement.
    _ = laser_mode
    return [
        "G21 G90 G94",  # mm, absolu, avance mm/min
        "M5",  # laser éteint
        "S0",  # puissance nulle
    ]


def footer(*, return_home: bool) -> list[str]:
    """Lignes de fin de programme.

    Coupe le laser (M5) et, si ``return_home`` est vrai, ramène la tête à
    l'origine (G0 X0 Y0) en déplacement rapide.
    """
    lines = ["M5"]  # laser éteint
    if return_home:
        lines.append("G0 X0.000 Y0.000")  # retour à l'origine
    return lines


def fmt_move(
    g: int | str,
    x: float | None = None,
    y: float | None = None,
    f: float | None = None,
    s: float | None = None,
) -> str:
    """Formate une commande de mouvement G-code.

    Exemple : ``fmt_move(1, x=10, y=5, f=3000, s=1000)`` -> ``"G1 X10.000 Y5.000 F3000 S1000"``.

    - Les coordonnées X/Y sont formatées sur 3 décimales.
    - F (avance) et S (puissance) sont des entiers (pas de décimales superflues).
    - Seuls les paramètres fournis (non ``None``) apparaissent dans la ligne.
    """
    parts = [f"G{g}"]
    if x is not None:
        parts.append(f"X{x:.3f}")
    if y is not None:
        parts.append(f"Y{y:.3f}")
    if f is not None:
        parts.append(f"F{int(round(f))}")
    if s is not None:
        parts.append(f"S{int(round(s))}")
    return " ".join(parts)
