"""Controller GRBL : cœur du pilotage de la machine.

Source de vérité : §5 et §8.2 du contrat ARCHITECTURE.md.

Responsabilités :
  - gérer le transport (TCP ou série) et son cycle de vie ;
  - streamer le g-code en *character-counting* (deque des longueurs envoyées +
    ``bytes_in_flight``) pour ne jamais saturer le buffer RX de GRBL ;
  - poller le status report (``?``) toutes les 200 ms ;
  - router chaque ligne reçue via ``protocol.parse_status`` / ``parse_message`` ;
  - exposer un pub/sub d'événements (dicts JSON-ready) vers la couche WebSocket ;
  - offrir les actions haut niveau (home, jog, run_job, pause, stop, estop, …).

Une **seule** instance est partagée par l'application (singleton créé dans le
lifespan de ``main.py``). Le code est entièrement asynchrone : aucune I/O
bloquante (le série/TCP passe par asyncio via la couche transport).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import deque

from ..models import (
    ConnectionConfig,
    JobProgress,
    MachineState,
    MachineStatus,
    TransportType,
)
from . import protocol
from .protocol import (
    RT_HOLD,
    RT_JOG_CANCEL,
    RT_RESET,
    RT_RESUME,
    RT_STATUS,
    RX_BUFFER_SIZE,
)
from .transport import SerialTransport, TcpTransport, Transport

# Période d'envoi de l'octet de status report (§5 : toutes les 200 ms).
_POLL_INTERVAL_S = 0.20
# Sans AUCUN rapport d'état pendant ce délai, la liaison est considérée perdue.
_LINK_LOST_S = 5.0

_log = logging.getLogger(__name__)

# Mapping des libellés d'état GRBL -> enum MachineState. Les sous-états
# (ex. "Hold:0", "Door:1") sont tronqués au ':' avant lookup.
_STATE_MAP: dict[str, MachineState] = {
    "Idle": MachineState.idle,
    "Run": MachineState.run,
    "Hold": MachineState.hold,
    "Jog": MachineState.jog,
    "Alarm": MachineState.alarm,
    "Home": MachineState.home,
    "Door": MachineState.door,
    "Check": MachineState.check,
    "Sleep": MachineState.sleep,
}


def _state_from_grbl(label: str) -> MachineState:
    """Convertit un libellé d'état GRBL (possiblement sous-état) en enum."""
    base = label.split(":", 1)[0]
    return _STATE_MAP.get(base, MachineState.idle)


