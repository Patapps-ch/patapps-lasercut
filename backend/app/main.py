"""Application FastAPI Patapps LaserCut (§1, §8, §11 du contrat ARCHITECTURE.md).

Assemble :
  - le lifespan qui instancie les singletons partagés (controller GRBL, service
    de presets) et le store gcode en mémoire, le tout exposé via ``app.state`` ;
  - le routeur REST (préfixe ``/api``) et la route WebSocket ``/ws`` ;
  - le service des fichiers statiques du frontend buildé (montés sur ``/``),
    avec repli ``index.html`` (SPA) si le build est présent ;
  - une politique CORS permissive en développement.

Partage du store gcode (``app.state.gcode_store``)
--------------------------------------------------
C'est un simple ``dict[str, list[str]]`` créé dans le lifespan et attaché à
``app.state``. Il est PARTAGÉ entre :
  - ``POST /api/job/prepare`` (rest.py) qui y écrit ``{gcode_id: lignes}`` ;
  - le WebSocket ``/ws`` (ws.py) qui y lit les lignes lors d'un ``run``/``frame`` ;
  - ``GET /api/job/{id}/gcode`` (rest.py) pour le téléchargement.
Le store vit le temps du process (mémoire only, non persistant) : un job doit
être (re)préparé après redémarrage. Les autres singletons (``controller``,
``presets``, ``connection_config``) sont eux aussi sur ``app.state``.
"""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from PIL import Image
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from . import __version__
from .api.rest import GcodeStore, create_router
from .api.ws import router as ws_router
from .config import get_settings
from .connection_store import load_connection
from .history import JobHistory
from .grbl.controller import GrblController
from .library import ProjectStore
from .models import ConnectionConfig
from .presets.service import PresetService
from .security import LOCAL_ORIGIN_RE, extra_allowed_origins

# Bloque les bombes de décompression (images PNG/JPG piégées).
Image.MAX_IMAGE_PIXELS = 80_000_000


class _SpaStaticFiles(StaticFiles):
    """``StaticFiles`` avec repli SPA : un 404 renvoie ``index.html``.

    Permet au routage côté client (React Router) de fonctionner sur un
    rechargement de page : toute route inconnue sert l'``index.html`` du build
    au lieu d'un 404, sauf les vrais fichiers statiques manquants.
    """

    async def get_response(self, path: str, scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code == 404:
                return await super().get_response("index.html", scope)
            raise


def _frontend_dist() -> Path | None:
    """Localise le dossier ``dist`` du frontend buildé, s'il existe.

    En image Docker, le build est copié à côté du package ``app`` (``app/dist``
    ou ``static``). En dev, il peut se trouver dans ``frontend/dist``. On
    retourne le premier candidat existant contenant un ``index.html``.
    """
    here = Path(__file__).resolve().parent  # .../backend/app
    candidates = [
        here / "dist",
        here / "static",
        here.parent / "dist",
        here.parent.parent / "frontend" / "dist",
    ]
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Cycle de vie : crée les singletons partagés puis nettoie à l'arrêt."""
    settings = get_settings()

    # --- Service de presets (builtin fourni + custom dans le volume) ---
    builtin_path = Path(__file__).resolve().parent / "presets" / "materials.json"
    custom_path = settings.data_dir / "custom_presets.json"
    app.state.presets = PresetService(builtin_path=builtin_path, custom_path=custom_path)

    # --- Controller GRBL (UNE seule instance partagée) ---
    app.state.controller = GrblController()

    # --- Bibliothèque de projets (designs sauvegardés dans le volume) ---
    app.state.projects = ProjectStore(settings.data_dir / "projects")

    # --- Store gcode en mémoire (LRU borné), partagé rest <-> ws ---
    app.state.gcode_store = GcodeStore()
    # Infos des jobs préparés (pour l'historique) et historique persistant.
    app.state.job_meta = GcodeStore(max_items=50)
    app.state.history = JobHistory(settings.data_dir / "history.jsonl")

    # --- Config de connexion mémorisée (réglable par l'UI, pas de connexion auto) ---
    # Relue depuis le disque (application de bureau : l'IP saisie une fois est gardée).
    app.state.data_dir = settings.data_dir
    app.state.connection_config = load_connection(
        settings.data_dir, ConnectionConfig(host=settings.pixi_host, port=settings.pixi_port)
    )

    # Boucle du serveur : le lanceur de bureau s'en sert pour arrêter la machine à la fermeture.
    app.state.loop = asyncio.get_running_loop()

    try:
        yield
    finally:
        # Déconnexion propre de la machine si une session était ouverte.
        try:
            await app.state.controller.disconnect()
        except Exception:
            pass


def create_app() -> FastAPI:
    """Construit et configure l'application FastAPI."""
    app = FastAPI(
        title="Patapps LaserCut",
        version=__version__,
        description="Pilotage web du graveur laser AlgoLaser Pixi 10W.",
        lifespan=lifespan,
    )

    # CORS limité : en prod le front est servi en MÊME origine (aucun besoin) ;
    # on n'ouvre qu'au front Vite local (dev) et aux origines de
    # ``PIXI_ALLOWED_ORIGINS``. Un site tiers ne peut donc ni lire ni écrire /api.
    # Désactivable par ``PIXI_DISABLE_CORS=1``.
    if os.environ.get("PIXI_DISABLE_CORS") != "1":
        app.add_middleware(
            CORSMiddleware,
            allow_origins=extra_allowed_origins(),
            allow_origin_regex=LOCAL_ORIGIN_RE,
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    # Application de bureau : le serveur n'écoute que sur 127.0.0.1. On refuse toute
    # requête adressée à un autre nom d'hôte (protection « DNS rebinding » : une page
    # web dont le domaine pointerait vers 127.0.0.1 ne peut pas piloter le laser).
    if os.environ.get("LASERCUT_DESKTOP") == "1":
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    # API REST (/api) et WebSocket (/ws).
    app.include_router(create_router())
    app.include_router(ws_router)

    # Service du frontend buildé (SPA) sur "/" si disponible.
    dist = _frontend_dist()
    if dist is not None:
        # ``html=True`` sert ``index.html`` à la racine et pour un chemin de
        # répertoire ; ``_SpaStaticFiles`` ajoute le repli SPA (renvoie
        # ``index.html`` au lieu d'un 404 pour les routes "client-side").
        # Monté en DERNIER, après /api et /ws, pour ne pas les masquer.
        app.mount(
            "/",
            _SpaStaticFiles(directory=str(dist), html=True),
            name="frontend",
        )
    else:
        # Pas de build présent (dev backend seul) : page d'accueil minimale FR.
        @app.get("/", include_in_schema=False)
        async def root() -> dict:
            """Message d'accueil quand le frontend n'est pas encore buildé."""
            return {
                "service": "Patapps LaserCut",
                "version": __version__,
                "message": (
                    "Frontend non buildé. API disponible sous /api, WebSocket sous /ws."
                ),
            }

    return app


# Instance ASGI exposée à uvicorn (``uvicorn app.main:app``).
app = create_app()


__all__ = ["app", "create_app", "lifespan"]
