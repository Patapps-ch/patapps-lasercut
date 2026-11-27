"""Mémorise la configuration de connexion (IP / port du laser) sur disque.

Dans l'application de bureau, l'utilisateur saisit l'adresse de son laser une
fois : elle doit survivre au redémarrage. Fichier ``connection.json`` dans le
dossier de données ; une lecture ratée retombe sur les valeurs par défaut.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from .models import ConnectionConfig
from .storage import atomic_write_text

_log = logging.getLogger(__name__)
_FILE = "connection.json"


def load_connection(data_dir: Path, default: ConnectionConfig) -> ConnectionConfig:
    path = Path(data_dir) / _FILE
    if not path.is_file():
        return default
    try:
        return ConnectionConfig(**json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        _log.warning("Configuration de connexion illisible : valeurs par défaut", exc_info=True)
        return default


def save_connection(data_dir: Path | None, config: ConnectionConfig) -> None:
    if data_dir is None:
        return
    try:
        atomic_write_text(Path(data_dir) / _FILE, config.model_dump_json(indent=2))
    except OSError:
        _log.warning("Configuration de connexion : écriture impossible", exc_info=True)
