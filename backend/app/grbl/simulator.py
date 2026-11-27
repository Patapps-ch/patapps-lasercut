"""Simulateur GRBL 1.1 : serveur TCP asyncio imitant le firmware du Pixi.

Source de vérité : §9 du contrat ARCHITECTURE.md.

But : permettre un test de streaming complet (connexion, homing, exécution d'un
petit job acquitté à 100 %, pause/reprise/stop, jog) sans matériel réel. Le
comportement reproduit fidèlement ce que la couche ``protocol`` et le
``GrblController`` attendent de GRBL 1.1 :

  - message de bienvenue à la connexion ``Grbl 1.1f ['$' for help]`` ;
  - ``ok`` en réponse à chaque ligne de commande ;
  - ``$H`` (homing : état Home -> Idle, MPos remis à zéro) ;
  - ``$X`` (déverrouillage), ``$$`` (réglages dont ``$32=1`` et ``$30=1000``) ;
  - ``$J=`` et ``G0/G1`` (mise à jour de la position modale) ;
  - octets temps réel : ``?`` (status report), ``!`` (hold), ``~`` (reprise),
    ``0x18`` (soft-reset -> re-welcome), ``0x85`` (annulation de jog).

Le code est volontairement autonome (il ne dépend pas de ``protocol``) pour
servir de référence stable dans les tests.
"""

from __future__ import annotations

import asyncio
import re

# --------------------------------------------------------------------------- #
# Constantes & réglages simulés                                                #
# --------------------------------------------------------------------------- #

# Message de bienvenue émis à la connexion et après un soft-reset.
_WELCOME = "Grbl 1.1f ['$' for help]"

# Réponse à ``$$`` : un sous-ensemble réaliste des réglages GRBL, incluant
# impérativement ``$32=1`` (mode laser) et ``$30=1000`` (S max).
_SETTINGS: tuple[tuple[int, str], ...] = (
    (0, "10"),       # pas/step pulse (µs)
    (1, "25"),       # délai d'inactivité (ms)
    (10, "1"),       # masque du status report
    (20, "0"),       # soft limits
    (21, "0"),       # hard limits
    (22, "1"),       # homing activé
    (30, "1000"),    # S max (puissance pleine) : REQUIS par le contrat
    (31, "0"),       # S min
    (32, "1"),       # mode laser : REQUIS par le contrat
    (100, "80.000"), # pas/mm X
    (101, "80.000"), # pas/mm Y
    (110, "6000.000"),  # vitesse max X (mm/min)
    (111, "6000.000"),  # vitesse max Y (mm/min)
    (120, "1000.000"),  # accélération X
    (121, "1000.000"),  # accélération Y
    (130, "100.000"),   # course max X (mm)
    (131, "100.000"),   # course max Y (mm)
)

# Octets de commande temps réel (identiques à ceux de ``protocol``).
_RT_STATUS = 0x3F       # '?'
_RT_RESUME = 0x7E       # '~'
_RT_HOLD = 0x21         # '!'
_RT_RESET = 0x18        # Ctrl-X (soft-reset)
_RT_JOG_CANCEL = 0x85   # annulation de jog

# Latences simulées (secondes) pour un minimum de réalisme sans ralentir les tests.
_HOME_DELAY_S = 0.05    # durée d'un cycle de homing
_MOVE_DELAY_S = 0.005   # latence par mouvement (G0/G1/$J=)

