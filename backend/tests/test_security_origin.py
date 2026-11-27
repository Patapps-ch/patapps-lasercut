"""Contrôle d'origine du WebSocket et du CORS (anti pilotage par un site tiers)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import app
from app.security import origin_allowed


@pytest.mark.parametrize(
    ("origin", "host", "ok"),
    [
        (None, "192.168.0.10:8200", True),  # client non-navigateur
        ("http://192.168.0.10:8200", "192.168.0.10:8200", True),  # page servie par PixiForge
        ("http://localhost:5173", "127.0.0.1:8200", True),  # front Vite de dev
        ("http://evil.example", "192.168.0.10:8200", False),
        ("http://192.168.0.10:9999", "192.168.0.10:8200", False),  # autre port = autre site
        ("null", "192.168.0.10:8200", False),
    ],
)
def test_origin_allowed(origin: str | None, host: str, ok: bool) -> None:
    assert origin_allowed(origin, host) is ok


def test_ws_refuse_un_site_tiers() -> None:
    with TestClient(app) as c:
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws", headers={"origin": "http://evil.example"}) as ws:
                ws.receive_json()


def test_ws_accepte_la_page_elle_meme() -> None:
    with TestClient(app) as c:
        with c.websocket_connect("/ws", headers={"origin": "http://testserver"}) as ws:
            assert isinstance(ws.receive_json(), dict)


def test_cors_ferme_aux_sites_tiers() -> None:
    with TestClient(app) as c:
        r = c.options(
            "/api/health",
            headers={"origin": "http://evil.example", "access-control-request-method": "POST"},
        )
        assert r.headers.get("access-control-allow-origin") is None
        r = c.options(
            "/api/health",
            headers={"origin": "http://localhost:5173", "access-control-request-method": "POST"},
        )
        assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_ws_refuse_jog_et_commande_pendant_un_job(monkeypatch: pytest.MonkeyPatch) -> None:
    with TestClient(app) as c:
        monkeypatch.setattr(app.state.controller, "busy", lambda: True)
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()  # état initial
            for msg in ({"type": "jog", "dx": 1, "dy": 0, "feed": 1000},
                        {"type": "command", "line": "M3 S1000"},
                        {"type": "set_origin"},
                        {"type": "realtime", "cmd": "unlock"}):
                ws.send_json(msg)
                for _ in range(10):
                    evt = ws.receive_json()
                    if evt.get("type") == "error":
                        break
                assert "Action refusée" in evt["message"], msg


def test_ws_refuse_jog_non_fini() -> None:
    with TestClient(app) as c:
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "jog", "dx": "nan", "dy": 0, "feed": 1000})
            for _ in range(10):
                evt = ws.receive_json()
                if evt.get("type") == "error":
                    break
            assert evt["type"] == "error"


def test_ws_annonce_la_liaison_a_l_ouverture() -> None:
    # Une page rechargée doit savoir tout de suite si la machine est connectée.
    with TestClient(app) as c:
        with c.websocket_connect("/ws") as ws:
            first = ws.receive_json()
            assert first["type"] == "connection"
            assert first["connected"] is False