class GrblController:
    """Pilote de haut niveau d'un GRBL 1.1 (Pixi 10W)."""

    def __init__(self) -> None:
        # État courant et progression du job (modèles pydantic partagés).
        self.status: MachineStatus = MachineStatus()
        self.progress: JobProgress = JobProgress()

        # Accélération X de la machine (mm/s²), lue depuis $120 au connect.
        # Défaut = valeur typique du Pixi ; alimente l'auto-overscan et l'ETA.
        self.accel_mm_s2: float = 300.0
        # Courses max ($130/$131) lues à la connexion ; None tant que non lues.
        self.max_travel_mm: tuple[float, float] | None = None
        self.accel_from_machine: bool = False  # True une fois $120 lu sur la machine

        # Dernier WCO (work coordinate offset) connu. grblHAL ne le renvoie PAS à
        # chaque status report (économie de bande passante) : on le mémorise pour
        # toujours pouvoir calculer WPos = MPos - WCO (la position DE TRAVAIL, celle
        # du repère du gcode, affichée par le marqueur d'aperçu).
        self._wco: tuple[float, float, float] = (0.0, 0.0, 0.0)

        # Transport actif (None tant que non connecté).
        self._transport: Transport | None = None
        self._config: ConnectionConfig | None = None

        # Tâches de fond : lecture du flux + polling du status.
        self._read_task: asyncio.Task | None = None
        self._poll_task: asyncio.Task | None = None

        # --- streaming character-counting ---------------------------------- #
        # File des lignes à envoyer (chaque entrée = ligne SANS le '\n' final).
        self._send_queue: asyncio.Queue[str] = asyncio.Queue()
        # Longueurs (octets, '\n' inclus) des lignes envoyées et non encore
        # acquittées, dans l'ordre d'envoi.
        self._inflight: deque[int] = deque()
        self._bytes_in_flight: int = 0

        # Événement de synchronisation : signalé à chaque 'ok'/'error' reçu.
        # Permet à run_job d'attendre l'acquittement complet de la file.
        self._ack_event: asyncio.Event = asyncio.Event()
        # Compteur de lignes acquittées (ok + error) depuis le dernier reset.
        self._acked: int = 0

        # Garde-fou : verrou pour l'envoi physique (write) sur le transport.
        self._write_lock: asyncio.Lock = asyncio.Lock()

        # --- pub/sub -------------------------------------------------------- #
        self._subscribers: set[asyncio.Queue[dict]] = set()

        # Drapeau d'arrêt demandé (stop/estop) pour interrompre un run_job.
        self._abort: bool = False

        # Tâche de fond du job courant (séquence cadrage + run_job). None si aucun.
        # Lancer le job en tâche de fond est ESSENTIEL : sinon la boucle WS reste
        # bloquée pendant toute la gravure et ne peut PAS traiter stop/estop.
        self._job_task: asyncio.Task | None = None

        # Sécurité : erreurs GRBL reçues, redémarrages (bannière) vus, dernier
        # rapport d'état (détection de liaison morte) et arrêt en cours (la
        # pompe d'envoi n'écrit plus rien pendant un arrêt).
        self._error_count: int = 0
        self._last_error: str = ""
        self._resets_seen: int = 0
        self._last_status_t: float = 0.0
        # Bilan du dernier job réellement streamé (historique) ; None si non démarré.
        self.last_job: dict | None = None
        self._halting: int = 0  # > 0 : un arrêt est en cours (compteur, arrêts imbriqués)

    # ===================================================================== #
    # Pub/sub d'événements                                                  #
    # ===================================================================== #
    def subscribe(self) -> asyncio.Queue[dict]:
        """Crée et enregistre une file d'événements pour un nouvel abonné."""
        q: asyncio.Queue[dict] = asyncio.Queue()
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict]) -> None:
        """Retire un abonné (idempotent)."""
        self._subscribers.discard(q)

    def _emit(self, event: dict) -> None:
        """Pousse un événement JSON-ready à tous les abonnés (non bloquant)."""
        for q in list(self._subscribers):
            q.put_nowait(event)

    def _emit_state(self) -> None:
        """Émet l'état machine courant (data = MachineStatus sérialisé)."""
        self._emit({"type": "state", "data": self.status.model_dump()})

    def _emit_job(self) -> None:
        """Émet la progression du job (data = JobProgress sérialisé)."""
        self._emit({"type": "job", "data": self.progress.model_dump()})

    def _emit_console(self, direction: str, line: str) -> None:
        """Émet une ligne console (dir = 'tx' ou 'rx')."""
        self._emit({"type": "console", "dir": direction, "line": line})

    # ===================================================================== #
    # Connexion                                                             #
    # ===================================================================== #
    async def connect(self, cfg: ConnectionConfig) -> None:
        """Ouvre le transport, lance les boucles de fond et initialise GRBL.

        Étapes : instanciation du transport selon ``cfg.transport``, connexion,
        démarrage des tâches read+poll, soft-reset doux (RT_RESET), puis lecture
        des réglages ``$$``. Si ``$32`` (laser mode) n'est pas à 1, émet une
        *notice* : on ne force aucun réglage destructeur.
        """
        # Déconnexion préalable propre si une session est déjà ouverte.
        if self._transport is not None:
            await self.disconnect()

        self._config = cfg

        # Sélection du transport selon la configuration.
        if cfg.transport == TransportType.serial:
            device = cfg.serial_device or ""
            if not device:
                raise ConnectionError("Périphérique série non spécifié.")
            transport: Transport = SerialTransport(device, baud=cfg.baud)
        else:
            transport = TcpTransport(cfg.host, cfg.port)

        # Connexion physique (lève ConnectionError en cas d'échec).
        await transport.connect()
        self._transport = transport

        # Réinitialisation de l'état de streaming.
        self._reset_streaming_state()
        self._abort = False

        # Lancement des tâches de fond.
        self._last_status_t = time.monotonic()
        self._read_task = asyncio.create_task(self._read_loop())
        self._poll_task = asyncio.create_task(self._poll_loop())

        # État connecté : on part d'Idle (sera corrigé par le premier status).
        self.status.state = MachineState.idle
        self._emit({
            "type": "connection",
            "connected": True,
            "transport": cfg.transport.value,
        })
        self._emit_state()

        # Soft-reset doux pour repartir d'un état propre, puis bienvenue.
        await self.send_realtime(RT_RESET)
        await asyncio.sleep(0.3)

        # Lecture des réglages GRBL ($$) et vérification du laser mode.
        await self._read_settings()

    async def disconnect(self) -> None:
        """Ferme le transport et arrête proprement les tâches de fond.

        Si la machine travaille encore (job, cadrage, mouvement), on la STOPPE
        d'abord (feed hold + soft-reset : laser coupé) : sinon elle continuerait
        d'exécuter son buffer, laser compris, une fois la liaison fermée.
        """
        busy = self.progress.running or self.status.state in (
            MachineState.run,
            MachineState.hold,
            MachineState.jog,
            MachineState.home,
        )
        # Demande l'arrêt d'un éventuel job en cours, puis annule les tâches.
        self._abort = True
        if busy and self._transport is not None:
            with contextlib.suppress(Exception):
                await self._halt_machine()
        for task in (self._read_task, self._poll_task, self._job_task):
            if task is not None:
                task.cancel()
        for task in (self._read_task, self._poll_task, self._job_task):
            if task is not None:
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._read_task = None
        self._poll_task = None
        self._job_task = None

        # Fermeture du transport.
        transport_label = (
            self._config.transport.value if self._config is not None else "tcp"
        )
        if self._transport is not None:
            try:
                await self._transport.disconnect()
            finally:
                self._transport = None

        # Remise à zéro de l'état.
        self._reset_streaming_state()
        self.progress = JobProgress()
        self.status.state = MachineState.disconnected
        self.status.homed = False
        self._emit({
            "type": "connection",
            "connected": False,
            "transport": transport_label,
        })
        self._emit_state()

    async def _read_settings(self) -> None:
        """Envoie ``$$`` et inspecte $32 (laser mode) ; notice si désactivé.

        On envoie la requête puis on laisse la boucle de lecture collecter les
        réglages dans ``self._settings``. Après un court délai, on vérifie $32.
        """
        self._settings: dict[str, str] = {}
        await self.send_line("$$")
        await asyncio.sleep(0.4)

        laser = self._settings.get("32")
        if laser is not None:
            try:
                enabled = int(float(laser)) == 1
            except ValueError:
                enabled = False
            if not enabled:
                self._emit({
                    "type": "notice",
                    "message": (
                        "Le mode laser GRBL ($32) n'est pas activé. "
                        "Réglez $32=1 sur la machine pour une gravure correcte."
                    ),
                })

        # Courses max X/Y ($130/$131, mm) : taille réelle de la zone atteignable.
        travel: list[float] = []
        for key in ("130", "131"):
            try:
                travel.append(float(self._settings.get(key, "")))
            except ValueError:
                break
        if len(travel) == 2 and travel[0] > 0 and travel[1] > 0:
            self.max_travel_mm = (travel[0], travel[1])
            self._emit({"type": "machine_settings", "max_travel_mm": list(self.max_travel_mm)})
            self._emit({
                "type": "notice",
                "message": (
                    f"Courses machine ($130/$131) : X {travel[0]:.0f} mm, Y {travel[1]:.0f} mm."
                ),
            })

        # Accélération X ($120, mm/s²) : alimente l'auto-overscan (d=v²/2a) et
        # l'ETA. On mémorise la vraie valeur machine et on l'expose au client.
        accel = self._settings.get("120")
        if accel is not None:
            try:
                self.accel_mm_s2 = float(accel)
                self.accel_from_machine = True
            except ValueError:
                pass
            else:
                self._emit({"type": "machine_settings", "accel_mm_s2": self.accel_mm_s2})
                self._emit({
                    "type": "notice",
                    "message": f"Accélération machine ($120) = {self.accel_mm_s2:.0f} mm/s².",
                })

    # ===================================================================== #
    # Commandes bas niveau                                                  #
    # ===================================================================== #
    async def send_line(self, line: str) -> None:
        """Place une ligne dans la file d'envoi (streaming character-counting).

        Le retour ``\\n`` est ajouté au moment de l'écriture physique. La file
        est pompée par ``_pump_send_queue`` en respectant le buffer RX.
        """
        clean = line.strip()
        if not clean:
            return
        await self._send_queue.put(clean)
        await self._pump_send_queue()

    async def send_realtime(self, b: bytes) -> None:
        """Envoie immédiatement un octet temps réel (bypass du buffer RX)."""
        transport = self._transport
        if transport is None:
            return
        async with self._write_lock:
            await transport.write(b)

    async def _pump_send_queue(self) -> None:
        """Envoie autant de lignes que le buffer RX de GRBL le permet.

        Invariant character-counting : on n'envoie une ligne que si
        ``bytes_in_flight + len(line) + 1 <= RX_BUFFER_SIZE - 1`` (le +1 pour le
        ``\\n``). Chaque ligne envoyée empile sa longueur dans ``_inflight``.
        """
        transport = self._transport
        if transport is None:
            return

        async with self._write_lock:
            while not self._send_queue.empty():
                if self._halting > 0:
                    # Arrêt en cours : plus AUCUNE ligne ne part vers la machine.
                    break
                line = self._send_queue._queue[0]  # peek sans retirer
                payload_len = len(line) + 1  # '\n' compris
                if self._bytes_in_flight + payload_len > RX_BUFFER_SIZE - 1:
                    # Le buffer RX serait dépassé : on attend des 'ok'.
                    break
                # On peut envoyer : retirer réellement de la file.
                self._send_queue.get_nowait()
                self._inflight.append(payload_len)
                self._bytes_in_flight += payload_len
                await transport.write((line + "\n").encode("ascii", "replace"))
                self._emit_console("tx", line)

    def _on_ack(self) -> None:
        """Traite un acquittement ('ok' ou 'error') : libère le buffer RX."""
        if self._inflight:
            sent = self._inflight.popleft()
            self._bytes_in_flight -= sent
            if self._bytes_in_flight < 0:
                self._bytes_in_flight = 0
        self._acked += 1
        self._ack_event.set()

    async def _halt_machine(self) -> None:
        """Coupe tout : purge locale, feed hold puis soft-reset (laser coupé).

        La file locale est vidée AVANT d'écrire, et la pompe n'envoie plus rien
        tant que ``_halting`` est vrai : aucune ligne en attente ne peut partir
        vers la machine juste après le reset.
        """
        self._halting += 1
        try:
            self._reset_streaming_state()
            with contextlib.suppress(Exception):
                await self.send_realtime(RT_HOLD)
                await asyncio.sleep(0.1)
                await self.send_realtime(RT_RESET)
                await asyncio.sleep(0.2)
            self._reset_streaming_state()
        finally:
            self._halting -= 1
        # Après un reset, la position n'est plus garantie : re-homing exigé.
        self.status.homed = False

    def busy(self) -> bool:
        """True si un job ou une action machine (homing, cadrage) est en cours."""
        return self._job_task is not None and not self._job_task.done()

    async def start_action(self, label: str, action) -> None:
        """Lance une action machine longue (homing, cadrage) EN TÂCHE DE FOND.

        La boucle WebSocket reste libre de recevoir stop / arrêt d'urgence pendant
        l'action. Refusée si un job ou une autre action est déjà en cours.
        """
        if self.busy():
            self._emit({
                "type": "notice",
                "message": f"{label} impossible : un job ou une action est déjà en cours.",
            })
            return
        self._abort = False

        async def _run() -> None:
            try:
                await action()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # une action ratée ne doit pas tuer le serveur
                with contextlib.suppress(Exception):
                    await self._halt_machine()
                self._emit({"type": "error", "message": f"{label} interrompu : {exc}"})

        self._job_task = asyncio.create_task(_run())

    def _reset_streaming_state(self) -> None:
        """Réinitialise toutes les structures du streaming character-counting."""
        # Vide la file d'envoi.
        while not self._send_queue.empty():
            try:
                self._send_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        self._inflight.clear()
        self._bytes_in_flight = 0
        self._acked = 0
        self._ack_event.clear()

    # ===================================================================== #
    # Boucles de fond : lecture & polling                                   #
    # ===================================================================== #
    async def _read_loop(self) -> None:
        """Consomme les lignes du transport et les route vers les parseurs."""
        transport = self._transport
        if transport is None:
            return
        try:
            async for line in transport.read_lines():
                if line is None:
                    continue
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    self._handle_line(stripped)
                except Exception:  # ligne corrompue : ne JAMAIS tuer la lecture
                    _log.warning("Ligne machine illisible ignorée : %r", stripped, exc_info=True)
        except asyncio.CancelledError:
            raise
        except (ConnectionError, OSError) as exc:
            # Perte de liaison réseau/série : signaler et clore proprement.
            self._emit({"type": "error", "message": f"Liaison perdue : {exc}"})
            self._mark_link_closed()
            return
        if self._transport is not None:
            # Fin de flux « propre » (la machine a fermé la connexion) : même traitement.
            self._emit({"type": "error", "message": "La machine a fermé la connexion."})
            self._mark_link_closed()

    def _mark_link_closed(self) -> None:
        """Annonce la perte de liaison (interface : « déconnecté », job arrêté)."""
        if self.progress.running:
            self._abort = True
            self._ack_event.set()
        self._emit({
            "type": "connection",
            "connected": False,
            "transport": self._config.transport.value if self._config is not None else "tcp",
        })
        self.status.state = MachineState.disconnected
        self._emit_state()

    def _handle_line(self, line: str) -> None:
        """Route une ligne reçue : status report ou message GRBL."""
        # 1) Status report : <Idle|MPos:...|FS:...>.
        status = protocol.parse_status(line)
        if status is not None:
            self._apply_status(status)
            return

        # 2) Message GRBL (ok / error / alarm / msg / setting / welcome / ...).
        # On émet la console RX pour tout ce qui n'est pas un status report.
        self._emit_console("rx", line)

        msg = protocol.parse_message(line)
        if msg is None:
            return

        kind = msg["type"]
        if kind in ("ok", "error"):
            if kind == "error":
                # Compté AVANT l'ack : run_job, réveillé par l'ack, doit le voir.
                self._error_count += 1
                self._last_error = f"error:{msg['code']} ({msg['message']})"
            # Acquittement de streaming (libère le buffer RX) dans les deux cas.
            self._on_ack()
            if kind == "error":
                self._emit({
                    "type": "error",
                    "message": f"GRBL error:{msg['code']} : {msg['message']}",
                })
        elif kind == "alarm":
            self.status.state = MachineState.alarm
            self._emit({
                "type": "alarm",
                "code": msg["code"],
                "message": msg["message"],
            })
            self._emit_state()
        elif kind == "welcome":
            # Reset/redémarrage de GRBL : on repart d'un buffer vide.
            self._resets_seen += 1
            self._reset_streaming_state()
            self.status.homed = False
            if self.progress.running and not self._abort:
                # Redémarrage NON demandé pendant un job (coupure, watchdog) :
                # position et état perdus -> on n'envoie plus rien.
                self._abort = True
                self._ack_event.set()
                self._emit({
                    "type": "error",
                    "message": (
                        "La machine a redémarré pendant le job (coupure ou reset). "
                        "Job annulé : refais le homing avant de relancer."
                    ),
                })
        elif kind == "msg":
            self._emit({"type": "notice", "message": msg["text"]})
        elif kind == "setting":
            # Mémorisation des réglages pour la vérification $32.
            if not hasattr(self, "_settings"):
                self._settings = {}
            self._settings[msg["key"]] = msg["value"]

    def _apply_status(self, status: dict) -> None:
        """Met à jour ``self.status`` depuis un status report parsé et émet.

        On CACHE le WCO (renvoyé seulement périodiquement par grblHAL) afin de
        toujours reconstituer MPos et WPos, même quand un report ne contient que
        l'un des deux. WPos = position DANS le repère du gcode (ce que le marqueur
        d'aperçu doit montrer).
        """
        self._last_status_t = time.monotonic()
        self.status.state = _state_from_grbl(status.get("state", "Idle"))

        wco = status.get("wco")
        if wco is not None:
            self._wco = (float(wco[0]), float(wco[1]), float(wco[2]))

        mpos = status.get("mpos")
        wpos = status.get("wpos")
        if mpos is not None:
            self.status.mpos = tuple(mpos)  # type: ignore[assignment]
            # WPos = MPos - WCO (WCO caché si absent de ce report).
            self.status.wpos = tuple(m - o for m, o in zip(mpos, self._wco))  # type: ignore[assignment]
        elif wpos is not None:
            self.status.wpos = tuple(wpos)  # type: ignore[assignment]
            self.status.mpos = tuple(w + o for w, o in zip(wpos, self._wco))  # type: ignore[assignment]

        self.status.feed = float(status.get("feed", 0.0))
        self.status.spindle = float(status.get("spindle", 0.0))
        self._emit_state()

    async def _poll_loop(self) -> None:
        """Envoie l'octet de status report toutes les 200 ms."""
        silent = False  # alerte « ne répond plus » déjà émise
        try:
            while True:
                await self.send_realtime(RT_STATUS)
                await asyncio.sleep(_POLL_INTERVAL_S)
                # Liaison muette (WiFi coupé, laser éteint) même HORS job : sans
                # ça, l'interface afficherait « connecté » avec un état figé.
                age = time.monotonic() - self._last_status_t
                if age > 2 * _LINK_LOST_S and not silent:
                    silent = True
                    self._emit({
                        "type": "error",
                        "message": (
                            f"La machine ne répond plus depuis {age:.0f} s (WiFi ? laser éteint ?). "
                            "L'état affiché n'est plus à jour : reconnecte-toi."
                        ),
                    })
                elif age <= _LINK_LOST_S and silent:
                    silent = False
                    self._emit({"type": "notice", "message": "La machine répond de nouveau."})
        except asyncio.CancelledError:
            raise
        except (ConnectionError, OSError):
            # La boucle de lecture gère déjà l'annonce de déconnexion.
            return
        except Exception:
            # Bug inattendu : on le journalise et on relance le polling (sinon la
            # détection de liaison morte interromprait tous les jobs à tort).
            _log.exception("Boucle de polling interrompue : relance")
            if self._transport is not None:
                self._poll_task = asyncio.create_task(self._poll_loop())

    # ===================================================================== #
    # Actions haut niveau                                                   #
    # ===================================================================== #
    async def _wait_idle(self, timeout: float = 60.0) -> None:
        """Attend que la machine revienne à l'état Idle (ou Alarm/Disconnected).

        Utilisé après $H ou en fin de job. S'appuie sur les status reports
        rafraîchis par la boucle de polling.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.status.state in (
                MachineState.idle,
                MachineState.alarm,
                MachineState.disconnected,
            ):
                return
            await asyncio.sleep(0.05)

    async def _drain_inflight(self, timeout: float = 120.0) -> None:
        """Attend l'acquittement de toutes les lignes encore en vol."""
        deadline = time.monotonic() + timeout
        while self._inflight and not self._abort:
            self._ack_event.clear()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            try:
                await asyncio.wait_for(self._ack_event.wait(), timeout=remaining)
            except asyncio.TimeoutError:
                return

    async def home(self) -> bool:
        """Lance le homing ``$H`` et VÉRIFIE qu'il a réussi.

        Attend d'abord la fin d'un mouvement en cours (ex. cadrage) : GRBL refuse
        ``$H`` pendant un mouvement (error:8). Renvoie True seulement si la machine
        a accepté ``$H`` (aucune erreur) et est revenue Idle.
        """
        self.status.homed = False
        await asyncio.sleep(0.3)
        await self._wait_idle()
        if self._abort:
            return False  # Stop pendant l'attente : surtout ne PAS envoyer $H
        errors_before = self._error_count
        await self.send_line("$H")
        # On laisse GRBL passer en Home puis revenir Idle.
        await asyncio.sleep(0.1)
        await self._drain_inflight()
        await self._wait_idle()
        if self._error_count != errors_before:
            self._emit({
                "type": "error",
                "message": f"Homing refusé par la machine ({self._last_error}).",
            })
            self._emit_state()
            return False
        if self.status.state == MachineState.idle and not self._abort:
            self.status.homed = True
            self._emit_state()
            return True
        if not self._abort and self.status.state != MachineState.alarm:
            self._emit({
                "type": "error",
                "message": (
                    f"Homing non confirmé : la machine est en état « {self.status.state.value} ». "
                    "Job non lancé."
                ),
            })
        return False

    async def unlock(self) -> None:
        """Déverrouille la machine après une alarme (``$X``)."""
        await self.send_line("$X")

    async def jog(self, dx: float, dy: float, feed: float) -> None:
        """Déplacement relatif (jog) : ``$J=G91 G21 X.. Y.. F..``."""
        # G91 (relatif) + G21 (mm). On ne déplace que les axes non nuls utiles ;
        # GRBL accepte un jog avec X et Y simultanés.
        line = f"$J=G91 G21 X{dx:.3f} Y{dy:.3f} F{feed:.0f}"
        await self.send_line(line)

    async def jog_cancel(self) -> None:
        """Annule le jog en cours (octet temps réel 0x85)."""
        await self.send_realtime(RT_JOG_CANCEL)

    async def set_work_origin(self) -> None:
        """Définit l'origine de travail à la position courante (G10 L20 P1)."""
        await self.send_line("G10 L20 P1 X0 Y0")

    async def start_job(
        self,
        gcode: list[str],
        *,
        home_before: bool = True,
        frame_before: bool = False,
        frame_bbox: tuple[float, float, float, float] | None = None,
        frame_power: int = 5,
    ) -> None:
        """Lance un job EN TÂCHE DE FOND (cadrage optionnel puis ``run_job``).

        Retourne IMMÉDIATEMENT : la boucle WebSocket reste libre de traiter
        stop/estop/pause pendant toute l'exécution (sinon ces commandes ne sont
        jamais lues). Ignore la demande si un job est déjà en cours.
        """
        if self._job_task is not None and not self._job_task.done():
            self._emit({"type": "notice", "message": "Un job est déjà en cours."})
            return
        self._abort = False
        # Bilan remis à zéro dès le clic : un arrêt pendant le cadrage ne doit pas
        # hériter du bilan du job précédent.
        self.last_job = None

        async def _sequence() -> None:
            try:
                if frame_before and frame_bbox is not None:
                    await self.frame(frame_bbox, frame_power, 3000)
                    if self._abort:
                        return  # stoppé pendant le cadrage : on ne grave pas
                await self.run_job(gcode, home_before=home_before)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # un échec de job ne doit pas tuer le serveur
                with contextlib.suppress(Exception):
                    await self._halt_machine()
                self.progress.running = False
                self._emit_job()
                self._emit({"type": "error", "message": f"Job interrompu : {exc}"})

        self._job_task = asyncio.create_task(_sequence())

    async def run_job(self, gcode: list[str], *, home_before: bool) -> None:
        """Streame un job g-code complet en character-counting.

        Si ``home_before`` est vrai, lance d'abord ``$H``. Met à jour
        ``self.progress`` (line/total/percent/elapsed/eta) et émet des événements
        ``job`` régulièrement. À la fin, ``progress.running`` repasse à False.
        """
        self.last_job = None
        if home_before:
            homed_ok = await self.home()
            if not homed_ok or self._abort or self.status.state == MachineState.alarm:
                # Homing échoué OU arrêt demandé : on n'enchaîne pas sur le job.
                self.progress.running = False
                self._emit_job()
                return

        # Préparation de l'état de streaming et de la progression. (_abort n'est
        # PAS réarmé ici : un Stop reçu entre le clic et ce point doit gagner.)
        self._reset_streaming_state()
        if self._abort:
            self.progress = JobProgress()
            self._emit_job()
            return

        lines = [ln.strip() for ln in gcode if ln.strip()]
        total = len(lines)

        # Une ligne plus longue que le buffer RX ne partirait JAMAIS : le stream
        # resterait bloqué indéfiniment. Refus clair avant de commencer.
        for i, ln in enumerate(lines):
            if len(ln) + 1 > RX_BUFFER_SIZE - 1:
                self.progress = JobProgress()
                self._emit_job()
                self._emit({
                    "type": "error",
                    "message": f"Job refusé : la ligne {i + 1} est trop longue pour la machine.",
                })
                return

        self.progress = JobProgress(
            running=True,
            line=0,
            total=total,
            percent=0.0,
            elapsed_s=0.0,
            eta_s=0.0,
            state=self.status.state,
        )
        self._emit_job()

        if total == 0:
            self.progress.running = False
            self._emit_job()
            return

        start = time.monotonic()
        # Bilan provisoire : si le stream plante (liaison perdue…), l'historique
        # indique « interrompu » avec les lignes déjà faites, pas « non démarré ».
        self.last_job = {"lines_total": total, "lines_done": 0, "elapsed_s": 0.0, "completed": False}
        index = 0  # prochaine ligne à mettre en file
        last_acked = 0
        last_progress_t = start  # dernier nouvel acquittement reçu
        warned_stall = False
        errors_at_start = self._error_count
        self._last_status_t = max(self._last_status_t, start)

        # Boucle de streaming : on alimente la file tant qu'il reste des lignes,
        # et on observe les acquittements pour faire avancer la progression.
        while not self._abort and (index < total or self._inflight):
            # 1) Remplir la file d'envoi tant que le buffer RX a de la place.
            while index < total and not self._abort:
                line = lines[index]
                payload_len = len(line) + 1
                if self._bytes_in_flight + payload_len > RX_BUFFER_SIZE - 1:
                    break
                await self._send_queue.put(line)
                await self._pump_send_queue()
                index += 1

            if self._abort:
                break

            # 2) Attendre un acquittement pour libérer de la place / avancer.
            # (Sauf si une erreur machine est DÉJÀ arrivée pendant l'envoi : on
            # la traite tout de suite au lieu d'attendre l'ack suivant.)
            if self._error_count == errors_at_start:
                self._ack_event.clear()
                try:
                    await asyncio.wait_for(self._ack_event.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    # Pas d'ack : on continue à boucler (le polling maintient l'état).
                    pass

            if self._abort:
                break

            # 2a) ERREUR GRBL pendant le job : une commande a été REFUSÉE (mode
            # laser, déplacement, avance…). Continuer graverait au mauvais endroit
            # ou à la mauvaise puissance : on coupe tout et on explique.
            if self._error_count != errors_at_start:
                self._abort = True
                await self._halt_machine()
                self._emit({
                    "type": "error",
                    "message": (
                        f"Gravure stoppée : la machine a refusé une commande "
                        f"({self._last_error}) vers la ligne {min(self._acked, total)}/{total}. "
                        "Laser coupé par sécurité. Refais le homing avant de relancer."
                    ),
                })
                break

            # 2c) Liaison morte : plus AUCUN rapport d'état (WiFi coupé, socket
            # à moitié ouverte). On ne peut plus rien garantir : arrêt + alerte.
            if time.monotonic() - self._last_status_t > _LINK_LOST_S:
                self._abort = True
                with contextlib.suppress(Exception):
                    await self._halt_machine()
                self._emit({
                    "type": "error",
                    "message": (
                        f"Plus aucune nouvelle de la machine depuis {_LINK_LOST_S:.0f} s "
                        "(liaison WiFi perdue ?). Job interrompu. Si le laser est encore "
                        "allumé, coupe son alimentation."
                    ),
                })
                break

            # 2b) ALARME machine pendant le stream (soft/hard limit, fin de course,
            # porte…) : grblHAL cesse d'émettre des 'ok', le stream se figerait
            # indéfiniment. On STOPPE net et on explique (au lieu de « bloqué »).
            if self.status.state == MachineState.alarm:
                self._abort = True
                self._emit({
                    "type": "error",
                    "message": (
                        "Gravure stoppée : la machine est passée en ALARME. "
                        "Cause fréquente : dépassement de course / soft-limit (le tracé "
                        "sort de la zone atteignable), fin de course déclenchée, ou porte "
                        "ouverte. Vérifie la position de départ et les courses $130/$131, "
                        "puis relance. (Déverrouille avec $X si besoin.)"
                    ),
                })
                # L'alarme a vidé le buffer machine : les lignes en vol ne seront
                # jamais acquittées. On repart d'un état propre (sinon les acks
                # suivants, ex. $X, seraient attribués à de vieilles lignes).
                self._reset_streaming_state()
                self.status.homed = False
                break

            # 3) Mise à jour de la progression depuis le nombre d'acquittements.
            if self._acked != last_acked:
                last_acked = self._acked
                last_progress_t = time.monotonic()
                warned_stall = False
                done = min(self._acked, total)
                elapsed = time.monotonic() - start
                rate = done / elapsed if elapsed > 0 else 0.0  # lignes / s
                remaining = total - done
                eta = remaining / rate if rate > 0 else 0.0
                self.progress.line = done
                self.last_job["lines_done"] = done
                self.last_job["elapsed_s"] = round(time.monotonic() - start, 1)
                self.progress.total = total
                self.progress.percent = (done / total) * 100.0 if total else 0.0
                self.progress.elapsed_s = elapsed
                self.progress.eta_s = eta
                self.progress.state = self.status.state
                self._emit_job()
            else:
                # Aucun 'ok' reçu. Après ~20 s sans progrès (hors pause volontaire),
                # on prévient UNE fois (liaison WiFi ? machine bloquée ?).
                if self.status.state == MachineState.hold:
                    last_progress_t = time.monotonic()
                elif time.monotonic() - last_progress_t >= 20.0 and not warned_stall:
                    warned_stall = True
                    self._emit({
                        "type": "notice",
                        "message": (
                            f"Aucune réponse de la machine depuis ~20 s (ligne {last_acked}/"
                            f"{total}). Vérifie la liaison WiFi et l'état machine ; "
                            "appuie sur Stop si nécessaire."
                        ),
                    })

        # Fin de job : drainer le reste si non interrompu.
        if not self._abort:
            await self._drain_inflight()
            done = min(self._acked, total)
            elapsed = time.monotonic() - start
            self.progress.line = done
            self.progress.percent = (done / total) * 100.0 if total else 0.0
            self.progress.elapsed_s = elapsed
            self.progress.eta_s = 0.0

        done_final = self.progress.line
        self.last_job = {
            "lines_total": total,
            "lines_done": done_final,
            "elapsed_s": round(time.monotonic() - start, 1),
            "completed": (not self._abort) and done_final >= total,
        }
        self.progress.running = False
        self.progress.state = self.status.state
        self._emit_job()

    async def pause(self) -> None:
        """Met le job en pause (feed hold temps réel ``!``)."""
        await self.send_realtime(RT_HOLD)

    async def resume(self) -> None:
        """Reprend après une pause (cycle start temps réel ``~``)."""
        await self.send_realtime(RT_RESUME)

    async def stop(self) -> None:
        """Arrête le job : feed hold, soft-reset, vide la file, déverrouille."""
        self._abort = True
        # Réveille run_job pour qu'il sorte de sa boucle d'attente.
        self._ack_event.set()

        # Purge locale + feed hold + soft-reset (laser coupé), sans qu'aucune
        # ligne en attente ne puisse repartir entre-temps. Homing à refaire.
        await self._halt_machine()
        self.progress.running = False
        self._emit_job()

        # Déverrouille (le soft-reset peut laisser GRBL en Alarm).
        await self.unlock()

    async def estop(self) -> None:
        """Arrêt d'urgence : soft-reset 0x18 IMMÉDIAT, passage en Alarm.

        Le soft-reset coupe immédiatement la sortie laser (M5 inutile et de
        toute façon impossible pendant le reset). La machine passe en Alarm et
        nécessitera un ``$X`` (unlock) ou ``$H`` (homing) pour repartir.
        """
        self._abort = True
        self._ack_event.set()

        # Purge locale AVANT d'écrire (plus rien ne part), puis reset immédiat.
        self._halting += 1
        try:
            self._reset_streaming_state()
            try:
                await self.send_realtime(RT_RESET)
            except (ConnectionError, OSError):
                self._last_status_t = 0.0  # liaison morte : on le dira à l'utilisateur
            self._reset_streaming_state()
        finally:
            self._halting -= 1
        link_dead = time.monotonic() - self._last_status_t > 2.0
        self.progress.running = False
        self.status.state = MachineState.alarm
        self.status.homed = False
        self._emit({
            "type": "alarm",
            "code": 0,
            "message": (
                "Arrêt d'urgence envoyé, mais la machine NE RÉPOND PLUS : il n'est pas "
                "sûr qu'elle l'ait reçu. Coupe l'alimentation du laser."
                if link_dead
                else "Arrêt d'urgence : machine stoppée (soft-reset)."
            ),
        })
        self._emit_state()
        self._emit_job()

    async def park(self, x: float, y: float, feed: int = 3000) -> bool:
        """Gare la tête en (x, y) (coordonnées de travail) avant une photo caméra.

        Ne fait rien (renvoie False) si la machine n'est pas connectée, pas
        référencée ($H), occupée ou en job : on ne déplace jamais une tête dont
        la position est inconnue.
        """
        if (
            self.status.state != MachineState.idle
            or not self.status.homed
            or self.progress.running
            or self.busy()
        ):
            return False
        await self.send_line("G90")
        await self.send_line(f"G1 X{x:.3f} Y{y:.3f} F{int(feed)}")
        await self._drain_inflight(timeout=30.0)
        await asyncio.sleep(0.3)
        await self._wait_idle(timeout=30.0)
        return self.status.state == MachineState.idle

    async def frame(
        self, bbox: tuple[float, float, float, float], power: int, feed: int
    ) -> None:
        """Trace le rectangle de cadrage ``bbox`` à basse puissance.

        ``bbox`` = (x0, y0, x1, y1) en mm. Parcourt le contour pour permettre
        à l'utilisateur d'aligner la pièce avant la gravure. Utilise M4
        (puissance dynamique) et coupe le laser (M5) en fin de tracé.
        """
        # _abort est réarmé par start_job / start_action au clic : on ne le
        # remet PAS à False ici (un Stop arrivé entre-temps doit être respecté).
        if self._abort:
            return

        x0, y0, x1, y1 = bbox
        s = max(0, min(1000, int(round(power / 100.0 * 1000))))
        f = int(feed)

        lines = [
            "G21",
            "G90",
            "M4 S0",
            f"G0 X{x0:.3f} Y{y0:.3f}",
            f"G1 X{x1:.3f} Y{y0:.3f} F{f} S{s}",
            f"G1 X{x1:.3f} Y{y1:.3f} F{f} S{s}",
            f"G1 X{x0:.3f} Y{y1:.3f} F{f} S{s}",
            f"G1 X{x0:.3f} Y{y0:.3f} F{f} S{s}",
            "M5 S0",
        ]
        for line in lines:
            if self._abort:
                return  # stoppé pendant le cadrage : on n'envoie plus rien
            await self.send_line(line)
        await self._drain_inflight()
        # 'ok' = ligne planifiée, pas exécutée : on attend la FIN du mouvement
        # (sinon un $H enchaîné juste après serait refusé : error:8).
        await asyncio.sleep(0.3)
        await self._wait_idle()
