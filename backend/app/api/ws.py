"""Endpoint WebSocket ``/ws`` (§8.2 du contrat ARCHITECTURE.md).

Pont temps réel entre le client et le ``GrblController`` partagé :

- À l'ouverture, on s'abonne au controller via ``subscribe()`` (file
  ``asyncio.Queue`` d'events JSON-ready). Une tâche relaie en continu ces events
  vers le client.
- En parallèle, on lit les messages client -> serveur (JSON ``{type, ...}``) et
  on appelle les méthodes correspondantes du controller.
- Le ``run`` récupère les lignes de gcode depuis le store partagé
  ``app.state.gcode_store`` (rempli par ``POST /api/job/prepare``) à partir du
  ``gcode_id`` fourni. Idem pour ``frame`` (bbox dérivée des coordonnées du
  programme stocké).
- À la déconnexion (client ou erreur), on se désabonne et on annule la tâche de
  relais. La connexion machine du controller n'est PAS coupée (elle est
  partagée entre clients).
"""

from __future__ import annotations

import asyncio
import contextlib
import math
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..connection_store import save_connection
from ..models import ConnectionConfig
from ..security import origin_allowed

router = APIRouter()


# --------------------------------------------------------------------------- #
# Mapping des commandes realtime (§8.2 -> octets/méthodes du controller)       #
# --------------------------------------------------------------------------- #
# Messages refusés pendant un job / homing / cadrage : ils s'intercaleraient dans le
# flux G-code (décalage d'origine, mouvement parasite, laser allumé à la main…).
# Restent toujours permis : pause, reprise, stop, arrêt d'urgence, déconnexion.
_BLOCKED_WHILE_BUSY = {"connect", "command", "jog", "home", "set_origin", "frame", "run"}
_BLOCKED_REALTIME_WHILE_BUSY = {"unlock"}

# Bornes de sécurité (pilotage manuel).
_JOG_MAX_MM = 200.0
_JOG_FEED_MAX = 10000.0
_FRAME_POWER_MAX = 20  # % : un cadrage sert à viser, pas à graver


def _finite(value: object, default: float) -> float:
    """Convertit en float FINI (rejette nan/inf, texte, None -> ValueError)."""
    x = float(value if value is not None else default)  # type: ignore[arg-type]
    if not math.isfinite(x):
        raise ValueError("valeur numérique invalide")
    return x


def _off_bed(lines: list[str]) -> str | None:
    """Message d'erreur si le G-code sort du plateau, sinon None (dernier rempart :
    jobs, grilles de test, « Refaire le dernier », cadrage)."""
    from ..engine.job import BED_SIZE_MM

    x0, y0, x1, y1 = _bbox_from_gcode(lines)
    tol = 0.05
    if x0 < -tol or y0 < -tol or x1 > BED_SIZE_MM + tol or y1 > BED_SIZE_MM + tol:
        return (
            f"Refusé : ce programme sort du plateau {BED_SIZE_MM:.0f} × {BED_SIZE_MM:.0f} mm "
            f"(X{x0:.1f}..{x1:.1f}, Y{y0:.1f}..{y1:.1f}). Réduis ou déplace le motif."
        )
    return None


def _frame_power(value: object) -> int:
    return int(max(0.0, min(float(_FRAME_POWER_MAX), _finite(value, 5.0))))


def app_state_cfg(websocket: WebSocket) -> ConnectionConfig | None:
    """Config de connexion courante (pour annoncer le transport au client)."""
    return getattr(websocket.app.state, "connection_config", None)


_HISTORY_TASKS: set[asyncio.Task] = set()


async def _record_history(app, controller, task: asyncio.Task, gcode_id: str) -> None:
    """Attend la fin du job puis l'inscrit dans l'historique (durée réelle vs estimée)."""
    started = datetime.now(timezone.utc).astimezone()
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        if not task.done():
            raise  # c'est NOTRE tâche qu'on annule (arrêt serveur)
    except Exception:
        pass  # l'échec du job est déjà signalé ; on l'inscrit quand même
    history = getattr(app.state, "history", None)
    if history is None:
        return
    meta = (getattr(app.state, "job_meta", None) or {}).get(gcode_id) or {}
    last = controller.last_job
    if last is None:
        status = "non démarré"  # homing refusé, arrêt avant le début…
    elif last["completed"]:
        status = "terminé"
    else:
        status = "interrompu"
    entry = {
        "date": started.isoformat(timespec="seconds"),
        "status": status,
        "summary": meta.get("summary", ""),
        "mirror": meta.get("mirror", False),
        "est_time_s": meta.get("est_time_s"),
        "elapsed_s": last["elapsed_s"] if last else 0.0,
        "lines_done": last["lines_done"] if last else 0,
        "lines_total": last["lines_total"] if last else meta.get("line_count", 0),
    }
    await asyncio.to_thread(history.append, entry)


