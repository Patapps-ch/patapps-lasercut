"""Caméra de placement : photo du plateau vue de dessus, redressée en mm.

Source = une adresse HTTP qui renvoie une image JPEG (ex. appli Android
« IP Webcam » : ``http://<ip>:8080/shot.jpg``). Si la source ressemble à IP
Webcam, la lampe du téléphone est allumée le temps de la photo.

Calibration : on grave 4 petites croix à des positions connues du plateau,
l'utilisateur clique dessus sur la photo brute ; on en déduit une homographie
(photo -> plateau) qui sert ensuite à redresser chaque photo en vue de dessus
à l'échelle exacte du plateau.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import numpy as np
from PIL import Image
from pydantic import BaseModel, Field

from .models import LaserMode
from .storage import atomic_write_text

log = logging.getLogger(__name__)

_FILE = "camera.json"
_MAX_BYTES = 20 * 1024 * 1024
PX_PER_MM = 5.0  # résolution de la photo redressée


class CameraConfig(BaseModel):
    """Réglages caméra mémorisés sur disque."""

    url: str = ""  # adresse d'une photo JPEG (ex. http://192.168.1.50:8080/shot.jpg)
    torch: bool = True  # allumer la lampe du téléphone pendant la photo (IP Webcam)
    torch_delay_s: float = Field(default=1.2, ge=0.0, le=10.0)
    # Calibration : 4 points cliqués sur la photo brute (px), dans l'ordre des croix.
    image_points: list[tuple[float, float]] | None = None
    image_size: tuple[int, int] | None = None  # taille de la photo brute calibrée


def cross_positions(bed_mm: float) -> list[tuple[float, float]]:
    """Positions (mm) des 4 croix de calibration : bas-gauche, bas-droit, haut-droit, haut-gauche."""
    lo, hi = bed_mm * 0.1, bed_mm * 0.9
    return [(lo, lo), (hi, lo), (hi, hi), (lo, hi)]


# --------------------------------------------------------------------------- #
# Stockage                                                                     #
# --------------------------------------------------------------------------- #
def load_camera(data_dir: Path | None) -> CameraConfig:
    if data_dir is None:
        return CameraConfig()
    path = Path(data_dir) / _FILE
    try:
        return CameraConfig.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return CameraConfig()
    except Exception:  # fichier abîmé : on repart des valeurs par défaut
        log.warning("camera.json illisible, réglages caméra par défaut")
        return CameraConfig()


def save_camera(data_dir: Path | None, cfg: CameraConfig) -> None:
    if data_dir is not None:
        atomic_write_text(Path(data_dir) / _FILE, cfg.model_dump_json(indent=2))


# --------------------------------------------------------------------------- #
# Prise de vue                                                                 #
# --------------------------------------------------------------------------- #
def check_url(url: str) -> str:
    url = (url or "").strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Adresse caméra invalide (attendu : http://IP:port/shot.jpg)")
    return url


def _ipwebcam_base(url: str) -> str | None:
    """Racine IP Webcam (http://ip:port) si l'adresse en a la forme, sinon None."""
    parts = urlsplit(url)
    if parts.path.rstrip("/") in ("/shot.jpg", "/photo.jpg", "/photoaf.jpg"):
        return f"{parts.scheme}://{parts.netloc}"
    return None


async def capture(cfg: CameraConfig, *, timeout: float = 8.0) -> bytes:
    """Récupère une photo JPEG/PNG depuis la source (lampe allumée si demandé)."""
    url = check_url(cfg.url)
    base = _ipwebcam_base(url) if cfg.torch else None
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        try:
            if base:
                try:
                    await client.get(f"{base}/enabletorch")
                    await asyncio.sleep(cfg.torch_delay_s)
                except httpx.HTTPError:
                    base = None  # pas de lampe : on prend la photo quand même
            try:
                resp = await client.get(url)
            except httpx.HTTPError as exc:
                raise ValueError(f"La caméra ne répond pas ({url})") from exc
        finally:
            if base:
                try:
                    await client.get(f"{base}/disabletorch")
                except httpx.HTTPError:
                    pass
    if resp.status_code != 200:
        raise ValueError(f"La caméra a répondu {resp.status_code}")
    data = resp.content
    if len(data) > _MAX_BYTES:
        raise ValueError("Photo trop lourde")
    try:
        Image.open(io.BytesIO(data)).verify()
    except Exception as exc:
        raise ValueError("La caméra n'a pas renvoyé une image") from exc
    return data


# --------------------------------------------------------------------------- #
# Redressement                                                                 #
# --------------------------------------------------------------------------- #
def homography(src: list[tuple[float, float]], dst: list[tuple[float, float]]) -> np.ndarray:
    """Matrice 3x3 H telle que dst ~ H . src (4 correspondances exactement)."""
    if len(src) != 4 or len(dst) != 4:
        raise ValueError("Il faut exactement 4 points")
    a, b = [], []
    for (x, y), (u, v) in zip(src, dst, strict=True):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b += [u, v]
    try:
        h = np.linalg.solve(np.array(a, float), np.array(b, float))
    except np.linalg.LinAlgError as exc:
        raise ValueError("Points de calibration alignés ou confondus") from exc
    return np.append(h, 1.0).reshape(3, 3)


def rectify(data: bytes, cfg: CameraConfig, bed_mm: float) -> bytes:
    """Photo brute -> vue de dessus du plateau (JPEG, bed_mm x bed_mm, y vers le haut)."""
    if not cfg.image_points or len(cfg.image_points) != 4:
        raise ValueError("Caméra non calibrée")
    img = Image.open(io.BytesIO(data)).convert("RGB")
    pts = list(cfg.image_points)
    if cfg.image_size and tuple(cfg.image_size) != img.size:
        # Résolution changée depuis la calibration : on remet les points à l'échelle.
        sx = img.size[0] / cfg.image_size[0]
        sy = img.size[1] / cfg.image_size[1]
        pts = [(x * sx, y * sy) for x, y in pts]
    size = int(round(bed_mm * PX_PER_MM))
    # Coordonnées de sortie (px) des croix : x à droite, y image vers le bas.
    out = [(x * PX_PER_MM, (bed_mm - y) * PX_PER_MM) for x, y in cross_positions(bed_mm)]
    h = homography(out, pts)  # sortie -> photo (ce qu'attend PIL)
    coeffs = (h / h[2, 2]).flatten()[:8].tolist()
    warped = img.transform((size, size), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    warped.save(buf, "JPEG", quality=88)
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# Croix de calibration                                                         #
# --------------------------------------------------------------------------- #
def build_calib_crosses(bed_mm: float, *, power: int, speed: int, s_max: int, arm_mm: float = 4.0) -> list[str]:
    """G-code : 4 croix fines aux positions de ``cross_positions`` (M3 constant)."""
    from .engine.gcode_builder import fmt_move, footer, header

    s_val = int(round(max(1, min(100, power)) / 100.0 * s_max))
    lines = header(laser_mode=LaserMode.constant)
    for cx, cy in cross_positions(bed_mm):
        for (x0, y0), (x1, y1) in (((cx - arm_mm, cy), (cx + arm_mm, cy)), ((cx, cy - arm_mm), (cx, cy + arm_mm))):
            lines.append("M3 S0")
            lines.append(fmt_move("0", x=x0, y=y0))
            lines.append(fmt_move("1", x=x1, y=y1, f=speed, s=s_val))
            lines.append("M5 S0")
    lines += footer(return_home=False)
    # Tête garée en haut au centre : elle ne cache aucune des 4 croix sur la photo.
    lines.append(fmt_move("0", x=bed_mm / 2, y=bed_mm))
    return lines


__all__ = [
    "PX_PER_MM",
    "CameraConfig",
    "build_calib_crosses",
    "capture",
    "check_url",
    "cross_positions",
    "homography",
    "load_camera",
    "rectify",
    "save_camera",
]
