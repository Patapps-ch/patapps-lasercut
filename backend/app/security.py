"""Garde-fous réseau : qui a le droit de piloter le laser depuis un navigateur.

Les navigateurs n'appliquent PAS le CORS aux WebSockets : sans contrôle de
l'en-tête ``Origin``, n'importe quel site ouvert par l'utilisateur pourrait se
connecter à ``ws://<serveur>:8200/ws`` et lancer un job. On n'accepte donc que :

  - les clients sans ``Origin`` (scripts, tests, outils CLI : pas un navigateur) ;
  - la page servie par Patapps LaserCut lui-même (Origin == Host de la requête) ;
  - le front de développement en local (localhost / 127.0.0.1, tout port) ;
  - les origines listées dans ``PIXI_ALLOWED_ORIGINS`` (séparées par des virgules).
"""

from __future__ import annotations

import os
import re
from urllib.parse import urlsplit

# Front Vite de développement (même machine) : http(s)://localhost:<port>.
LOCAL_ORIGIN_RE = r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"


def extra_allowed_origins() -> list[str]:
    raw = os.environ.get("PIXI_ALLOWED_ORIGINS", "")
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


def origin_allowed(origin: str | None, host: str | None) -> bool:
    """True si une page de cette origine peut piloter la machine."""
    if not origin:
        return True  # pas un navigateur
    origin = origin.strip().rstrip("/")
    if origin.lower() == "null":
        return False  # iframe sandboxée / fichier local : refusé
    if re.match(LOCAL_ORIGIN_RE, origin, re.IGNORECASE):
        return True
    if origin in extra_allowed_origins():
        return True
    netloc = urlsplit(origin).netloc.lower()
    return bool(host) and netloc == host.strip().lower()
