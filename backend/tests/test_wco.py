"""Le WCO est mémorisé pour toujours reconstituer WPos (repère du gcode)."""

from __future__ import annotations

from app.grbl.controller import GrblController


def test_wco_cached_and_wpos_computed() -> None:
    c = GrblController()
    # Report avec MPos + WCO : WPos = MPos - WCO.
    c._apply_status({"state": "Idle", "mpos": (50.0, 30.0, 0.0), "wco": (10.0, 5.0, 0.0)})
    assert c.status.wpos[0] == 40.0
    assert c.status.wpos[1] == 25.0

    # Report SUIVANT sans WCO : le WCO caché reste appliqué.
    c._apply_status({"state": "Run", "mpos": (60.0, 35.0, 0.0)})
    assert c.status.wpos[0] == 50.0
    assert c.status.wpos[1] == 30.0

    # Report ne fournissant que WPos + WCO : MPos reconstitué.
    c._apply_status({"state": "Idle", "wpos": (0.0, 0.0, 0.0), "wco": (3.0, 4.0, 0.0)})
    assert c.status.mpos[0] == 3.0
    assert c.status.mpos[1] == 4.0
