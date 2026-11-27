"""Protocole GRBL 1.1 : parsing des status reports, messages, codes alarm/error.

Source de vérité : §4 du contrat ARCHITECTURE.md.
"""

from __future__ import annotations

import re

# --------------------------------------------------------------------------- #
# Constantes protocole                                                         #
# --------------------------------------------------------------------------- #

# Taille du buffer de réception RX de GRBL (character-counting streaming).
RX_BUFFER_SIZE = 128

# Octets de commande temps réel (envoyés bruts, hors file character-counting).
RT_STATUS = b"?"  # demande de status report
RT_RESUME = b"~"  # cycle start / reprise
RT_HOLD = b"!"  # feed hold (pause)
RT_RESET = b"\x18"  # soft-reset (Ctrl-X)
RT_JOG_CANCEL = b"\x85"  # annulation de jog

# Message de bienvenue GRBL / grblHAL :
#   - GRBL vanilla : "Grbl 1.1f ['$' for help]"
#   - grblHAL (Pixi) : "GrblHAL 1.1f ['$' or '$HELP' for help]"
WELCOME_RE = re.compile(r"^Grbl(?:HAL)?\s+(?P<version>\d+\.\d+\w*)\s+\[.*\]", re.IGNORECASE)


# --------------------------------------------------------------------------- #
# Parsing du status report                                                     #
# --------------------------------------------------------------------------- #
# Forme : <Idle|MPos:0.000,0.000,0.000|FS:0,0|WCO:0.000,0.000,0.000>
_STATUS_RE = re.compile(r"^<(?P<body>.*)>$")


def _parse_triple(value: str) -> tuple[float, float, float]:
    """Parse une coordonnée 'x,y,z' (au moins x,y) en triplet float."""
    parts = [float(p) for p in value.split(",")]
    while len(parts) < 3:
        parts.append(0.0)
    return (parts[0], parts[1], parts[2])


def parse_status(line: str) -> dict | None:
    """Parse un status report GRBL.

    Retourne un dict ``{state, mpos:(x,y,z), wpos?, feed, spindle, ...}`` ou
    ``None`` si la ligne n'est pas un status report.

    Gère MPos (position machine) **ou** WPos (position travail) + WCO
    (work coordinate offset). Quand seul WPos est fourni avec WCO, on calcule
    MPos = WPos + WCO ; inversement WPos = MPos - WCO.
    """
    match = _STATUS_RE.match(line.strip())
    if not match:
        return None

    body = match.group("body")
    fields = body.split("|")
    if not fields:
        return None

    result: dict = {"state": fields[0]}
    mpos: tuple[float, float, float] | None = None
    wpos: tuple[float, float, float] | None = None
    wco: tuple[float, float, float] | None = None

    for field in fields[1:]:
        if ":" not in field:
            continue
        key, value = field.split(":", 1)
        if key == "MPos":
            mpos = _parse_triple(value)
        elif key == "WPos":
            wpos = _parse_triple(value)
        elif key == "WCO":
            wco = _parse_triple(value)
            result["wco"] = wco
        elif key == "FS":
            # FS:feed,spindle
            nums = [float(p) for p in value.split(",")]
            result["feed"] = nums[0] if len(nums) > 0 else 0.0
            result["spindle"] = nums[1] if len(nums) > 1 else 0.0
        elif key == "F":
            # Variante feed seul (vitesse uniquement).
            result["feed"] = float(value.split(",")[0])
        elif key == "Bf":
            result["buffer"] = [int(p) for p in value.split(",")]
        elif key == "Ov":
            result["overrides"] = [int(p) for p in value.split(",")]
        elif key == "Pn":
            result["pins"] = value

    # Réconciliation MPos / WPos via WCO.
    if mpos is None and wpos is not None and wco is not None:
        mpos = tuple(w + o for w, o in zip(wpos, wco))  # type: ignore[assignment]
    if wpos is None and mpos is not None and wco is not None:
        wpos = tuple(m - o for m, o in zip(mpos, wco))  # type: ignore[assignment]

    result["mpos"] = mpos if mpos is not None else (0.0, 0.0, 0.0)
    if wpos is not None:
        result["wpos"] = wpos

    result.setdefault("feed", 0.0)
    result.setdefault("spindle", 0.0)
    return result


