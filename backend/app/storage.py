"""Utilitaires d'écriture sûre sur disque (écriture atomique).

Garantit qu'une coupure brutale pendant la sauvegarde d'un fichier JSON ne
laisse jamais un fichier vide ou tronqué sur le volume de données.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path


def atomic_write_text(path: Path, text: str) -> None:
    """Écrit ``text`` (UTF-8) dans ``path`` de manière atomique.

    Écrit dans un fichier temporaire situé dans le même dossier (même système
    de fichiers), force la vidange sur disque (``flush`` + ``os.fsync``), puis
    remplace la cible via ``os.replace``. Crée le dossier parent si nécessaire.
    En cas d'erreur, supprime le fichier temporaire avant de relancer.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
            encoding="utf-8",
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)
        raise
