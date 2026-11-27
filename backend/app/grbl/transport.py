"""Couche transport (§3 du contrat ARCHITECTURE.md).

Abstraction de la liaison vers la machine GRBL :
  - :class:`TcpTransport` : GRBL brut sur TCP (WiFi du Pixi, port 23) via
    ``asyncio.open_connection``.
  - :class:`SerialTransport` : série USB via ``pyserial-asyncio`` (importé
    paresseusement pour que l'absence du module ne casse pas le mode TCP).

``write`` envoie des octets bruts (le controller ajoute déjà les ``\\n``).
``read_lines`` bufferise les fragments jusqu'au séparateur ``\\r\\n`` ou ``\\n``
et yield des lignes sans séparateur ; les status realtime ``<...>`` arrivent
aussi comme des lignes. Sur déconnexion, l'itérateur se termine proprement.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator


class Transport(ABC):
    """Interface commune des liaisons vers la machine GRBL."""

    @property
    @abstractmethod
    def is_connected(self) -> bool:
        """Vrai si la liaison est ouverte."""
        ...

    @abstractmethod
    async def connect(self) -> None:
        """Ouvre la liaison. Lève ``ConnectionError`` en cas d'échec."""
        ...

    @abstractmethod
    async def disconnect(self) -> None:
        """Ferme la liaison proprement (idempotent)."""
        ...

    @abstractmethod
    async def write(self, data: bytes) -> None:
        """Envoie des octets bruts vers la machine."""
        ...

    @abstractmethod
    def read_lines(self) -> AsyncIterator[str]:
        """Itère sur les lignes reçues, séparateur ``\\r\\n`` ou ``\\n`` retiré.

        Les réponses temps réel de GRBL (status ``<...>``) arrivent aussi comme
        des lignes. L'itérateur se termine proprement à la déconnexion.
        """
        ...


def _split_lines(buffer: bytes) -> tuple[list[str], bytes]:
    """Découpe ``buffer`` en lignes complètes + reste partiel.

    Sépare sur ``\\n`` puis retire un éventuel ``\\r`` final (gère ``\\r\\n`` et
    ``\\n``). Renvoie ``(lignes_décodées, reste)`` ; le reste est le fragment
    après le dernier séparateur (chaîne d'octets sans ``\\n``).
    """
    lines: list[str] = []
    while True:
        idx = buffer.find(b"\n")
        if idx < 0:
            break
        chunk = buffer[:idx]
        if chunk.endswith(b"\r"):
            chunk = chunk[:-1]
        # Décodage tolérant : le flux GRBL est de l'ASCII, mais on ne casse pas
        # sur un octet parasite.
        lines.append(chunk.decode("ascii", errors="replace"))
        buffer = buffer[idx + 1 :]
    return lines, buffer


class TcpTransport(Transport):
    """Liaison GRBL brut sur TCP (``asyncio.open_connection``).

    Le flux est du GRBL brut : pas de négociation telnet, on lit/écrit les
    octets tels quels.
    """

    def __init__(self, host: str, port: int, timeout: float = 5.0) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    @property
    def is_connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def connect(self) -> None:
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self._host, self._port),
                timeout=self._timeout,
            )
        except (OSError, asyncio.TimeoutError) as exc:
            self._reader = None
            self._writer = None
            raise ConnectionError(
                f"Connexion TCP impossible vers {self._host}:{self._port} ({exc})"
            ) from exc

    async def disconnect(self) -> None:
        writer = self._writer
        self._reader = None
        self._writer = None
        if writer is not None:
            try:
                writer.close()
                await writer.wait_closed()
            except (OSError, ConnectionError):
                # La socket est déjà tombée : on ignore.
                pass

    async def write(self, data: bytes) -> None:
        writer = self._writer
        if writer is None or writer.is_closing():
            raise ConnectionError("Transport TCP non connecté")
        try:
            writer.write(data)
            await writer.drain()
        except (OSError, ConnectionError) as exc:
            raise ConnectionError(f"Écriture TCP échouée ({exc})") from exc

    async def read_lines(self) -> AsyncIterator[str]:
        reader = self._reader
        if reader is None:
            return
        buffer = b""
        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    # EOF : pair fermé. On termine proprement l'itérateur.
                    break
                buffer += data
                lines, buffer = _split_lines(buffer)
                for line in lines:
                    yield line
        except (OSError, ConnectionError, asyncio.IncompleteReadError):
            # Déconnexion réseau : on termine proprement.
            return


class SerialTransport(Transport):
    """Liaison série USB via ``pyserial-asyncio``.

    Le module ``serial_asyncio`` est importé paresseusement (dans ``connect``)
    afin que son absence ne casse pas le mode TCP.
    """

    def __init__(self, device: str, baud: int = 115200) -> None:
        self._device = device
        self._baud = baud
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    @property
    def is_connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def connect(self) -> None:
        try:
            import serial_asyncio  # import paresseux (pyserial-asyncio)
        except ImportError as exc:
            raise ConnectionError(
                "Module 'pyserial-asyncio' absent : liaison série indisponible"
            ) from exc

        try:
            self._reader, self._writer = await serial_asyncio.open_serial_connection(
                url=self._device, baudrate=self._baud
            )
        except (OSError, ValueError) as exc:
            self._reader = None
            self._writer = None
            raise ConnectionError(
                f"Ouverture du port série {self._device} impossible ({exc})"
            ) from exc

    async def disconnect(self) -> None:
        writer = self._writer
        self._reader = None
        self._writer = None
        if writer is not None:
            try:
                writer.close()
                await writer.wait_closed()
            except (OSError, ConnectionError):
                pass

    async def write(self, data: bytes) -> None:
        writer = self._writer
        if writer is None or writer.is_closing():
            raise ConnectionError("Transport série non connecté")
        try:
            writer.write(data)
            await writer.drain()
        except (OSError, ConnectionError) as exc:
            raise ConnectionError(f"Écriture série échouée ({exc})") from exc

    async def read_lines(self) -> AsyncIterator[str]:
        reader = self._reader
        if reader is None:
            return
        buffer = b""
        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    break
                buffer += data
                lines, buffer = _split_lines(buffer)
                for line in lines:
                    yield line
        except (OSError, ConnectionError, asyncio.IncompleteReadError):
            return
