"""Détection automatique sur le réseau local : graveuse grbl et caméra IP Webcam.

On balaie le /24 de chaque carte réseau privée du PC (ex. 192.168.1.1-254),
en parallèle et avec des délais courts (quelques secondes au total).

* Graveuse : port TCP 23 ouvert ET réponse grbl (bannière « Grbl » ou rapport
  d'état « <Idle|... ») à la requête d'état ``?`` (inoffensive, ne bouge rien).
* Caméra : port 8080 qui répond à ``/status.json`` comme l'appli IP Webcam.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket

import httpx

_CONCURRENCY = 128


def local_subnets() -> list[ipaddress.IPv4Network]:
    """Les /24 privés du PC (hors boucle locale, liens locaux et VPN 100.64/10)."""
    addrs: set[str] = set()
    try:
        addrs.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    try:  # adresse de la route par défaut (aucun paquet envoyé en UDP connect)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            addrs.add(s.getsockname()[0])
    except OSError:
        pass
    nets: list[ipaddress.IPv4Network] = []
    for a in sorted(addrs):
        try:
            ip = ipaddress.IPv4Address(a)
        except ValueError:
            continue
        if not ip.is_private or ip.is_loopback or ip.is_link_local or ip in ipaddress.IPv4Network("100.64.0.0/10"):
            continue
        net = ipaddress.IPv4Network(f"{a}/24", strict=False)
        if net not in nets:
            nets.append(net)
    return nets


async def probe_grbl(host: str, port: int = 23, timeout: float = 0.6) -> bool:
    """Vrai si ``host:port`` parle grbl."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    try:
        writer.write(b"?")
        await writer.drain()
        buf = b""
        loop = asyncio.get_running_loop()
        end = loop.time() + 1.5
        while loop.time() < end:
            try:
                chunk = await asyncio.wait_for(reader.read(256), max(0.05, end - loop.time()))
            except asyncio.TimeoutError:
                break
            if not chunk:
                break
            buf += chunk
            if (b"<" in buf and b"|" in buf) or b"grbl" in buf.lower():
                return True
        return False
    except OSError:
        return False
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


async def probe_ipwebcam(client: httpx.AsyncClient, host: str, port: int = 8080) -> bool:
    try:
        r = await client.get(f"http://{host}:{port}/status.json")
        return r.status_code == 200 and "curvals" in r.text
    except (httpx.HTTPError, OSError):
        return False


async def _port_open(host: str, port: int, timeout: float) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    w.close()
    return True


async def discover(
    *,
    hosts: list[str] | None = None,
    laser_port: int = 23,
    camera_port: int = 8080,
    skip_laser_hosts: set[str] | None = None,
    lasers_wanted: bool = True,
    cameras_wanted: bool = True,
) -> dict[str, list[dict]]:
    """Cherche graveuses et caméras. ``hosts`` par défaut = tous les /24 locaux."""
    if hosts is None:
        hosts = [str(h) for net in local_subnets() for h in net.hosts()]
    skip = skip_laser_hosts or set()
    sem = asyncio.Semaphore(_CONCURRENCY)
    lasers: list[dict] = []
    cameras: list[dict] = []

    async with httpx.AsyncClient(timeout=1.5) as client:

        async def one(host: str) -> None:
            async with sem:
                if lasers_wanted and host not in skip and await _port_open(host, laser_port, 0.5):
                    if await probe_grbl(host, laser_port):
                        lasers.append({"host": host, "port": laser_port})
                if cameras_wanted and await _port_open(host, camera_port, 0.5) and await probe_ipwebcam(client, host, camera_port):
                    cameras.append({"host": host, "url": f"http://{host}:{camera_port}/shot.jpg"})

        await asyncio.gather(*(one(h) for h in hosts))

    lasers.sort(key=lambda d: ipaddress.IPv4Address(d["host"]))
    cameras.sort(key=lambda d: ipaddress.IPv4Address(d["host"]))
    return {"lasers": lasers, "cameras": cameras}


__all__ = ["discover", "local_subnets", "probe_grbl", "probe_ipwebcam"]
