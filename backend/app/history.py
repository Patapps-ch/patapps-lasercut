"""Historique des jobs exécutés (fichier JSON Lines dans le volume de données).

Une ligne par job lancé : date, durée RÉELLE vs durée ESTIMÉE, lignes exécutées,
issue (terminé / interrompu / non démarré) et un court résumé de ce qui était
gravé. Sert à caler l'estimation de durée sur la vraie machine et à retrouver
ce qui a été fait. Le fichier est borné (``max_entries``).
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from .storage import atomic_write_text

_log = logging.getLogger(__name__)


class JobHistory:
    def __init__(self, path: Path, *, max_entries: int = 500) -> None:
        self.path = Path(path)
        self.max_entries = max_entries
        self._lock = threading.Lock()

    def _read_all(self) -> list[dict]:
        if not self.path.is_file():
            return []
        out: list[dict] = []
        for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue  # ligne abîmée (coupure pendant l'écriture) : ignorée
            if isinstance(item, dict):
                out.append(item)
        return out

    def append(self, entry: dict) -> None:
        """Ajoute une entrée ; réécrit le fichier (atomiquement) s'il devient trop long."""
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                items = self._read_all()
                if len(items) > self.max_entries:
                    keep = items[-self.max_entries :]
                    atomic_write_text(
                        self.path, "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in keep)
                    )
            except OSError:
                _log.warning("Historique des jobs : écriture impossible", exc_info=True)

    def recent(self, limit: int = 50) -> list[dict]:
        """Les ``limit`` derniers jobs, le plus récent en premier."""
        with self._lock:
            try:
                items = self._read_all()
            except OSError:
                return []
        return list(reversed(items[-max(1, limit) :]))
