"""Patapps LaserCut : lanceur de l'application de bureau (Windows).

Démarre le serveur (FastAPI) en interne sur un port local libre, puis ouvre une
fenêtre d'application (WebView2, déjà présent sur Windows 10/11). Aucune
connexion Internet n'est nécessaire.

- Une seule instance à la fois (deux programmes ne doivent pas piloter le même laser).
- Fermer la fenêtre pendant un job demande confirmation ; à la fermeture, le
  serveur s'arrête proprement (la machine est stoppée si elle travaillait).
- Données (presets, projets, historique, connexion) dans %LOCALAPPDATA%.
- Si WebView2 manque : l'interface s'ouvre dans le navigateur.
"""

from __future__ import annotations

import asyncio
import logging
import logging.handlers
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "Patapps LaserCut"
# Port local fixe servant de verrou « une seule instance » (jamais exposé au réseau).
_INSTANCE_LOCK_PORT = 47613


def _data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    d = Path(base) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def _setup_logging(data_dir: Path) -> logging.Logger:
    log_dir = data_dir / "logs"
    log_dir.mkdir(exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        log_dir / "lasercut.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s : %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    return logging.getLogger("lanceur")


def _message_box(text: str, title: str = APP_NAME, ok_cancel: bool = False) -> bool:
    """Boîte de dialogue Windows (le programme n'a pas de console). True = OK."""
    try:
        import ctypes

        flags = 0x40 | (0x1 if ok_cancel else 0x0)  # MB_ICONINFORMATION (+ MB_OKCANCEL)
        return ctypes.windll.user32.MessageBoxW(None, text, title, flags) == 1
    except Exception:
        print(text)
        return True


def _acquire_single_instance() -> socket.socket | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", _INSTANCE_LOCK_PORT))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_ready(url: str, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=1) as r:
                if r.status == 200:
                    return True
        except OSError:
            time.sleep(0.2)
    return False


def main() -> int:
    data_dir = _data_dir()
    log = _setup_logging(data_dir)

    lock = _acquire_single_instance()
    if lock is None:
        _message_box(f"{APP_NAME} est déjà ouvert.\n\nUtilise la fenêtre existante (une seule à la fois).")
        return 1

    # Le serveur lit sa configuration dans l'environnement : à poser AVANT l'import.
    os.environ["DATA_DIR"] = str(data_dir)
    os.environ["LASERCUT_DESKTOP"] = "1"  # n'accepte que 127.0.0.1 / localhost

    try:
        import uvicorn

        from app.main import app
    except Exception:
        log.exception("Chargement du moteur impossible")
        _message_box(
            "Le moteur de Patapps LaserCut n'a pas pu se charger.\n\n"
            f"Détails dans : {data_dir / 'logs' / 'lasercut.log'}"
        )
        return 3

    # Port libre choisi au hasard (LASERCUT_PORT permet de le fixer pour les tests).
    port = int(os.environ.get("LASERCUT_PORT") or 0) or _free_port()
    url = f"http://127.0.0.1:{port}"
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    # Le serveur tourne dans un fil secondaire : pas de gestion des signaux ici.
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
    thread = threading.Thread(target=server.run, name="serveur", daemon=True)
    thread.start()
    log.info("Démarrage %s sur %s (données : %s)", APP_NAME, url, data_dir)

    if not _wait_ready(url):
        log.error("Le serveur interne n'a pas démarré")
        _message_box(
            "Le moteur interne n'a pas pu démarrer.\n\n"
            f"Détails dans : {data_dir / 'logs' / 'lasercut.log'}"
        )
        return 2

    def job_running() -> bool:
        try:
            ctrl = app.state.controller
            return bool(ctrl.progress.running or ctrl.busy())
        except Exception:
            return False

    try:
        import webview  # pywebview (WebView2 sous Windows)

        window = webview.create_window(
            APP_NAME, url, width=1440, height=920, min_size=(1000, 680), text_select=True
        )

        def on_closing() -> bool:
            if job_running():
                return bool(
                    window.create_confirmation_dialog(
                        APP_NAME,
                        "Un job est en cours sur la machine.\n\n"
                        "Fermer arrête immédiatement la machine (laser coupé). Fermer quand même ?",
                    )
                )
            return True

        window.events.closing += on_closing
        webview.start(gui="edgechromium" if sys.platform == "win32" else None)
    except Exception:
        log.exception("Fenêtre d'application indisponible : ouverture dans le navigateur")
        webbrowser.open(url)
        while True:
            _message_box(
                f"{APP_NAME} s'est ouvert dans ton navigateur ({url}).\n\n"
                "Garde cette boîte ouverte pendant que tu travailles ; clique OK pour quitter."
            )
            if not job_running() or _message_box(
                "Un job est en cours sur la machine.\n\nQuitter arrête immédiatement la machine "
                "(laser coupé). Quitter quand même ?",
                ok_cancel=True,
            ):
                break

    # Arrêt sûr : on arrête EXPLICITEMENT la machine (feed hold + soft-reset si elle
    # travaillait) avant d'éteindre le serveur, sans dépendre de sa durée d'arrêt.
    log.info("Fermeture")
    loop = getattr(app.state, "loop", None)
    if loop is not None:
        try:
            asyncio.run_coroutine_threadsafe(app.state.controller.disconnect(), loop).result(timeout=8)
        except Exception:
            log.warning("Arrêt machine à la fermeture : échec", exc_info=True)
    server.should_exit = True
    thread.join(timeout=15)
    lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
