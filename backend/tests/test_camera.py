"""Caméra de placement (redressement, prise de vue) et détection réseau."""

from __future__ import annotations

import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app import camera, discovery

BED = 100.0


def _fake_photo(points: list[tuple[float, float]], size=(800, 600)) -> bytes:
    """Photo synthétique : fond gris, un carré rouge au centre de la zone des croix."""
    img = Image.new("RGB", size, (90, 90, 90))
    d = ImageDraw.Draw(img)
    d.polygon(points, fill=(200, 200, 200))
    # carré rouge au centre du plateau = croisement des diagonales (vrai centre en perspective)
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = points
    den = (x1 - x3) * (y2 - y4) - (y1 - y3) * (x2 - x4)
    t = ((x1 - x2) * (y2 - y4) - (y1 - y2) * (x2 - x4)) / den
    cx, cy = x1 + t * (x3 - x1), y1 + t * (y3 - y1)
    d.rectangle([cx - 15, cy - 15, cx + 15, cy + 15], fill=(255, 0, 0))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=95)
    return buf.getvalue()


def test_homography_maps_points_exactly():
    src = [(0, 0), (10, 0), (10, 10), (0, 10)]
    dst = [(5, 7), (30, 9), (28, 40), (2, 35)]
    h = camera.homography(src, dst)
    for (x, y), (u, v) in zip(src, dst, strict=True):
        p = h @ np.array([x, y, 1.0])
        assert p[0] / p[2] == pytest.approx(u)
        assert p[1] / p[2] == pytest.approx(v)


def test_homography_rejects_degenerate():
    with pytest.raises(ValueError):
        camera.homography([(0, 0)] * 4, [(1, 1), (2, 2), (3, 3), (4, 4)])


