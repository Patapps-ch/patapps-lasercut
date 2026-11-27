"""Tests d'API REST via FastAPI TestClient (§8 / §12 du contrat).

Couvre les routes principales sans matériel ni connexion réseau :
  - GET  /api/health         -> {status:"ok", version}
  - GET  /api/presets        -> liste non vide de MaterialPreset
  - POST /api/image/process  -> aperçu PNG + dimensions (PNG généré à la volée)
  - POST /api/job/prepare    -> PreparedJob cohérent (JobSpec minimal)

Le PNG d'entrée est généré en mémoire ; aucune ressource externe.
"""

from __future__ import annotations

import base64
import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app


@pytest.fixture
def client():
    """Client de test FastAPI sur l'application principale.

    Utilise le context manager (`with`) pour DÉCLENCHER le lifespan : sans lui,
    `app.state.presets` / `app.state.gcode_store` ne sont jamais initialisés.
    """
    with TestClient(app) as c:
        yield c


def _png_b64(w: int = 32, h: int = 32) -> str:
    """Génère un petit PNG en niveaux de gris (dégradé) encodé base64."""
    cols = np.linspace(0, 255, w, dtype=np.uint8)
    arr = np.tile(cols, (h, 1))
    img = Image.fromarray(np.stack([arr, arr, arr], axis=-1), mode="RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


# --------------------------------------------------------------------------- #
# /api/health                                                                  #
# --------------------------------------------------------------------------- #
def test_health(client: TestClient) -> None:
    """/api/health renvoie un statut ok et une version."""
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "version" in body and body["version"]


# --------------------------------------------------------------------------- #
# /api/presets                                                                 #
# --------------------------------------------------------------------------- #
def test_presets_non_vide(client: TestClient) -> None:
    """/api/presets renvoie une liste non vide de presets bien formés."""
    resp = client.get("/api/presets")
    assert resp.status_code == 200
    presets = resp.json()
    assert isinstance(presets, list)
    assert len(presets) > 0
    first = presets[0]
    # Champs clés du schéma MaterialPreset.
    for key in ("id", "name", "category", "ops", "builtin"):
        assert key in first
    assert isinstance(first["ops"], list) and len(first["ops"]) >= 1


# --------------------------------------------------------------------------- #
# /api/image/process                                                           #
# --------------------------------------------------------------------------- #
def test_image_process(client: TestClient) -> None:
    """/api/image/process renvoie un aperçu PNG et des dimensions cohérentes."""
    payload = {
        "image_b64": _png_b64(),
        "adjust": {"dither": "floyd_steinberg"},
        "width_mm": 20.0,
        "height_mm": 10.0,
        "line_interval_mm": 0.5,
    }
    resp = client.post("/api/image/process", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert "preview_png_b64" in body and body["preview_png_b64"]
    # 20 / 0.5 = 40 colonnes ; 10 / 0.5 = 20 lignes.
    assert body["px_w"] == 40
    assert body["px_h"] == 20

    # L'aperçu doit être un PNG décodable aux mêmes dimensions.
    raw = base64.b64decode(body["preview_png_b64"])
    preview = Image.open(io.BytesIO(raw))
    assert preview.size == (40, 20)


def test_image_process_data_url(client: TestClient) -> None:
    """Le préfixe data URL est accepté pour image_b64."""
    payload = {
        "image_b64": "data:image/png;base64," + _png_b64(16, 16),
        "adjust": {"dither": "threshold", "threshold": 128},
        "width_mm": 8.0,
        "height_mm": 8.0,
        "line_interval_mm": 0.5,
    }
    resp = client.post("/api/image/process", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["px_w"] == 16
    assert body["px_h"] == 16


# --------------------------------------------------------------------------- #
# /api/job/prepare                                                             #
# --------------------------------------------------------------------------- #
def test_job_prepare_coherent(client: TestClient) -> None:
    """/api/job/prepare renvoie un PreparedJob cohérent depuis un JobSpec minimal."""
    spec = {
        "image_b64": _png_b64(24, 24),
        "adjust": {"dither": "floyd_steinberg"},
        "placement": {"x_mm": 10.0, "y_mm": 10.0, "width_mm": 20.0, "height_mm": 20.0},
        "op": "engrave",
        "params": {"power": 60, "speed": 3000, "passes": 1, "line_interval_mm": 0.2},
        "s_max": 1000,
        "return_home": True,
    }
    resp = client.post("/api/job/prepare", json=spec)
    assert resp.status_code == 200
    job = resp.json()

    # Identifiant non vide et compteur de lignes positif.
    assert job["gcode_id"]
    assert job["line_count"] > 0
    assert job["est_time_s"] >= 0.0

    # bbox cohérente : 4 valeurs (x0,y0,x1,y1) croissantes, dans la zone gravée.
    bbox = job["bbox_mm"]
    assert len(bbox) == 4
    x0, y0, x1, y1 = bbox
    assert x1 >= x0
    assert y1 >= y0
    assert isinstance(job.get("warnings"), list)


def test_job_prepare_debordement_zone(client: TestClient) -> None:
    """Un placement qui déborde la zone 100x100 est REFUSÉ (la machine buterait)."""
    spec = {
        "image_b64": _png_b64(16, 16),
        "adjust": {"dither": "threshold"},
        "placement": {"x_mm": 60.0, "y_mm": 60.0, "width_mm": 80.0, "height_mm": 80.0},
        "op": "engrave",
        "params": {"power": 50, "speed": 3000, "line_interval_mm": 0.5},
        "s_max": 1000,
    }
    resp = client.post("/api/job/prepare", json=spec)
    # Le débordement (placement jusqu'à 140 mm > 100) est refusé avec un message clair.
    assert resp.status_code == 400
    assert "sort du plateau" in resp.json()["detail"]


def test_job_prepare_puis_telechargement_gcode(client: TestClient) -> None:
    """Le gcode préparé est récupérable en texte via /api/job/{id}/gcode."""
    spec = {
        "image_b64": _png_b64(16, 16),
        "adjust": {"dither": "threshold"},
        "placement": {"x_mm": 0.0, "y_mm": 0.0, "width_mm": 10.0, "height_mm": 10.0},
        "op": "engrave",
        "params": {"power": 50, "speed": 3000, "line_interval_mm": 0.5},
        "s_max": 1000,
    }
    prepared = client.post("/api/job/prepare", json=spec).json()
    gcode_id = prepared["gcode_id"]

    resp = client.get(f"/api/job/{gcode_id}/gcode")
    assert resp.status_code == 200
    text = resp.text
    # Le programme contient l'en-tête de mode (mm/absolu/avance).
    assert "G21" in text


# --------------------------------------------------------------------------- #
# /api/job/testgrid (grille de test matière)                                   #
# --------------------------------------------------------------------------- #
def test_job_testgrid(client: TestClient) -> None:
    """La grille de test renvoie un gcode stocké + la légende (powers/speeds)."""
    resp = client.post("/api/job/testgrid", json={"power_steps": 3, "speed_steps": 2})
    assert resp.status_code == 200
    body = resp.json()
    assert body["gcode_id"]
    assert body["line_count"] > 0
    assert len(body["powers"]) == 3
    assert len(body["speeds"]) == 2
    # Le gcode produit est récupérable via la même route de téléchargement.
    r2 = client.get(f"/api/job/{body['gcode_id']}/gcode")
    assert r2.status_code == 200
    assert "G21" in r2.text


# --------------------------------------------------------------------------- #
# /api/image/contour + découpe du contour                                      #
# --------------------------------------------------------------------------- #
def test_image_contour(client: TestClient) -> None:
    """L'aperçu de contour renvoie au moins un polygone fermé pour une image."""
    resp = client.post(
        "/api/image/contour",
        json={
            "image_b64": _png_b64(40, 40),
            "x_mm": 0, "y_mm": 0, "width_mm": 40, "height_mm": 40, "threshold": 250,
        },
    )
    assert resp.status_code == 200
    polys = resp.json()["polygons"]
    assert isinstance(polys, list) and len(polys) >= 1
    assert polys[0][0] == polys[0][-1]  # polygone fermé


def test_job_cut_contour(client: TestClient) -> None:
    """Le mode cut prépare un gcode de découpe (multi-passes M3) à partir de l'image."""
    spec = {
        "image_b64": _png_b64(32, 32),
        "placement": {"x_mm": 10, "y_mm": 10, "width_mm": 40, "height_mm": 40},
        "op": "cut",
        "cut": {"power": 100, "speed": 300, "passes": 2, "threshold": 250},
        "s_max": 1000,
    }
    resp = client.post("/api/job/prepare", json=spec)
    assert resp.status_code == 200
    job = resp.json()
    assert job["line_count"] > 0
    text = client.get(f"/api/job/{job['gcode_id']}/gcode").text
    assert "M3" in text  # découpe en puissance constante
    assert "G1" in text


def test_job_cut_sans_image_erreur(client: TestClient) -> None:
    """Le mode cut sans image renvoie une erreur 400 explicite."""
    resp = client.post("/api/job/prepare", json={"op": "cut", "image_b64": None})
    assert resp.status_code == 400


# --------------------------------------------------------------------------- #
# /api/projects (bibliothèque)                                                 #
# --------------------------------------------------------------------------- #
def test_projects_cycle(client: TestClient) -> None:
    """Sauvegarde, liste (avec vignette), rechargement et suppression d'un projet."""
    save = {"name": "Projet API test", "image_b64": _png_b64(20, 20), "op": "engrave"}
    created = client.post("/api/projects", json=save)
    assert created.status_code == 200
    pid = created.json()["id"]
    assert created.json()["thumbnail_b64"].startswith("data:image/png;base64,")

    listing = client.get("/api/projects").json()
    entry = next((p for p in listing if p["id"] == pid), None)
    assert entry is not None
    assert entry["name"] == "Projet API test"
    assert entry["thumbnail_b64"]  # vignette dans la liste

    full = client.get(f"/api/projects/{pid}").json()
    assert full["image_b64"] and full["name"] == "Projet API test"

    assert client.delete(f"/api/projects/{pid}").json()["deleted"] is True
    assert client.get(f"/api/projects/{pid}").status_code == 404
