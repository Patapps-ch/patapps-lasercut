"""Tests de la bibliothèque de projets (ProjectStore)."""

from __future__ import annotations

import base64
import io
from pathlib import Path

import numpy as np
from PIL import Image

from app.library import ProjectStore
from app.models import ProjectSave, RefImage


def _png_b64(w: int = 24, h: int = 24) -> str:
    arr = np.tile(np.linspace(0, 255, w, dtype=np.uint8), (h, 1))
    img = Image.fromarray(np.stack([arr, arr, arr], axis=-1), "RGB")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_create_list_get_delete(tmp_path: Path) -> None:
    """Cycle complet : créer -> lister -> charger -> supprimer."""
    store = ProjectStore(tmp_path)
    assert store.list() == []

    proj = store.create(ProjectSave(name="Logo test", image_b64=_png_b64(), op="cut"))
    assert proj.id
    assert proj.created_at and proj.updated_at
    assert proj.thumbnail_b64.startswith("data:image/png;base64,")

    summaries = store.list()
    assert len(summaries) == 1
    assert summaries[0].name == "Logo test"
    assert summaries[0].op == "cut"
    assert summaries[0].thumbnail_b64  # vignette présente dans la liste

    full = store.get(proj.id)
    assert full is not None
    assert full.image_b64 == _png_b64()  # image source rechargée à l'identique
    assert full.name == "Logo test"

    assert store.delete(proj.id) is True
    assert store.get(proj.id) is None
    assert store.list() == []


def test_get_et_delete_inconnu(tmp_path: Path) -> None:
    """Un id inconnu renvoie None / False (pas d'exception)."""
    store = ProjectStore(tmp_path)
    assert store.get("inexistant") is None
    assert store.delete("inexistant") is False


def test_liste_multiple(tmp_path: Path) -> None:
    """Plusieurs projets coexistent et sont tous listés."""
    store = ProjectStore(tmp_path)
    a = store.create(ProjectSave(name="A", image_b64=_png_b64()))
    b = store.create(ProjectSave(name="B", image_b64=_png_b64()))
    ids = {s.id for s in store.list()}
    assert ids == {a.id, b.id}


def test_ref_image_round_trip(tmp_path: Path) -> None:
    """Le calque de référence est sauvegardé et rechargé à l'identique."""
    store = ProjectStore(tmp_path)
    ref = RefImage(
        dataUrl="data:image/png;base64," + _png_b64(),
        x_mm=10.0, y_mm=20.0, width_mm=40.0, height_mm=30.0, opacity=0.4,
    )
    proj = store.create(ProjectSave(name="avec ref", image_b64=_png_b64(), ref_image=ref))
    full = store.get(proj.id)
    assert full is not None
    assert full.ref_image is not None
    assert full.ref_image.x_mm == 10.0
    assert full.ref_image.width_mm == 40.0
    assert abs(full.ref_image.opacity - 0.4) < 1e-9
    assert full.ref_image.dataUrl.startswith("data:image/png;base64,")


def test_sans_ref_image(tmp_path: Path) -> None:
    """Un projet sans calque de référence a ref_image = None."""
    store = ProjectStore(tmp_path)
    proj = store.create(ProjectSave(name="sans ref", image_b64=_png_b64()))
    full = store.get(proj.id)
    assert full is not None
    assert full.ref_image is None