# --------------------------------------------------------------------------- #
# Parsing des messages                                                         #
# --------------------------------------------------------------------------- #
def parse_message(line: str) -> dict | None:
    """Parse une réponse GRBL non-status.

    Retourne un dict décrivant le type de message, ou ``None`` si non reconnu :
      - ``{"type": "ok"}``
      - ``{"type": "error", "code": N, "message": str}``
      - ``{"type": "alarm", "code": N, "message": str}``
      - ``{"type": "msg", "text": str}``        (``[MSG:...]``)
      - ``{"type": "gcode", "text": str}``       (``[GC:...]``)
      - ``{"type": "feedback", "text": str}``    (autres ``[...]``)
      - ``{"type": "setting", "key": str, "value": str}`` (``$N=valeur``)
      - ``{"type": "welcome", "version": str}``
    """
    text = line.strip()
    if not text:
        return None

    if text == "ok":
        return {"type": "ok"}

    welcome = WELCOME_RE.match(text)
    if welcome:
        return {"type": "welcome", "version": welcome.group("version")}

    if text.startswith("error:"):
        try:
            code = int(text.split(":", 1)[1])
        except ValueError:
            code = -1
        return {"type": "error", "code": code, "message": ERROR_CODES.get(code, "Erreur inconnue")}

    if text.startswith("ALARM:"):
        try:
            code = int(text.split(":", 1)[1])
        except ValueError:
            code = -1
        return {"type": "alarm", "code": code, "message": ALARM_CODES.get(code, "Alarme inconnue")}

    if text.startswith("[MSG:") and text.endswith("]"):
        return {"type": "msg", "text": text[5:-1]}

    if text.startswith("[GC:") and text.endswith("]"):
        return {"type": "gcode", "text": text[4:-1]}

    if text.startswith("[") and text.endswith("]"):
        return {"type": "feedback", "text": text[1:-1]}

    # Réglage : "$30=1000".
    if text.startswith("$") and "=" in text:
        key, value = text[1:].split("=", 1)
        return {"type": "setting", "key": key, "value": value}

    return None


# --------------------------------------------------------------------------- #
# Codes d'alarme (libellés FR courts)                                          #
# --------------------------------------------------------------------------- #
ALARM_CODES: dict[int, str] = {
    1: "Limite matérielle déclenchée : position perdue",
    2: "Cible G-code hors des limites de course",
    3: "Reset en mouvement : position perdue",
    4: "Sonde a échoué : déjà déclenchée au démarrage",
    5: "Sonde a échoué : pas de contact dans la course",
    6: "Homing échoué : reset pendant le cycle",
    7: "Homing échoué : porte de sécurité ouverte",
    8: "Homing échoué : contact non dégagé entre les axes",
    9: "Homing échoué : fin de course non atteint",
    10: "Homing échoué : capteur d'axe auto-déclenché",
}


# --------------------------------------------------------------------------- #
# Codes d'erreur (libellés FR courts)                                          #
# --------------------------------------------------------------------------- #
ERROR_CODES: dict[int, str] = {
    1: "Lettre de commande G-code non reconnue ou manquante",
    2: "Valeur numérique manquante ou format invalide",
    3: "Commande système '$' non reconnue",
    4: "Valeur négative interdite",
    5: "Réglage de homing désactivé",
    6: "Pas de step trop court (valeur minimale)",
    7: "Lecture EEPROM échouée : valeurs par défaut restaurées",
    8: "Commande '$' interdite hors état Idle",
    9: "G-code verrouillé pendant alarme ou jog",
    10: "Soft limits actives mais homing désactivé",
    11: "Ligne dépassant la longueur maximale",
    12: "Réglage de pas trop élevé (max step rate)",
    13: "Porte de sécurité détectée comme ouverte",
    14: "Ligne de build info / startup trop longue",
    15: "Déplacement de jog dépassant la course",
    16: "Commande '$=' mal formée ou incomplète",
    17: "Réglage laser interdit avec valeurs négatives",
    18: "Réglage homing invalide (cycle nul)",
    19: "Commande système hors limites autorisées",
    20: "Commande G-code non supportée ou absente",
    21: "Plusieurs commandes G-code du même groupe modal",
    22: "Mode d'avance non défini ou invalide",
    23: "Valeur d'entier G-code attendue",
    24: "Deux commandes G-code requérant l'axe XYZ en même temps",
    25: "Mot G-code répété dans la ligne",
    26: "Aucun mot d'axe dans une commande qui l'exige",
    27: "Numéro de ligne (N) hors plage valide",
    28: "Valeur P ou L manquante pour la commande",
    29: "Système de coordonnées non supporté",
    30: "G53 utilisable seulement en mode absolu G0/G1",
    31: "Mots d'axe non autorisés dans cette commande",
    32: "G2/G3 sans mot d'axe dans le plan sélectionné",
    33: "Cible de mouvement invalide (calcul d'arc/ligne)",
    34: "Géométrie d'arc invalide (rayon)",
    35: "G2/G3 en mode rayon sans mot d'axe IJK",
    36: "Mots G-code non utilisés / sans effet détectés",
    37: "G43.1 sur un axe autre que l'axe d'outil",
    38: "Numéro d'outil hors de la plage maximale",
}
