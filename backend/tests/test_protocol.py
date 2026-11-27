"""Tests du parsing protocole GRBL/grblHAL (§4).

Inclut le FORMAT REEL capture sur l'AlgoLaser Pixi (firmware grblHAL, ESP32-S3) :
status report a 4 axes (X,Y,Z,A) et champs supplementaires (Bf, Pn, CL, PS).
Ces tests verrouillent la compatibilite avec le vrai materiel.
"""

from __future__ import annotations

from app.grbl.protocol import parse_message, parse_status

# Status report exact capture sur un AlgoLaser Pixi en etat repos.
REAL_PIXI_STATUS = "<Idle|MPos:0.000,0.000,0.000,0.000|Bf:63,65535|FS:0,0|Pn:A|CL:0,0|PS:0,0>"


def test_parse_status_pixi_grblhal_reel() -> None:
    """Le status report reel du Pixi (4 axes + champs grblHAL) est parse sans erreur."""
    r = parse_status(REAL_PIXI_STATUS)
    assert r is not None
    assert r["state"] == "Idle"
    # MPos a 4 axes (X,Y,Z,A) sur le Pixi : on tronque a X,Y,Z sans planter.
    assert r["mpos"] == (0.0, 0.0, 0.0)
    assert r["feed"] == 0.0
    assert r["spindle"] == 0.0
    assert r["buffer"] == [63, 65535]
    assert r["pins"] == "A"


def test_parse_status_4_axes_valeurs() -> None:
    """Le 4e axe (A) est ignore, X/Y/Z conserves, FS lu correctement."""
    r = parse_status("<Run|MPos:1.500,2.500,0.000,10.000|FS:1000,500>")
    assert r is not None
    assert r["state"] == "Run"
    assert r["mpos"] == (1.5, 2.5, 0.0)
    assert r["feed"] == 1000.0
    assert r["spindle"] == 500.0


def test_welcome_grblhal() -> None:
    """La banniere grblHAL du Pixi est reconnue comme un welcome."""
    m = parse_message("GrblHAL 1.1f ['$' or '$HELP' for help]")
    assert m == {"type": "welcome", "version": "1.1f"}


def test_welcome_vanilla() -> None:
    """La banniere GRBL vanilla reste reconnue (retro-compat)."""
    m = parse_message("Grbl 1.1f ['$' for help]")
    assert m is not None
    assert m["type"] == "welcome"
    assert m["version"] == "1.1f"


def test_parse_status_rejette_non_report() -> None:
    """Une ligne qui n'est pas un status report renvoie None."""
    assert parse_status("ok") is None
    assert parse_status("[MSG:Caution: Unlocked]") is None
