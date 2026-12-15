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


# Bras (mm) de chaque croix : tailles toutes différentes, pour que la détection
# automatique sache quelle croix est laquelle quelle que soit l'orientation du téléphone.
CROSS_ARMS_MM = (3.0, 4.5, 6.0, 7.5)


def cross_positions(bed_x: float, bed_y: float | None = None) -> list[tuple[float, float]]:
    """Positions (mm) des 4 croix de calibration : bas-gauche, bas-droit, haut-droit, haut-gauche."""
    by = bed_x if bed_y is None else bed_y
    return [(bed_x * 0.1, by * 0.1), (bed_x * 0.9, by * 0.1), (bed_x * 0.9, by * 0.9), (bed_x * 0.1, by * 0.9)]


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


def rectify(data: bytes, cfg: CameraConfig, bed_mm: float, bed_y: float | None = None) -> bytes:
    """Photo brute -> vue de dessus du plateau (JPEG, bed_x x bed_y mm, y vers le haut)."""
    by = bed_mm if bed_y is None else bed_y
    if not cfg.image_points or len(cfg.image_points) != 4:
        raise ValueError("Caméra non calibrée")
    img = Image.open(io.BytesIO(data)).convert("RGB")
    pts = list(cfg.image_points)
    if cfg.image_size and tuple(cfg.image_size) != img.size:
        # Résolution changée depuis la calibration : on remet les points à l'échelle.
        sx = img.size[0] / cfg.image_size[0]
        sy = img.size[1] / cfg.image_size[1]
        pts = [(x * sx, y * sy) for x, y in pts]
    size = (int(round(bed_mm * PX_PER_MM)), int(round(by * PX_PER_MM)))
    # Coordonnées de sortie (px) des croix : x à droite, y image vers le bas.
    out = [(x * PX_PER_MM, (by - y) * PX_PER_MM) for x, y in cross_positions(bed_mm, by)]
    h = homography(out, pts)  # sortie -> photo (ce qu'attend PIL)
    coeffs = (h / h[2, 2]).flatten()[:8].tolist()
    warped = img.transform(size, Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    warped.save(buf, "JPEG", quality=88)
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# Croix de calibration                                                         #
# --------------------------------------------------------------------------- #
def build_calib_crosses(
    bed_mm: float, *, power: int, speed: int, s_max: int, bed_y: float | None = None
) -> list[str]:
    """G-code : 4 croix fines aux positions de ``cross_positions`` (M3 constant).

    Chaque croix a sa propre taille (``CROSS_ARMS_MM``) : la plus petite est la n°1.
    """
    from .engine.gcode_builder import fmt_move, footer, header

    by = bed_mm if bed_y is None else bed_y
    s_val = int(round(max(1, min(100, power)) / 100.0 * s_max))
    lines = header(laser_mode=LaserMode.constant)
    for (cx, cy), arm_mm in zip(cross_positions(bed_mm, by), CROSS_ARMS_MM, strict=True):
        for (x0, y0), (x1, y1) in (((cx - arm_mm, cy), (cx + arm_mm, cy)), ((cx, cy - arm_mm), (cx, cy + arm_mm))):
            lines.append("M3 S0")
            lines.append(fmt_move("0", x=x0, y=y0))
            lines.append(fmt_move("1", x=x1, y=y1, f=speed, s=s_val))
            lines.append("M5 S0")
    lines += footer(return_home=False)
    # Tête garée en haut au centre : elle ne cache aucune des 4 croix sur la photo.
    lines.append(fmt_move("0", x=bed_mm / 2, y=by))
    return lines


# --------------------------------------------------------------------------- #
# Détection automatique des croix                                              #
# --------------------------------------------------------------------------- #
def _components(mask: np.ndarray) -> list[np.ndarray]:
    """Composantes connexes (8-voisinage) d'un masque booléen : liste de tableaux (N, 2) [y, x]."""
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    comps: list[np.ndarray] = []
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys.tolist(), xs.tolist(), strict=True):
        if seen[y0, x0]:
            continue
        seen[y0, x0] = True
        stack = [(y0, x0)]
        pts = []
        while stack:
            y, x = stack.pop()
            pts.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
            if len(pts) > 20000:  # grosse zone sombre : ce n'est pas une croix
                break
        comps.append(np.array(pts))
    return comps


