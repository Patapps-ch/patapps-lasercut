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
