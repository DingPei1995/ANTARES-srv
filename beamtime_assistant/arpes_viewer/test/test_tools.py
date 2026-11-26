"""The momentum conversions."""
import numpy as np
import pytest

from arpes_viewer.tools.momentum import kspace, cutk, kzconv


def _map(dtype=np.float32):
    theta = np.linspace(-6, 6, 13)
    phi = np.linspace(-12, 12, 25)
    energy = np.linspace(55.0, 55.6, 7)
    rng = np.random.RandomState(1)
    cube = rng.random_sample((theta.size, phi.size, energy.size)).astype(dtype)
    return theta, phi, energy, cube


def test_map_conversion_matches_a_bilinear_interpolator():
    from scipy.interpolate import RegularGridInterpolator
    theta, phi, energy, cube = _map(np.float64)
    kx, ky, e, out = kspace.convert_map(theta, phi, energy, cube, n_kx=20, n_ky=30)
    m = 3
    k0 = kspace.K0_PER_SQRT_EV * np.sqrt(energy[m])
    KX, KY = np.meshgrid(kx, ky, indexing="ij")
    vx, vy = KX / k0, KY / k0
    inside = vx ** 2 + vy ** 2 <= 1
    vz = np.sqrt(np.clip(1 - vx ** 2 - vy ** 2, 0, None))
    interp = RegularGridInterpolator((theta, phi), cube[:, :, m],
                                     bounds_error=False, fill_value=np.nan)
    expected = np.full(KX.shape, np.nan)
    expected[inside] = interp(np.stack(
        [np.degrees(np.arctan2(vx, vz))[inside],
         np.degrees(np.arcsin(np.clip(vy, -1, 1)))[inside]], axis=-1))
    np.testing.assert_allclose(out[:, :, m], expected, atol=1e-10)


def test_a_float32_map_converts_to_float32():
    theta, phi, energy, cube = _map(np.float32)
    _kx, _ky, _e, out = kspace.convert_map(theta, phi, energy, cube, n_kx=10, n_ky=10,
                                           n_energy=5)
    assert out.dtype == np.float32
    assert out.shape == (10, 10, 5)


def test_a_cut_on_e_minus_ef_is_refused_with_a_reason():
    slit = np.linspace(-10, 10, 21)
    energy = np.linspace(-0.5, 0.1, 13)          # E - E_F, not kinetic
    with pytest.raises(ValueError, match="not a kinetic energy"):
        cutk.convert_cut(slit, energy, np.ones((21, 13)), deflector_deg=0.0)


def test_the_same_cut_converts_once_ef_is_added_back():
    slit = np.linspace(-10, 10, 21)
    energy = np.linspace(-0.5, 0.1, 13)
    k, e, values, report = cutk.convert_cut(slit, energy, np.ones((21, 13)),
                                            deflector_deg=0.0, energy_offset_eV=55.5)
    assert np.all(np.diff(k) > 0)
    np.testing.assert_allclose(e, energy + 55.5)


def test_kz_conversion_keeps_float32():
    hv = np.linspace(60, 70, 6)
    angle = np.linspace(-10, 10, 21)
    energy = np.linspace(-0.3, 0.05, 8)
    cube = np.ones((6, 21, 8), dtype=np.float32)
    _kz, _kp, _e, out = kzconv.to_kz_cube(hv, angle, energy, cube, inner_potential=12.0, work_function=4.5,
                                          n_kz=16, n_kpar=16)
    assert out.dtype == np.float32
