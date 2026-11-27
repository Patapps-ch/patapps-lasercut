"""Service de gestion des presets matériaux (§7 du contrat ARCHITECTURE.md).

Combine les presets *builtin* (livrés dans ``materials.json``, jamais modifiés)
et les presets *custom* persistés dans un fichier JSON sur volume
(``/data/custom_presets.json``). Toute lecture/écriture est validée via le
modèle pydantic :class:`MaterialPreset`.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.models import MaterialPreset
from app.storage import atomic_write_text

logger = logging.getLogger(__name__)


class PresetService:
    """Chargement, listing et CRUD des presets matériaux.

    - ``builtin_path`` : dataset livré (lecture seule, jamais réécrit).
    - ``custom_path`` : fichier JSON des presets utilisateur (créé à la demande).
    """

    def __init__(self, builtin_path: Path, custom_path: Path) -> None:
        self.builtin_path = Path(builtin_path)
        self.custom_path = Path(custom_path)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # Chargement bas niveau                                              #
    # ------------------------------------------------------------------ #
    def _load_file(self, path: Path) -> list[MaterialPreset]:
        """Lit un fichier JSON (liste de presets) et le valide.

        Retourne une liste vide si le fichier est absent ou vide.
        """
        if not path.exists():
            return []
        raw = path.read_text(encoding="utf-8").strip()
        if not raw:
            return []
        data = json.loads(raw)
        if not isinstance(data, list):
            raise ValueError("Le fichier de presets doit contenir une liste JSON.")
        out: list[MaterialPreset] = []
        for item in data:
            try:
                out.append(MaterialPreset.model_validate(item))
            except ValueError:
                # Un preset devenu invalide (bornes plus strictes) est ignoré seul.
                name = item.get("name") if isinstance(item, dict) else None
                logger.warning("Preset ignoré (valeurs hors limites) : %s", name)
        return out

    def _load_builtin(self) -> list[MaterialPreset]:
        """Charge les presets livrés en forçant ``builtin=True``."""
        presets = self._load_file(self.builtin_path)
        return [p.model_copy(update={"builtin": True}) for p in presets]

    def _load_custom(self) -> list[MaterialPreset]:
        """Charge les presets utilisateur en forçant ``builtin=False``.

        Si le fichier custom est illisible (JSON invalide, encodage ou schéma
        pydantic), il est renommé en ``<nom>.corrompu-<horodatage>.bak``, un
        avertissement est journalisé et une liste vide est renvoyée.
        """
        try:
            presets = self._load_file(self.custom_path)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            backup = self.custom_path.with_name(f"{self.custom_path.name}.corrompu-{stamp}.bak")
            try:
                self.custom_path.replace(backup)
            except OSError as move_exc:
                logger.warning(
                    "Fichier de presets custom illisible (%s) et impossible à renommer : %s",
                    self.custom_path,
                    move_exc,
                )
            else:
                logger.warning(
                    "Fichier de presets custom illisible (%s), renommé en %s : %s",
                    self.custom_path,
                    backup.name,
                    exc,
                )
            return []
        return [p.model_copy(update={"builtin": False}) for p in presets]

    def _save_custom(self, presets: list[MaterialPreset]) -> None:
        """Écrit la liste des presets custom dans ``custom_path`` de façon atomique."""
        payload = [p.model_dump(mode="json") for p in presets]
        atomic_write_text(
            self.custom_path,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )

    # ------------------------------------------------------------------ #
    # API publique                                                       #
    # ------------------------------------------------------------------ #
    def list(self) -> list[MaterialPreset]:
        """Retourne tous les presets : builtin d'abord, puis custom."""
        return self._load_builtin() + self._load_custom()

    def get(self, id: str) -> MaterialPreset | None:
        """Retourne le preset d'identifiant ``id`` ou ``None`` s'il n'existe pas."""
        for preset in self.list():
            if preset.id == id:
                return preset
        return None

    def create(self, p: MaterialPreset) -> MaterialPreset:
        """Crée (ou remplace) un preset custom et l'écrit dans ``custom_path``.

        Le preset est toujours enregistré avec ``builtin=False``. Si un preset
        custom partage le même ``id``, il est remplacé.
        """
        preset = p.model_copy(update={"builtin": False})
        with self._lock:
            customs = self._load_custom()
            customs = [c for c in customs if c.id != preset.id]
            customs.append(preset)
            self._save_custom(customs)
        return preset

    def delete(self, id: str) -> bool:
        """Supprime un preset custom. Retourne ``True`` si supprimé.

        Les presets builtin ne sont jamais supprimés (retourne ``False``).
        """
        with self._lock:
            customs = self._load_custom()
            remaining = [c for c in customs if c.id != id]
            if len(remaining) == len(customs):
                return False
            self._save_custom(remaining)
        return True