async def _handle_realtime(controller, cmd: str) -> None:
    """Traite ``{type:"realtime", cmd:...}`` en appelant le controller."""
    if cmd == "status":
        await controller.send_realtime(b"?")
    elif cmd == "hold":
        await controller.pause()
    elif cmd == "resume":
        await controller.resume()
    elif cmd == "reset":
        await controller.estop()
    elif cmd == "unlock":
        await controller.unlock()
    elif cmd == "jogcancel":
        await controller.jog_cancel()
    # cmd inconnu : ignoré silencieusement (le client est responsable du type).


def _bbox_from_gcode(lines: list[str]) -> tuple[float, float, float, float]:
    """Calcule la boîte englobante (x0,y0,x1,y1) d'un programme gcode.

    Lit les coordonnées X/Y des mouvements (G0/G1) pour cadrer le rectangle de
    framing. Tolérant : ignore les lignes sans coordonnées.
    """
    xs: list[float] = []
    ys: list[float] = []
    for raw in lines:
        line = raw.strip().upper()
        if not (line.startswith("G0") or line.startswith("G1")):
            continue
        for token in line.split():
            if token.startswith("X"):
                with contextlib.suppress(ValueError):
                    xs.append(float(token[1:]))
            elif token.startswith("Y"):
                with contextlib.suppress(ValueError):
                    ys.append(float(token[1:]))
    if not xs or not ys:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs), min(ys), max(xs), max(ys))


# --------------------------------------------------------------------------- #
# Dispatch des messages client -> serveur                                      #
# --------------------------------------------------------------------------- #
async def _dispatch(message: dict, websocket: WebSocket) -> None:
    """Traite un message client (§8.2) en appelant les méthodes du controller.

    Toute exception est capturée et renvoyée au client comme event ``error``
    (le relais des events du controller reste prioritaire pour le reste).
    """
    app = websocket.app
    controller = app.state.controller
    msg_type = message.get("type")

    busy = controller.busy()
    if busy and (
        msg_type in _BLOCKED_WHILE_BUSY
        or (msg_type == "realtime" and str(message.get("cmd", "")) in _BLOCKED_REALTIME_WHILE_BUSY)
    ):
        await _send_error(
            websocket,
            "Action refusée : un job, un homing ou un cadrage est en cours "
            "(attends la fin ou appuie sur Stop).",
        )
        return

    if msg_type == "connect":
        raw_cfg = message.get("config")
        cfg = ConnectionConfig(**raw_cfg) if raw_cfg else app.state.connection_config
        app.state.connection_config = cfg
        save_connection(getattr(app.state, "data_dir", None), cfg)
        await controller.connect(cfg)

    elif msg_type == "disconnect":
        await controller.disconnect()

    elif msg_type == "command":
        line = message.get("line")
        if isinstance(line, str) and line.strip():
            await controller.send_line(line.strip())

    elif msg_type == "realtime":
        await _handle_realtime(controller, str(message.get("cmd", "")))

    elif msg_type == "jog":
        dx = _finite(message.get("dx"), 0.0)
        dy = _finite(message.get("dy"), 0.0)
        feed = _finite(message.get("feed"), 1000.0)
        if abs(dx) > _JOG_MAX_MM or abs(dy) > _JOG_MAX_MM or not 1.0 <= feed <= _JOG_FEED_MAX:
            await _send_error(websocket, "Déplacement refusé : distance ou vitesse hors limites.")
            return
        await controller.jog(dx, dy, feed)

    elif msg_type == "home":
        # En tâche de fond : l'arrêt d'urgence reste traité pendant le homing.
        await controller.start_action("Homing", controller.home)

    elif msg_type == "set_origin":
        await controller.set_work_origin()

    elif msg_type == "run":
        gcode_id = message.get("gcode_id")
        lines = app.state.gcode_store.get(gcode_id) if gcode_id else None
        if lines is None:
            await _send_error(websocket, "Job introuvable ou expiré (gcode_id inconnu)")
            return
        if (err := _off_bed(lines)) is not None:
            await _send_error(websocket, err)
            return
        home_before = bool(message.get("home_before", True))
        frame_before = bool(message.get("frame_before", False))
        frame_bbox = _bbox_from_gcode(lines) if frame_before else None
        # Lancement EN TÂCHE DE FOND : la boucle WebSocket DOIT rester libre de
        # recevoir stop/estop/pause pendant la gravure (sinon ces commandes ne
        # sont jamais traitées avant la fin du job).
        # Un job / homing / cadrage déjà en cours : start_job refusera. On ne doit
        # alors RIEN inscrire à l'historique (sinon ligne fantôme ou en double).
        was_busy = controller.busy()
        await controller.start_job(
            lines,
            home_before=home_before,
            frame_before=frame_before,
            frame_bbox=frame_bbox,
            frame_power=_frame_power(message.get("frame_power", 5)),
        )
        task = controller._job_task
        if not was_busy and task is not None and not task.done():
            rec = asyncio.create_task(_record_history(app, controller, task, gcode_id))
            _HISTORY_TASKS.add(rec)  # référence forte (la boucle ne garde qu'une réf. faible)
            rec.add_done_callback(_HISTORY_TASKS.discard)

    elif msg_type == "pause":
        await controller.pause()

    elif msg_type == "resume":
        await controller.resume()

    elif msg_type == "stop":
        await controller.stop()

    elif msg_type == "estop":
        await controller.estop()

    elif msg_type == "frame":
        gcode_id = message.get("gcode_id")
        lines = app.state.gcode_store.get(gcode_id) if gcode_id else None
        if lines is None:
            await _send_error(websocket, "Job introuvable ou expiré (gcode_id inconnu)")
            return
        if (err := _off_bed(lines)) is not None:
            await _send_error(websocket, err)
            return
        bbox = _bbox_from_gcode(lines)
        power = _frame_power(message.get("power", 5))
        # En tâche de fond : stop / arrêt d'urgence restent traités pendant le cadrage.
        await controller.start_action("Cadrage", lambda: controller.frame(bbox, power, 3000))

    else:
        await _send_error(websocket, f"Type de message inconnu : {msg_type!r}")