# Extraction des coordonnées d'un mot d'axe dans une ligne G-code / jog.
_AXIS_RE = re.compile(r"(?P<axis>[XYZ])\s*(?P<val>-?\d+(?:\.\d+)?)", re.IGNORECASE)
# Extraction d'une valeur de broche (S) : utilisée pour refléter la puissance.
_S_RE = re.compile(r"(?<![A-Za-z])S\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
# Extraction d'une avance (F).
_F_RE = re.compile(r"(?<![A-Za-z])F\s*(\d+(?:\.\d+)?)", re.IGNORECASE)


class GrblSimulator:
    """Serveur TCP asyncio qui imite un contrôleur GRBL 1.1.

    Une instance pilote un serveur écoutant sur ``host:port``. Chaque connexion
    cliente partage le même état machine simulé (position, état, broche), ce qui
    est suffisant pour les tests à connexion unique attendus par le contrat.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        # port=0 -> le système attribue un port libre, lu après ``start()``.
        self._host = host
        self._port = port
        self._server: asyncio.AbstractServer | None = None
        self._clients: set[asyncio.StreamWriter] = set()

        # --- état machine simulé ---
        self._state = "Idle"        # Idle | Run | Hold | Home | Jog | Alarm
        self._pos = [0.0, 0.0, 0.0]  # position machine modale (X, Y, Z)
        self._feed = 0.0             # avance courante reflétée dans FS
        self._spindle = 0.0          # broche/laser courant (S) reflété dans FS
        self._held = False           # vrai entre un '!' et le '~' suivant

    # ------------------------------------------------------------------ #
    # Cycle de vie                                                       #
    # ------------------------------------------------------------------ #
    async def start(self) -> int:
        """Démarre le serveur TCP et retourne le port effectif d'écoute."""
        self._server = await asyncio.start_server(
            self._handle_client, self._host, self._port
        )
        # Récupère le port réellement attribué (utile quand port=0).
        sockets = self._server.sockets or ()
        if sockets:
            self._port = sockets[0].getsockname()[1]
        return self._port

    async def stop(self) -> None:
        """Arrête le serveur et ferme proprement toutes les connexions."""
        # Ferme les connexions clientes en cours.
        for writer in list(self._clients):
            try:
                writer.close()
            except Exception:
                pass
        self._clients.clear()

        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass
            self._server = None

    @property
    def port(self) -> int:
        """Port d'écoute effectif (valide après ``start()``)."""
        return self._port

    # ------------------------------------------------------------------ #
    # Gestion d'une connexion cliente                                    #
    # ------------------------------------------------------------------ #
    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Boucle de service d'un client : welcome puis traitement du flux."""
        self._clients.add(writer)
        # Réinitialise l'état à l'accueil d'un nouveau client (machine fraîche).
        self._reset_state()
        await self._send(writer, _WELCOME)

        buffer = bytearray()
        try:
            while True:
                chunk = await reader.read(256)
                if not chunk:
                    break  # client déconnecté

                for byte in chunk:
                    # Les octets temps réel sont interceptés où qu'ils tombent
                    # dans le flux (ils ne terminent pas une ligne).
                    if byte in (_RT_STATUS, _RT_RESUME, _RT_HOLD,
                                _RT_RESET, _RT_JOG_CANCEL):
                        await self._handle_realtime(byte, writer)
                        continue

                    if byte in (0x0A, 0x0D):  # '\n' ou '\r' -> fin de ligne
                        if buffer:
                            line = buffer.decode("ascii", errors="replace")
                            buffer.clear()
                            await self._handle_line(line.strip(), writer)
                        # Octet de séparation isolé : ignoré (gère \r\n).
                        continue

                    buffer.append(byte)
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self._clients.discard(writer)
            try:
                writer.close()
            except Exception:
                pass

    # ------------------------------------------------------------------ #
    # Helpers d'émission                                                 #
    # ------------------------------------------------------------------ #
    async def _send(self, writer: asyncio.StreamWriter, line: str) -> None:
        """Envoie une ligne suivie de ``\\r\\n`` (terminaison GRBL classique)."""
        try:
            writer.write((line + "\r\n").encode("ascii"))
            await writer.drain()
        except (ConnectionError, RuntimeError):
            # Connexion fermée pendant l'écriture : on abandonne silencieusement.
            self._clients.discard(writer)

    def _reset_state(self) -> None:
        """Remet l'état machine à un démarrage propre (équiv. mise sous tension)."""
        self._state = "Idle"
        self._pos = [0.0, 0.0, 0.0]
        self._feed = 0.0
        self._spindle = 0.0
        self._held = False

    def _status_report(self) -> str:
        """Construit la chaîne ``<State|MPos:x,y,z|FS:f,s>`` de l'état courant."""
        mpos = "{:.3f},{:.3f},{:.3f}".format(*self._pos)
        fs = "{:g},{:g}".format(self._feed, self._spindle)
        return f"<{self._state}|MPos:{mpos}|FS:{fs}>"

    # ------------------------------------------------------------------ #
    # Traitement des octets temps réel                                   #
    # ------------------------------------------------------------------ #
    async def _handle_realtime(self, byte: int, writer: asyncio.StreamWriter) -> None:
        """Traite un octet de commande temps réel (hors file character-counting)."""
        if byte == _RT_STATUS:  # '?'
            await self._send(writer, self._status_report())
            return

        if byte == _RT_HOLD:  # '!'
            self._held = True
            self._feed = 0.0
            self._state = "Hold"
            return

        if byte == _RT_RESUME:  # '~'
            self._held = False
            # Reprise : on revient au repos (le job simulé n'a pas de file résiduelle).
            self._state = "Idle"
            return

        if byte == _RT_RESET:  # 0x18 : soft-reset -> re-welcome
            self._reset_state()
            await self._send(writer, _WELCOME)
            return

        if byte == _RT_JOG_CANCEL:  # 0x85 : annule le jog en cours
            if self._state == "Jog":
                self._state = "Idle"
            self._feed = 0.0
            return

    # ------------------------------------------------------------------ #
    # Traitement d'une ligne de commande                                 #
    # ------------------------------------------------------------------ #
    async def _handle_line(self, line: str, writer: asyncio.StreamWriter) -> None:
        """Traite une ligne complète et émet la (les) réponse(s) appropriée(s)."""
        if not line:
            # GRBL acquitte même une ligne vide.
            await self._send(writer, "ok")
            return

        upper = line.upper()

        # --- Homing : $H ---------------------------------------------------
        if upper == "$H":
            self._state = "Home"
            await asyncio.sleep(_HOME_DELAY_S)  # délai court du cycle de homing
            self._pos = [0.0, 0.0, 0.0]
            self._feed = 0.0
            self._spindle = 0.0
            self._state = "Idle"
            await self._send(writer, "ok")
            return

        # --- Déverrouillage : $X ------------------------------------------
        if upper == "$X":
            if self._state == "Alarm":
                self._state = "Idle"
            await self._send(writer, "[MSG:Caution: Unlocked]")
            await self._send(writer, "ok")
            return

        # --- Lecture des réglages : $$ ------------------------------------
        if line == "$$":
            for key, value in _SETTINGS:
                await self._send(writer, f"${key}={value}")
            await self._send(writer, "ok")
            return

        # --- Jog : $J=... --------------------------------------------------
        if upper.startswith("$J="):
            await self._apply_motion(line, writer, jog=True)
            await self._send(writer, "ok")
            return

        # --- Mouvements G0 / G1 -------------------------------------------
        if upper.startswith("G0") or upper.startswith("G1"):
            await self._apply_motion(line, writer, jog=False)
            await self._send(writer, "ok")
            return

        # --- Toute autre commande (Gxx / Mxx / Sxx / $ ...) ---------------
        # On reflète tout de même une éventuelle valeur S (puissance) pour le
        # status report, sans changer la position.
        s_match = _S_RE.search(line)
        if s_match:
            self._spindle = float(s_match.group(1))
        await self._send(writer, "ok")

    async def _apply_motion(
        self, line: str, writer: asyncio.StreamWriter, *, jog: bool
    ) -> None:
        """Met à jour la position modale d'après les mots d'axe de la ligne.

        ``jog=True`` traite une ligne ``$J=`` ; le contrat impose le mode G91
        (relatif) pour le jog, donc les valeurs d'axe sont ajoutées. Pour les
        mouvements ``G0/G1`` du job, on suppose l'absolu (G90, trame du job) et
        on remplace la coordonnée.
        """
        relative = jog
        if "G91" in line.upper():
            relative = True
        elif "G90" in line.upper():
            relative = False

        for match in _AXIS_RE.finditer(line):
            axis = match.group("axis").upper()
            val = float(match.group("val"))
            idx = {"X": 0, "Y": 1, "Z": 2}[axis]
            if relative:
                self._pos[idx] += val
            else:
                self._pos[idx] = val

        # Reflète l'avance et la puissance demandées.
        f_match = _F_RE.search(line)
        if f_match:
            self._feed = float(f_match.group(1))
        s_match = _S_RE.search(line)
        if s_match:
            self._spindle = float(s_match.group(1))

        # État transitoire pendant le déplacement (sauf si on est en Hold).
        if not self._held:
            self._state = "Jog" if jog else "Run"

        await asyncio.sleep(_MOVE_DELAY_S)  # petite latence de mouvement

        # Retour au repos une fois le mouvement « terminé », hors Hold.
        if not self._held:
            self._state = "Idle"
            self._feed = 0.0