def detect_crosses(data: bytes) -> tuple[list[tuple[float, float]], tuple[int, int]]:
    """Trouve les 4 croix de calibration sur la photo brute.

    Renvoie les centres (px de la photo d'origine) dans l'ordre des croix
    (plus petite = n°1) et la taille de la photo. Lève ValueError si les 4
    croix ne sont pas trouvées sans ambiguïté (on retombe alors sur les clics).
    """
    from PIL import ImageFilter

    src = Image.open(io.BytesIO(data)).convert("L")
    k = min(1.0, 900.0 / max(src.size))
    img = src.resize((max(1, int(src.width * k)), max(1, int(src.height * k)))) if k < 1 else src
    g = np.asarray(img, dtype=np.float32)
    local = np.asarray(img.filter(ImageFilter.BoxBlur(12)), dtype=np.float32)
    mask = g < local - 18  # traits plus sombres que leur voisinage
    cands = []
    for pts in _components(mask):
        if len(pts) < 12:
            continue
        y0, x0 = pts.min(axis=0)
        y1, x1 = pts.max(axis=0)
        bw, bh = x1 - x0 + 1, y1 - y0 + 1
        if bw < 7 or bh < 7 or not 0.6 <= bw / bh <= 1.65:
            continue
        fill = len(pts) / (bw * bh)
        if not 0.05 <= fill <= 0.6:
            continue
        # Une croix a ses 4 coins vides et son centre plein.
        cy, cx = (y0 + y1) / 2, (x0 + x1) / 2
        qx, qy = bw / 4, bh / 4
        rel = pts - np.array([cy, cx])
        corner = np.sum((np.abs(rel[:, 0]) > qy) & (np.abs(rel[:, 1]) > qx)) / len(pts)
        centre = np.sum((np.abs(rel[:, 0]) <= max(2, qy / 2)) & (np.abs(rel[:, 1]) <= max(2, qx / 2)))
        arms = [
            np.sum((rel[:, 1] < -qx) & (np.abs(rel[:, 0]) <= qy)),
            np.sum((rel[:, 1] > qx) & (np.abs(rel[:, 0]) <= qy)),
            np.sum((rel[:, 0] < -qy) & (np.abs(rel[:, 1]) <= qx)),
            np.sum((rel[:, 0] > qy) & (np.abs(rel[:, 1]) <= qx)),
        ]
        if corner > 0.12 or centre == 0 or min(arms) < 2:
            continue
        cands.append((float(np.sqrt(bw * bh)), corner, (float(cx) / k, float(cy) / k)))
    if len(cands) < 4:
        raise ValueError(f"Croix non trouvées ({len(cands)} sur 4) : clique-les à la main")
    if len(cands) > 4:
        cands.sort(key=lambda c: c[1])  # les plus « croix » d'abord
        cands = cands[:4]
    cands.sort(key=lambda c: c[0])  # n°1 = la plus petite
    sizes = [c[0] for c in cands]
    if any(b < a * 1.12 for a, b in zip(sizes, sizes[1:], strict=False)):
        raise ValueError("Croix de tailles trop proches : clique-les à la main")
    pts = [c[2] for c in cands]
    # Contrôle : les 4 points dans l'ordre forment un quadrilatère convexe.
    signs = []
    for i in range(4):
        (ax, ay), (bx, by), (cx2, cy2) = pts[i], pts[(i + 1) % 4], pts[(i + 2) % 4]
        signs.append((bx - ax) * (cy2 - by) - (by - ay) * (cx2 - bx))
    if not (all(v > 0 for v in signs) or all(v < 0 for v in signs)):
        raise ValueError("Croix trouvées mais incohérentes : clique-les à la main")
    return pts, src.size


__all__ = [
    "PX_PER_MM",
    "CameraConfig",
    "CROSS_ARMS_MM",
    "build_calib_crosses",
    "detect_crosses",
    "capture",
    "check_url",
    "cross_positions",
    "homography",
    "load_camera",
    "rectify",
    "save_camera",
]
