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
    # Calibration par la grille du fond : homographie mm du tapis -> px de la photo
    # (3x3) et décalage machine = tapis + offset_mm (corrigé par le test de cadrage).
    grid_h: list[list[float]] | None = None
    offset_mm: tuple[float, float] = (0.0, 0.0)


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
# Calibration par la grille imprimée du plateau                                #
# --------------------------------------------------------------------------- #
GRID_CELL_MM = 10.0


def fit_homography(src: list[tuple[float, float]], dst: list[tuple[float, float]]) -> np.ndarray:
    """Homographie 3x3 (dst ~ H . src) aux moindres carrés, >= 4 points (DLT normalisé)."""
    if len(src) < 4 or len(src) != len(dst):
        raise ValueError("Il faut au moins 4 points")

    def norm(pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        c = pts.mean(axis=0)
        d = np.sqrt(((pts - c) ** 2).sum(axis=1)).mean() or 1.0
        k = np.sqrt(2) / d
        t = np.array([[k, 0, -k * c[0]], [0, k, -k * c[1]], [0, 0, 1]])
        return (np.c_[pts, np.ones(len(pts))] @ t.T)[:, :2], t

    a_pts, ta = norm(np.asarray(src, float))
    b_pts, tb = norm(np.asarray(dst, float))
    rows = []
    for (x, y), (u, v) in zip(a_pts, b_pts, strict=True):
        rows.append([-x, -y, -1, 0, 0, 0, u * x, u * y, u])
        rows.append([0, 0, 0, -x, -y, -1, v * x, v * y, v])
    _, _, vt = np.linalg.svd(np.asarray(rows))
    hn = vt[-1].reshape(3, 3)
    h = np.linalg.inv(tb) @ hn @ ta
    if abs(h[2, 2]) < 1e-12:
        raise ValueError("Points de calibration dégénérés")
    return h / h[2, 2]


def _project(h: np.ndarray, pts: np.ndarray) -> np.ndarray:
    v = np.c_[pts, np.ones(len(pts))] @ h.T
    return v[:, :2] / v[:, 2:3]


def _refine_intersection(
    g: np.ndarray, h: np.ndarray, u: float, v: float, cell: float, search: float = 0.3
) -> tuple[float, float, float] | None:
    """Cherche le vrai croisement de lignes claires près de la position prévue de (u, v) mm.

    Renvoie (x, y, contraste) en px, ou None si rien de net (hors grille, masqué).
    """
    hh, ww = g.shape
    p, pu, pv, pc = _project(h, np.array([[u, v], [u + cell / 2, v], [u, v + cell / 2], [u + cell / 2, v + cell / 2]]))
    du, dv = pu - p, pv - p
    cell_px = 2 * min(np.hypot(*du), np.hypot(*dv))
    if cell_px < 8:
        return None
    r = max(2, int(cell_px * search))
    if not (r + cell_px < p[0] < ww - r - cell_px and r + cell_px < p[1] < hh - r - cell_px):
        return None
    t = np.linspace(-0.4, 0.4, 11)[:, None]
    seg = np.vstack([t * 2 * du, t * 2 * dv])  # échantillons le long des 2 traits
    oy, ox = np.mgrid[-r : r + 1, -r : r + 1]
    cand = np.stack([p[0] + ox.ravel(), p[1] + oy.ravel()], axis=1)
    sx = np.clip(np.rint(cand[:, None, 0] + seg[None, :, 0]), 0, ww - 1).astype(int)
    sy = np.clip(np.rint(cand[:, None, 1] + seg[None, :, 1]), 0, hh - 1).astype(int)
    score = g[sy, sx].mean(axis=1)
    i = int(np.argmax(score))
    bx, by = int(np.clip(round(pc[0]), 0, ww - 1)), int(np.clip(round(pc[1]), 0, hh - 1))
    contrast = float(score[i] - g[max(0, by - 2) : by + 3, max(0, bx - 2) : bx + 3].mean())
    if contrast < 12:
        return None
    return float(cand[i, 0]), float(cand[i, 1]), contrast


def grid_calibrate(
    data: bytes, clicks: list[tuple[float, float]], *, click_mm: float = 50.0, cell_mm: float = GRID_CELL_MM
) -> tuple[np.ndarray, int, float, tuple[int, int]]:
    """Calibre la caméra sur la grille imprimée du plateau.

    ``clicks`` (px de la photo) : croisements 0/0, X=click_mm (sur la ligne Y=0)
    et Y=click_mm (sur la ligne X=0), lus sur les règles du tapis. Le logiciel
    retrouve ensuite tous les croisements visibles et ajuste la perspective
    dessus. Renvoie (H mm->px, nb de croisements, écart moyen px, taille photo).
    """
    if len(clicks) != 3:
        raise ValueError("Il faut 3 clics : 0/0, X=50 et Y=50")
    img = Image.open(io.BytesIO(data)).convert("L")
    g = np.asarray(img, dtype=np.float32)
    mm3 = [(0.0, 0.0), (click_mm, 0.0), (0.0, click_mm)]
    # Affine approximative depuis les 3 clics (complétée en homographie).
    (x0, y0), (x1, y1), (x2, y2) = clicks
    h = np.array(
        [[(x1 - x0) / click_mm, (x2 - x0) / click_mm, x0], [(y1 - y0) / click_mm, (y2 - y0) / click_mm, y0], [0, 0, 1.0]]
    )
    if abs(np.linalg.det(h[:2, :2])) < 1e-6:
        raise ValueError("Les 3 clics sont alignés : recommence")
    # On recale d'abord les 3 clics sur les vrais croisements.
    snapped = []
    for u, v in mm3:
        r = _refine_intersection(g, h, u, v, cell_mm, search=0.42)
        if r is None:
            raise ValueError("Un des clics ne tombe pas sur un croisement net de la grille : recommence")
        snapped.append((r[0], r[1]))
    # 4e point extrapolé (parallélogramme) pour démarrer en homographie.
    p4 = (snapped[1][0] + snapped[2][0] - snapped[0][0], snapped[1][1] + snapped[2][1] - snapped[0][1])
    h = homography([(0, 0), (click_mm, 0), (0, click_mm), (click_mm, click_mm)], [*snapped, p4])
    # Croissance par anneaux : chaque passe affine H puis va chercher plus loin.
    found: dict[tuple[int, int], tuple[float, float]] = {}
    for reach in (2, 4, 7, 11, 16, 24):
        lo = -reach
        for i in range(lo, reach + 1):
            for j in range(lo, reach + 1):
                if (i, j) in found:
                    continue
                r = _refine_intersection(g, h, i * cell_mm, j * cell_mm, cell_mm)
                if r is not None:
                    found[(i, j)] = (r[0], r[1])
        if len(found) >= 6:
            keys = list(found)
            src = [(i * cell_mm, j * cell_mm) for i, j in keys]
            dst = [found[k] for k in keys]
            h = fit_homography(src, dst)
            res = np.hypot(*(_project(h, np.asarray(src)) - np.asarray(dst)).T)
            bad = [k for k, e in zip(keys, res, strict=True) if e > 3.0]
            for k in bad:
                found.pop(k)
            if bad and len(found) >= 6:
                keys = list(found)
                h = fit_homography([(i * cell_mm, j * cell_mm) for i, j in keys], [found[k] for k in keys])
    if len(found) < 12:
        raise ValueError(f"Grille trop peu visible ({len(found)} croisements) : plateau vide et bien éclairé")
    keys = list(found)
    src = np.asarray([(i * cell_mm, j * cell_mm) for i, j in keys])
    err = float(np.hypot(*(_project(h, src) - np.asarray([found[k] for k in keys])).T).mean())
    return h, len(found), err, img.size


def points_from_grid(cfg: CameraConfig, bed_x: float, bed_y: float | None = None) -> list[tuple[float, float]]:
    """Points image des 4 positions de référence, déduits de la grille et du décalage."""
    if cfg.grid_h is None:
        raise ValueError("Pas de calibration par la grille")
    h = np.asarray(cfg.grid_h, float)
    dx, dy = cfg.offset_mm
    mat = np.array([(x - dx, y - dy) for x, y in cross_positions(bed_x, bed_y)])
    return [(float(x), float(y)) for x, y in _project(h, mat)]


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
    """Trouve les croix de calibration sur la photo brute.

    Chaque croix est reconnue à sa taille (``CROSS_ARMS_MM``). Il en faut au
    moins 3 visibles : une croix cachée (par la tête, un câble…) est déduite
    des 3 autres. Renvoie les 4 centres (px de la photo, dans l'ordre des
    croix) et la taille de la photo. Lève ValueError sinon (on retombe sur les clics).
    """
    from itertools import combinations

    from PIL import ImageFilter

    src = Image.open(io.BytesIO(data)).convert("L")
    k = min(1.0, 1600.0 / max(src.size))
    img = src.resize((max(1, int(src.width * k)), max(1, int(src.height * k)))) if k < 1 else src
    g = np.asarray(img, dtype=np.float32)
    local = np.asarray(img.filter(ImageFilter.BoxBlur(10)), dtype=np.float32)
    mask = g < local - 9  # traits plus sombres que leur voisinage
    cands: list[tuple[float, float, tuple[float, float]]] = []
    for pts in _components(mask):
        if len(pts) < 12:
            continue
        y0, x0 = pts.min(axis=0)
        y1, x1 = pts.max(axis=0)
        bw, bh = x1 - x0 + 1, y1 - y0 + 1
        if bw < 7 or bh < 7 or not 0.6 <= bw / bh <= 1.65:
            continue
        fill = len(pts) / (bw * bh)
        if not 0.03 <= fill <= 0.3:
            continue
        # Une croix a ses 4 coins vides, son centre plein et 4 bras.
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
        if corner > 0.06 or centre == 0 or min(arms) < 2:
            continue
        cands.append((float(np.sqrt(bw * bh)) / k, corner, (float(cx) / k, float(cy) / k)))
    cands.sort(key=lambda c: c[1])
    cands = cands[:8]  # les plus « croix »
    if len(cands) < 3:
        raise ValueError(f"Croix non trouvées ({len(cands)} sur 4) : clique-les à la main")

    arms_mm = np.asarray(CROSS_ARMS_MM)
    bed = 100.0  # positions relatives seulement (l'échelle se simplifie)
    ref = cross_positions(bed)

    def assign(sub: tuple) -> tuple[float, list[int]] | None:
        """Associe chaque candidat à une croix d'après sa taille ; (erreur, indices) ou None."""
        sub = sorted(sub, key=lambda c: c[0])
        best = None
        for idx in combinations(range(4), len(sub)):
            ratio = np.array([c[0] for c in sub]) / arms_mm[list(idx)]
            err = float(ratio.std() / ratio.mean())
            if err < 0.12 and (best is None or err < best[0]):
                best = (err, list(idx))
        return best

    def convex(pts: list[tuple[float, float]]) -> bool:
        signs = []
        for i in range(4):
            (ax, ay), (bx, by), (cx2, cy2) = pts[i], pts[(i + 1) % 4], pts[(i + 2) % 4]
            signs.append((bx - ax) * (cy2 - by) - (by - ay) * (cx2 - bx))
        return all(v > 0 for v in signs) or all(v < 0 for v in signs)

    for n in (4, 3):
        options = []
        for sub in combinations(cands, n):
            got = assign(sub)
            if got is not None:
                options.append((got[0], sorted(sub, key=lambda c: c[0]), got[1]))
        options.sort(key=lambda o: o[0])
        for _, sub, idx in options:
            found = {i: c[2] for i, c in zip(idx, sub, strict=True)}
            if n == 3:
                # Croix cachée : déduite par affinité des 3 autres.
                (missing,) = set(range(4)) - set(idx)
                a_src = np.array([[*ref[i], 1.0] for i in idx])
                a_dst = np.array([found[i] for i in idx])
                try:
                    m = np.linalg.solve(a_src, a_dst)
                except np.linalg.LinAlgError:
                    continue
                found[missing] = tuple(np.array([*ref[missing], 1.0]) @ m)
            pts = [(float(found[i][0]), float(found[i][1])) for i in range(4)]
            if convex(pts):
                return pts, src.size
    raise ValueError("Croix trouvées mais incohérentes : clique-les à la main")


__all__ = [
    "PX_PER_MM",
    "CameraConfig",
    "CROSS_ARMS_MM",
    "build_calib_crosses",
    "detect_crosses",
    "fit_homography",
    "grid_calibrate",
    "points_from_grid",
    "capture",
    "check_url",
    "cross_positions",
    "homography",
    "load_camera",
    "rectify",
    "save_camera",
]
