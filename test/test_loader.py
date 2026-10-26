"""The ANTARES reader, through the bundled pure-Python HDF5 reader: maps,
cuts, real-space scans and photon-energy (PhD) scans."""
import numpy as np
import pytest

import loader.registry as L
from loader.nxs_file import list_datasets, load_soleil_nxs
from test.fakes import (write_deflector, write_spem, write_phd, WORK_FUNCTION,
                        N_ANGLE, N_ENERGY, E_STEP)


def test_only_the_antares_and_native_loaders_ship():
    names = sorted(loader.name for loader in L.loaders())
    assert any("ANTARES" in name for name in names)
    assert not any("CASSIOPEE" in name.upper() for name in names)


def test_a_deflector_scan_is_a_map(tmp_path):
    path = write_deflector(tmp_path / "map.nxs")
    rows = list_datasets(path)
    assert [r["kind"] for r in rows] == ["Map"]
    scan = L.load(path, rows[0]["entry"])
    assert scan.kind == "map"
    assert np.asarray(scan.value).shape == (9, 31, 41)


def test_one_deflector_position_is_a_cut(tmp_path):
    path = write_deflector(tmp_path / "cut.nxs", n_defl=1)
    assert [r["kind"] for r in list_datasets(path)] == ["Cut"]
    scan = load_soleil_nxs(path)
    assert scan.kind == "cut"
    assert np.asarray(scan.value).shape == (31, 41)


def test_a_coarse_spatial_scan_is_named_and_oriented(tmp_path):
    path = write_spem(tmp_path / "spem.nxs")
    scan = load_soleil_nxs(path)
    assert scan.kind == "spem_4d"
    assert scan.labels["x"] == "SZ (mm)" and scan.labels["y"] == "ST (mm)"
    assert scan.info["Spatial.swap_xy"] is True


@pytest.fixture()
def phd_file(tmp_path):
    return write_phd(tmp_path / "NbSCl.nxs", [60.0, 62.0, 64.0, 66.0])


def _edge_position(scan):
    edc = np.asarray(scan.value, dtype=float).mean(axis=1)
    return np.array([np.interp(500, row[::-1], scan.z[::-1]) for row in edc])


def test_phd_frames_are_listed_as_one_kz_map(phd_file):
    rows = list_datasets(phd_file)
    assert len(rows) == 1
    assert rows[0]["entry"] == "Phd_*"
    assert rows[0]["kind"] == "kz map"
    assert rows[0]["title"] == "NbSCl"
    assert L.detect(phd_file).name == "SOLEIL ANTARES"


def test_phd_loads_as_an_hv_angle_energy_cube(phd_file):
    scan = L.load(phd_file, "Phd_*")
    assert scan.kind == "kz_map"
    assert scan.value.shape == (4, N_ANGLE, N_ENERGY)
    np.testing.assert_allclose(scan.x, [60, 62, 64, 66])
    np.testing.assert_allclose(scan.k, -10 + 0.5 * np.arange(N_ANGLE))
    assert scan.info["axis0.role"] == "photon_energy"
    assert scan.info["work_function_eV"] == WORK_FUNCTION
    assert "antares.energy_resampled" not in scan.info
    np.testing.assert_allclose(scan.z[0], -0.4, atol=1e-9)
    np.testing.assert_allclose(_edge_position(scan), 0.0, atol=2e-3)


def test_phd_drifting_windows_are_resampled_onto_their_overlap(tmp_path):
    drift = {60.0: -0.3, 62.0: -0.137, 64.0: -0.25, 66.0: -0.401}
    path = write_phd(tmp_path / "drift.nxs", list(drift),
                     window=lambda hv: hv - WORK_FUNCTION + drift[hv])
    scan = load_soleil_nxs(path, "Phd_*")
    assert "antares.energy_resampled" in scan.info
    assert scan.z[0] >= -0.137 - 1e-9
    assert scan.z[-1] <= -0.401 + E_STEP * (N_ENERGY - 1) + 1e-9
    np.testing.assert_allclose(_edge_position(scan), 0.0, atol=3e-3)


def test_phd_without_an_entry_and_out_of_order(tmp_path):
    path = write_phd(tmp_path / "shuffled.nxs", [64.0, 60.0, 66.0, 62.0])
    scan = load_soleil_nxs(path)
    assert scan.kind == "kz_map"
    np.testing.assert_allclose(scan.x, [60, 62, 64, 66])


def test_one_phd_frame_opens_on_its_own_as_a_cut(phd_file):
    scan = load_soleil_nxs(phd_file, "Phd_0003")
    assert scan.kind == "cut"
    assert scan.value.shape == (N_ANGLE, N_ENERGY)
    np.testing.assert_allclose(scan.y[0], 62 - WORK_FUNCTION - 0.4)


def test_a_phd_binding_energy_axis_is_left_as_it_is(tmp_path):
    path = write_phd(tmp_path / "be.nxs", [60.0, 62.0], window=lambda hv: -0.4)
    scan = load_soleil_nxs(path, "Phd_*")
    np.testing.assert_allclose(scan.z[0], -0.4)
    assert scan.labels["z"] == "Energy (eV)"
    assert "work_function_eV" not in scan.info
