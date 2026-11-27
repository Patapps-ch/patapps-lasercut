"""Le tramage accéléré donne EXACTEMENT le même résultat que l'implémentation d'origine."""

from __future__ import annotations

import numpy as np
import pytest

from app.engine.image_pipeline import _KERNELS, _dither_error_diffusion


def _reference(gray: np.ndarray, mode: str) -> np.ndarray:
    """Implémentation d'origine (indexation NumPy élément par élément)."""
    offsets, divisor = _KERNELS[mode]
    height, width = gray.shape
    buf = gray.astype(np.float64).copy()
    out = np.empty((height, width), dtype=np.uint8)
    for y in range(height):
        for x in range(width):
            old = buf[y, x]
            new = 255.0 if old >= 128.0 else 0.0
            out[y, x] = 255 if new >= 128.0 else 0
            err = old - new
            if err == 0.0:
                continue
            for dx, dy, weight in offsets:
                nx, ny = x + dx, y + dy
                if 0 <= nx < width and 0 <= ny < height:
                    buf[ny, nx] += err * (weight / divisor)
    return out


@pytest.mark.parametrize("mode", sorted(_KERNELS))
def test_resultat_identique_au_bit_pres(mode: str) -> None:
    rng = np.random.default_rng(42)
    for shape in ((1, 1), (2, 3), (37, 53)):
        gray = rng.uniform(0, 255, size=shape)
        assert np.array_equal(_dither_error_diffusion(gray, mode), _reference(gray, mode))
    yy, xx = np.mgrid[0:64, 0:80]
    smooth = (np.sin(xx / 7) + np.cos(yy / 5)) * 60 + 128
    assert np.array_equal(_dither_error_diffusion(smooth, mode), _reference(smooth, mode))