async def _send_error(websocket: WebSocket, message: str) -> None:
    """Envoie un event ``error`` au client (même forme que le controller)."""
    with contextlib.suppress(Exception):
        await websocket.send_json({"type": "error", "message": message})


# --------------------------------------------------------------------------- #
# Boucle de relais des events du controller -> client                          #
# --------------------------------------------------------------------------- #
async def _relay_events(websocket: WebSocket, queue: asyncio.Queue) -> None:
    """Relaie en continu les events JSON-ready du controller vers le client."""
    while True:
        event = await queue.get()
        await websocket.send_json(event)


# --------------------------------------------------------------------------- #
# Endpoint                                                                      #
# --------------------------------------------------------------------------- #
@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """Point d'entrée WebSocket : abonnement controller + dispatch client."""
    # Refus des pages d'autres sites (le CORS ne s'applique pas aux WebSockets).
    if not origin_allowed(websocket.headers.get("origin"), websocket.headers.get("host")):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    controller = websocket.app.state.controller

    # Abonnement aux events du controller (file dédiée à ce client).
    queue = controller.subscribe()

    # Envoi immédiat de l'état courant pour synchroniser le client à l'ouverture.
    with contextlib.suppress(Exception):
        # État de la LIAISON machine d'abord : sans lui, une page rechargée se
        # croit déconnectée alors que le serveur pilote toujours la machine.
        connected = (
            controller._transport is not None
            and controller.status.state.value != "Disconnected"
        )
        cfg = app_state_cfg(websocket)
        await websocket.send_json({
            "type": "connection",
            "connected": connected,
            "transport": cfg.transport.value if cfg is not None else "tcp",
        })
        await websocket.send_json(
            {"type": "state", "data": controller.status.model_dump()}
        )
        # Réglages machine déjà lus ($120) : une page ouverte APRÈS la connexion doit
        # aussi les recevoir (durée estimée, overscan automatique).
        if connected and getattr(controller, "accel_from_machine", False):
            await websocket.send_json(
                {"type": "machine_settings", "accel_mm_s2": controller.accel_mm_s2}
            )
        await websocket.send_json(
            {"type": "job", "data": controller.progress.model_dump()}
        )

    relay_task = asyncio.create_task(_relay_events(websocket, queue))

    try:
        while True:
            message = await websocket.receive_json()
            if not isinstance(message, dict):
                await _send_error(websocket, "Message JSON attendu (objet)")
                continue
            try:
                await _dispatch(message, websocket)
            except Exception as exc:  # robustesse : une commande ne doit pas tuer le WS.
                await _send_error(websocket, f"Échec de la commande : {exc}")
    except WebSocketDisconnect:
        # Déconnexion normale du client.
        pass
    except Exception:
        # Erreur de transport : on ferme proprement côté serveur.
        pass
    finally:
        relay_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await relay_task
        controller.unsubscribe(queue)


__all__ = ["router"]
