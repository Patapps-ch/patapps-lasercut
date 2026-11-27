"""Bibliothèque de projets : sauvegarde et rappel de designs.

Chaque projet (image source + tous les réglages) est persisté en JSON dans le
volume de données (``/data/projects/<id>.json``), avec une miniature générée par
Pillow pour la liste de la bibliothèque. Survit aux redémarrages du conteneur.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from .models import Project, ProjectSave, ProjectSummary
from .storage import atomic_write_text

logger = logging.getLogger(__name__)

# Côté maximal (px) de la miniature stockée pour la bibliothèque.
_THUMB_MAX = 160


def _now_iso() -> str:
    """Horodatage ISO 8601 UTC (à la seconde)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _make_thumbnail(image_b64: str) -> str:
    """Génère une miniature (data URL PNG) à partir de l'image source.

    Tolérant : renvoie une chaîne vide si l'image est illisible (la bibliothèque
    affichera alors un cadre vide plutôt que de planter).
    """
    payload = image_b64.strip()
    if payload.startswith("data:"):
        comma = payload.find(",")
        if comma != -1:
            payload = payload[comma + 1 :]
    try:
        raw = base64.b64decode(payload, validate=False)
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        img.thumbnail((_THUMB_MAX, _THUMB_MAX))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return ""


class ProjectStore:
    """Stockage fichier des projets sauvegardés (un JSON par projet)."""

    def __init__(self, directory: Path) -> None:
        self._dir = Path(directory)
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path(self, project_id: str) -> Path:
        # On neutralise tout caractère de chemin dans l'id (sécurité).
        safe = "".join(c for c in project_id if c.isalnum())
        return self._dir / f"{safe}.json"

    def list(self) -> list[ProjectSummary]:
        """Liste les projets (résumés, sans l'image source), plus récents d'abord."""
        summaries: list[ProjectSummary] = []
        for path in self._dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                summaries.append(
                    ProjectSummary(
                        id=data["id"],
                        name=data.get("name", ""),
                        op=data.get("op", "engrave"),
                        created_at=data.get("created_at", ""),
                        updated_at=data.get("updated_at", ""),
                        thumbnail_b64=data.get("thumbnail_b64", ""),
                    )
                )
            except Exception as exc:
                logger.warning("Fichier projet illisible ignoré (%s) : %s", path.name, exc)
                continue  # fichier corrompu : on l'ignore
        summaries.sort(key=lambda s: s.updated_at, reverse=True)
        return summaries

    def get(self, project_id: str) -> Project | None:
        """Charge un projet complet (avec image + réglages), ou None."""
        path = self._path(project_id)
        if not path.is_file():
            return None
        try:
            return Project(**json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            return None

    def create(self, save: ProjectSave) -> Project:
        """Crée un projet à partir de l'état fourni (génère id + miniature)."""
        project_id = uuid.uuid4().hex
        now = _now_iso()
        # Vignette : image principale si présente, sinon repli sur le 1er calque
        # (utile pour les projets composés uniquement de calques). _make_thumbnail
        # est tolérant : SVG/PDF illisibles par Pillow -> vignette vide (pas d'erreur).
        thumb_src = save.image_b64 or (save.layers[0].data_b64 if save.layers else "")
        project = Project(
            **save.model_dump(),
            id=project_id,
            created_at=now,
            updated_at=now,
            thumbnail_b64=_make_thumbnail(thumb_src),
        )
        atomic_write_text(self._path(project_id), project.model_dump_json())
        return project

    def delete(self, project_id: str) -> bool:
        """Supprime un projet. Renvoie True si un fichier a été supprimé."""
        path = self._path(project_id)
        if path.is_file():
            path.unlink()
            return True
        return False
