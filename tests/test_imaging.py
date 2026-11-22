import numpy as np

from beamtime_assistant.analysis.imaging import bilinear, ncc, parabola_peak, peak_ratio, smooth
from beamtime_assistant.analysis.focus import peak_position


def test_bilinear_and_outside():
    img = np.arange(12, dtype=float).reshape(3, 4)
    assert bilinear(img, [0.5], [0.5])[0] == np.mean([0, 1, 4, 5])
    assert np.isnan(bilinear(img, [3.5], [0])[0])


def test_ncc_sign_and_flat():
    a = np.random.default_rng(1).random((10, 10))
    assert ncc(a, a) > 0.999 and ncc(a, -a) < -0.999
    assert ncc(a, np.ones_like(a)) == 0.0


def test_smooth_keeps_nan_holes_filled_inside():
    a = np.ones((9, 9))
    a[4, 4] = np.nan
    s = smooth(a, 1.0)
    assert np.isfinite(s[4, 4]) and abs(s[4, 4] - 1) < 1e-9


def test_peaks():
    x = np.linspace(-1, 1, 21)
    y = -(x - 0.13) ** 2
    assert abs(parabola_peak(x, y) - 0.13) < 1e-6
    assert abs(peak_position(x, 1 / np.sqrt(1 + ((x - 0.2) / 0.3) ** 2)) - 0.2) < 0.02
    grid = np.zeros((5, 5))
    grid[2, 2], grid[0, 0] = 1.0, 0.5
    assert peak_ratio(grid, (2, 2), 1) == 2.0