def test_rectify_puts_bed_centre_in_the_middle():
    # Croix vues en perspective (trapèze) : bas-gauche, bas-droit, haut-droit, haut-gauche.
    pts = [(150.0, 520.0), (650.0, 500.0), (600.0, 100.0), (200.0, 120.0)]
    cfg = camera.CameraConfig(url="http://x/shot.jpg", image_points=pts, image_size=(800, 600))
    out = Image.open(io.BytesIO(camera.rectify(_fake_photo(pts), cfg, BED)))
    n = int(BED * camera.PX_PER_MM)
    assert out.size == (n, n)
    r, g, b = out.getpixel((n // 2, n // 2))
    assert r > 180 and g < 90 and b < 90  # le carré rouge est au centre du plateau


def test_rectify_rescales_points_when_resolution_changes():
    pts = [(150.0, 520.0), (650.0, 500.0), (600.0, 100.0), (200.0, 120.0)]
    cfg = camera.CameraConfig(url="http://x/shot.jpg", image_points=pts, image_size=(800, 600))
    big = [(x * 2, y * 2) for x, y in pts]
    out = Image.open(io.BytesIO(camera.rectify(_fake_photo(big, (1600, 1200)), cfg, BED)))
    n = out.size[0]
    r, g, b = out.getpixel((n // 2, n // 2))
    assert r > 180 and g < 90


def test_rectify_requires_calibration():
    with pytest.raises(ValueError):
        camera.rectify(_fake_photo([(0, 0), (1, 0), (1, 1), (0, 1)]), camera.CameraConfig(), BED)


def test_check_url():
    assert camera.check_url(" http://192.168.1.50:8080/shot.jpg ") == "http://192.168.1.50:8080/shot.jpg"
    for bad in ("", "file:///c:/x.jpg", "ftp://a/b", "http:///x"):
        with pytest.raises(ValueError):
            camera.check_url(bad)


def test_calib_crosses_stay_on_bed():
    lines = camera.build_calib_crosses(BED, power=20, speed=1200, s_max=1000)
    xs, ys = [], []
    for ln in lines:
        for tok in ln.split():
            if tok.startswith("X"):
                xs.append(float(tok[1:]))
            if tok.startswith("Y"):
                ys.append(float(tok[1:]))
    assert min(xs) >= 0 and max(xs) <= BED and min(ys) >= 0 and max(ys) <= BED
    assert sum(1 for ln in lines if ln.startswith("G1")) == 8  # 4 croix x 2 traits
    assert "S200" in "".join(lines)


def test_config_roundtrip(tmp_path):
    cfg = camera.CameraConfig(url="http://a:8080/shot.jpg", image_points=[(1, 2), (3, 4), (5, 6), (7, 8)], image_size=(10, 20))
    camera.save_camera(tmp_path, cfg)
    assert camera.load_camera(tmp_path) == cfg
    (tmp_path / "camera.json").write_text("{abîmé", encoding="utf-8")
    assert camera.load_camera(tmp_path) == camera.CameraConfig()


# --------------------------------------------------------------------------- #
# Faux téléphone « IP Webcam » local                                           #
# --------------------------------------------------------------------------- #
@pytest.fixture
def fake_phone():
    calls: list[str] = []
    photo = _fake_photo([(150, 520), (650, 500), (600, 100), (200, 120)])

    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            calls.append(self.path)
            if self.path == "/shot.jpg":
                body, ctype = photo, "image/jpeg"
            elif self.path == "/status.json":
                body, ctype = json.dumps({"curvals": {"torch": "off"}}).encode(), "application/json"
            elif self.path in ("/enabletorch", "/disabletorch"):
                body, ctype = b"ok", "text/plain"
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv.server_address[1], calls
    srv.shutdown()


async def test_capture_turns_torch_on_then_off(fake_phone):
    port, calls = fake_phone
    cfg = camera.CameraConfig(url=f"http://127.0.0.1:{port}/shot.jpg", torch=True, torch_delay_s=0)
    data = await camera.capture(cfg)
    assert data[:2] == b"\xff\xd8"
    assert calls == ["/enabletorch", "/shot.jpg", "/disabletorch"]


async def test_capture_without_torch(fake_phone):
    port, calls = fake_phone
    cfg = camera.CameraConfig(url=f"http://127.0.0.1:{port}/shot.jpg", torch=False)
    await camera.capture(cfg)
    assert calls == ["/shot.jpg"]


async def test_capture_dead_camera_gives_clear_error():
    cfg = camera.CameraConfig(url="http://127.0.0.1:1/shot.jpg", torch=False)
    with pytest.raises(ValueError, match="ne répond pas"):
        await camera.capture(cfg, timeout=1)


async def test_capture_rejects_non_image(fake_phone):
    port, _ = fake_phone
    cfg = camera.CameraConfig(url=f"http://127.0.0.1:{port}/status.json", torch=False)
    with pytest.raises(ValueError, match="pas renvoyé une image"):
        await camera.capture(cfg)


# --------------------------------------------------------------------------- #
# Détection (uniquement sur 127.0.0.1 : jamais le vrai laser)                  #
# --------------------------------------------------------------------------- #
async def test_probe_grbl_on_simulator(grbl_sim):
    host, port = grbl_sim
    assert await discovery.probe_grbl(host, port)


async def test_probe_grbl_false_on_http_server(fake_phone):
    port, _ = fake_phone
    assert not await discovery.probe_grbl("127.0.0.1", port)


async def test_discover_finds_simulator_and_phone(grbl_sim, fake_phone):
    _, laser_port = grbl_sim
    cam_port, _ = fake_phone
    found = await discovery.discover(hosts=["127.0.0.1"], laser_port=laser_port, camera_port=cam_port)
    assert found["lasers"] == [{"host": "127.0.0.1", "port": laser_port}]
    assert found["cameras"] == [{"host": "127.0.0.1", "url": f"http://127.0.0.1:{cam_port}/shot.jpg"}]


async def test_discover_skips_connected_laser(grbl_sim):
    _, laser_port = grbl_sim
    found = await discovery.discover(hosts=["127.0.0.1"], laser_port=laser_port, camera_port=1, skip_laser_hosts={"127.0.0.1"})
    assert found["lasers"] == []


def test_local_subnets_are_private_24():
    for net in discovery.local_subnets():
        assert net.prefixlen == 24 and net.is_private and not net.is_loopback


async def test_discover_camera_only_never_probes_laser(grbl_sim, fake_phone):
    _, laser_port = grbl_sim
    cam_port, _ = fake_phone
    found = await discovery.discover(
        hosts=["127.0.0.1"], laser_port=laser_port, camera_port=cam_port, lasers_wanted=False
    )
    assert found["lasers"] == [] and len(found["cameras"]) == 1


# --------------------------------------------------------------------------- #
# Détection automatique des croix                                              #
# --------------------------------------------------------------------------- #
def _engraved_photo(rotate_quarter: int = 0):
    """Carton vu de dessus avec les 4 croix gravées, puis vu en perspective.

    Renvoie (jpeg, centres attendus en px de la photo, dans l'ordre des croix).
    """
    ppm = 4.0
    n = int(BED * ppm)
    top = Image.new("L", (n, n), 205)
    d = ImageDraw.Draw(top)
    for (x, y), arm in zip(camera.cross_positions(BED), camera.CROSS_ARMS_MM, strict=True):
        px, py, a = x * ppm, (BED - y) * ppm, arm * ppm
        d.line([(px - a, py), (px + a, py)], fill=70, width=2)
        d.line([(px, py - a), (px, py + a)], fill=70, width=2)
    d.rectangle([150, 180, 260, 200], fill=60)  # tache sombre (pas une croix)
    d.ellipse([60, 200, 90, 230], outline=80, width=2)  # cercle (pas une croix)
    top = top.rotate(90 * rotate_quarter, expand=True)
    # Perspective douce : on place le carton dans une photo 1000x750.
    W, H = 1000, 750
    dst = [(180.0, 90.0), (820.0, 110.0), (800.0, 690.0), (200.0, 660.0)]  # coins TL, TR, BR, BL
    src = [(0.0, 0.0), (float(n), 0.0), (float(n), float(n)), (0.0, float(n))]
    hm = camera.homography(dst, src)  # photo -> carton (pour PIL)
    photo = Image.new("L", (W, H), 40)
    warped = top.transform((W, H), Image.Transform.PERSPECTIVE, (hm / hm[2, 2]).flatten()[:8].tolist(), Image.Resampling.BILINEAR, fillcolor=40)
    photo.paste(warped)
    fwd = camera.homography(src, dst)  # carton -> photo

    def to_photo(x_mm, y_mm):
        px, py = x_mm * ppm, (BED - y_mm) * ppm
        for _ in range(rotate_quarter % 4):  # rotation PIL de 90° anti-horaire, expand
            px, py = py, n - px
        v = fwd @ np.array([px, py, 1.0])
        return v[0] / v[2], v[1] / v[2]

    expected = [to_photo(x, y) for x, y in camera.cross_positions(BED)]
    buf = io.BytesIO()
    photo.convert("RGB").save(buf, "JPEG", quality=92)
    return buf.getvalue(), expected


@pytest.mark.parametrize("quarter", [0, 1, 2])
def test_detect_crosses_finds_all_four_in_order(quarter):
    data, expected = _engraved_photo(quarter)
    pts, size = camera.detect_crosses(data)
    assert size == (1000, 750)
    for (x, y), (ex, ey) in zip(pts, expected, strict=True):
        assert abs(x - ex) < 4 and abs(y - ey) < 4


def test_detect_crosses_fails_cleanly_on_empty_photo():
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (200, 200, 200)).save(buf, "JPEG")
    with pytest.raises(ValueError, match="à la main"):
        camera.detect_crosses(buf.getvalue())


def test_autocalib_then_rectify_aligns_bed():
    data, _ = _engraved_photo(1)
    pts, size = camera.detect_crosses(data)
    cfg = camera.CameraConfig(url="http://x/shot.jpg", image_points=pts, image_size=size)
    out = Image.open(io.BytesIO(camera.rectify(data, cfg, BED))).convert("L")
    # La croix n°4 (haut-gauche, X=10 Y=90) tombe bien à sa place sur la photo redressée.
    px, py = int(10 * camera.PX_PER_MM), int((BED - 90) * camera.PX_PER_MM)
    assert out.getpixel((px, py)) < 140


# --------------------------------------------------------------------------- #
# Garage de la tête (simulateur uniquement)                                    #
# --------------------------------------------------------------------------- #
async def test_park_requires_homing_then_moves(grbl_sim):
    import asyncio

    from app.grbl.controller import GrblController
    from app.models import ConnectionConfig, TransportType

    host, port = grbl_sim
    ctrl = GrblController()
    await asyncio.wait_for(ctrl.connect(ConnectionConfig(transport=TransportType.tcp, host=host, port=port)), 10)
    try:
        assert ctrl.max_travel_mm == (100.0, 100.0)  # $130/$131 lus
        assert await ctrl.park(100, 100) is False  # pas référencée : on ne bouge pas
        assert await asyncio.wait_for(ctrl.home(), 30)
        assert await asyncio.wait_for(ctrl.park(100, 100), 30) is True
        await asyncio.sleep(0.5)
        assert ctrl.status.wpos[0] == pytest.approx(100, abs=0.5)
        assert ctrl.status.wpos[1] == pytest.approx(100, abs=0.5)
    finally:
        await asyncio.wait_for(ctrl.disconnect(), 10)


# --------------------------------------------------------------------------- #
# Calibration par la grille imprimée du plateau                                #
# --------------------------------------------------------------------------- #
def _grid_photo():
    """Tapis à grille claire (10 mm) sur fond sombre, vu en perspective ; renvoie (jpeg, H mm->px vraie)."""
    ppm = 5.0
    u0, u1, v0, v1 = -10.0, 150.0, -30.0, 110.0
    w, h = int((u1 - u0) * ppm), int((v1 - v0) * ppm)
    mat = Image.new("L", (w, h), 35)
    d = ImageDraw.Draw(mat)
    for u in range(-10, 151, 10):
        x = (u - u0) * ppm
        d.line([(x, 0), (x, h)], fill=190, width=2)
    for v in range(-30, 111, 10):
        y = (v - v0) * ppm
        d.line([(0, y), (w, y)], fill=190, width=2)
    W, H = 1280, 720
    corners_mat = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    corners_img = [(300.0, 60.0), (1150.0, 90.0), (1110.0, 690.0), (330.0, 650.0)]
    h_true = camera.homography(corners_mat, corners_img)  # mm -> px photo
    mat_px = [((u - u0) * ppm, (v - v0) * ppm) for u, v in corners_mat]
    h_inv = camera.homography(corners_img, mat_px)  # px photo -> px tapis (pour PIL)
    photo = mat.transform((W, H), Image.Transform.PERSPECTIVE, (h_inv / h_inv[2, 2]).flatten()[:8].tolist(), Image.Resampling.BILINEAR, fillcolor=20)
    arr = np.asarray(photo, dtype=np.float32) + np.random.default_rng(1).normal(0, 6, (H, W))
    buf = io.BytesIO()
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue(), h_true


def _proj(h, u, v):
    p = h @ np.array([u, v, 1.0])
    return p[0] / p[2], p[1] / p[2]


def test_grid_calibrate_recovers_perspective_from_three_rough_clicks():
    data, h_true = _grid_photo()
    clicks = [_proj(h_true, 0, 0), _proj(h_true, 50, 0), _proj(h_true, 0, 50)]
    clicks = [(x + dx, y + dy) for (x, y), (dx, dy) in zip(clicks, [(4, -3), (-3, 4), (3, 3)], strict=True)]
    h, count, err, size = camera.grid_calibrate(data, clicks)
    assert size == (1280, 720)
    assert count >= 60 and err < 1.5
    for u, v in [(100, 80), (10, 90), (90, 10), (130, -20)]:
        ex, ey = _proj(h_true, u, v)
        gx, gy = _proj(h, u, v)
        assert abs(gx - ex) < 1.5 and abs(gy - ey) < 1.5


def test_grid_calibrate_rejects_clicks_off_the_grid():
    data, _ = _grid_photo()
    with pytest.raises(ValueError):
        camera.grid_calibrate(data, [(10, 10), (40, 10), (10, 40)])


def test_points_from_grid_follow_offset():
    data, h_true = _grid_photo()
    cfg = camera.CameraConfig(url="http://x/shot.jpg", grid_h=h_true.tolist())
    base = camera.points_from_grid(cfg, BED)
    assert base[0] == pytest.approx(_proj(h_true, 10, 10))
    shifted = camera.points_from_grid(cfg.model_copy(update={"offset_mm": (2.0, -3.0)}), BED)
    # machine = tapis + offset : la croix machine (10,10) est sur le tapis en (8, 13).
    assert shifted[0] == pytest.approx(_proj(h_true, 8, 13))


def test_fit_homography_least_squares_matches_exact():
    src = [(0, 0), (10, 0), (10, 10), (0, 10), (5, 5), (2, 8)]
    h_true = camera.homography([(0, 0), (10, 0), (10, 10), (0, 10)], [(3, 4), (40, 6), (38, 45), (2, 40)])
    dst = [_proj(h_true, x, y) for x, y in src]
    h = camera.fit_homography(src, dst)
    assert np.allclose(h, h_true, atol=1e-6)
