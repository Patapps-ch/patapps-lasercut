"""Durée estimée avec accélération (profil trapézoïdal par course)."""

from __future__ import annotations

import base64
import io

import numpy as np
import pytest
from PIL import Image

from app.engine.job import build_job, estimate_time
from app.models import EngraveParams, JobSpec, Layer, Placement


def test_ligne_droite_longue() -> None:
    # 100 mm à 3000 mm/min (50 mm/s), a = 500 : t = L/v + v/a = 2 + 0.1 s.
    g = ["G1 X100 F3000 S500"]
    assert estimate_time(g, accel_mm_s2=500) == pytest.approx(2.1, abs=1e-6)
    assert estimate_time(g) == pytest.approx(2.0, abs=1e-6)  # ancien modèle inchangé


def test_segment_trop_court_pour_atteindre_la_vitesse() -> None:
    # 1 mm, a = 300 : profil triangulaire 2*sqrt(1/300) ~ 0.1155 s.
    assert estimate_time(["G1 X1 F3000 S500"], accel_mm_s2=300) == pytest.approx(0.11547, abs=1e-4)


def test_segments_alignes_forment_une_seule_course() -> None:
    d_un = estimate_time(["G1 X100 F3000 S500"], accel_mm_s2=300)
    d_dix = estimate_time([f"G1 X{10 * i} F3000 S{100 * (i % 3)}" for i in range(1, 11)], accel_mm_s2=300)
    assert d_dix == pytest.approx(d_un, abs=1e-6)  # pas de freinage entre segments alignés


def test_aller_retour_freine_a_chaque_bout() -> None:
    g = ["G1 X50 F3000 S500", "G1 X0 F3000 S500"]
    assert estimate_time(g, accel_mm_s2=300) > 2 * (50 / 50)


def test_gravure_tramee_plus_longue_que_l_ancien_modele() -> None:
    arr = np.zeros((60, 60), np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, "L").save(buf, "PNG")
    layer = Layer(data_b64=base64.b64encode(buf.getvalue()).decode(),
                  placement=Placement(x_mm=10, y_mm=10, width_mm=30, height_mm=30))
    g, prep = build_job(JobSpec(layers=[layer], params=EngraveParams(accel_mm_s2=300)))
    assert prep.est_time_s > estimate_time(g) * 1.05  # l'accélération ajoute un temps réel
