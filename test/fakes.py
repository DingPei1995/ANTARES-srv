"""Synthetic ANTARES files in the layouts the loader reads, written with
h5py (test-only). Small, but with real features: a Fermi edge, a parabolic
band, so that conversions and fits have something to find."""
import h5py
import numpy as np

WORK_FUNCTION = 4.5


def _band(angle, energy, ef):
    """(angle, energy) counts: a Fermi edge at ``ef`` and a parabola."""
    a = angle[:, None]
    e = energy[None, :]
    edge = 1.0 / (1.0 + np.exp((e - ef) / 0.01))
    band = np.exp(-((e - (ef - 0.3 + 0.002 * a ** 2)) / 0.03) ** 2)
    return 100.0 * edge * (0.2 + band)


def write_deflector(path, n_defl=9, n_angle=31, n_energy=41, hv=60.0):
    """A case-4 deflector entry: ``n_defl`` == 1 gives a cut."""
    ef = hv - WORK_FUNCTION
    e0, de = ef - 0.5, 0.0125
    x0, dx = -15.0, 1.0
    energy = e0 + de * np.arange(n_energy)
    angle = x0 + dx * np.arange(n_angle)
    defl = np.linspace(-4.0, 4.0, n_defl) if n_defl > 1 else np.array([0.0])
    cube = np.stack([_band(np.hypot(angle, d), energy, ef) for d in defl])
    with h5py.File(str(path), "w") as f:
        g = f.create_group("DeflX_0001")
        g["title"] = "test map"
        g["start_time"] = "2026-10-26T10:00:00"
        sd = g.create_group("scan_data")
        sd["actuator_1_1"] = defl
        for name, value in (("data_04", e0), ("data_05", de),
                            ("data_06", e0 + de * (n_energy - 1)),
                            ("data_07", x0), ("data_08", dx),
                            ("data_09", x0 + dx * (n_angle - 1))):
            sd[name] = np.array([value])
        sd["data_11"] = cube.astype(np.float32)
    return str(path)


def write_spem(path, names=("i12-m-cx1/ex/sample-mt_sz/position",
                            "i12-m-cx1/ex/sample-mt_st/position"),
               x_range=(0.0, 0.4, 0.1), y_range=(-0.2, 0.2, 0.1)):
    """A minimal ANTARES real-space scan: two trajectory actuators, the
    energy/slit scales and a small 4-D cube."""
    nx = int(round((x_range[1] - x_range[0]) / x_range[2])) + 1
    ny = int(round((y_range[1] - y_range[0]) / y_range[2])) + 1
    nk, ne = 5, 7
    with h5py.File(str(path), "w") as f:
        g = f.create_group("scan")
        sd = g.create_group("scan_data")
        sd["data_12"] = np.random.RandomState(0).random_sample((ny, nx, nk, ne))
        for name, value in (("data_04", 10.0), ("data_05", 0.5), ("data_06", 13.0),
                            ("data_07", -2.0), ("data_08", 1.0), ("data_09", 2.0)):
            sd[name] = np.array([value])
        traj = g.create_group("scan_config/trajectory")
        for i, (name, (lo, hi, step)) in enumerate(zip(names, (x_range, y_range)), 1):
            act = traj.create_group("actuator_%d_1" % i)
            act["name"] = np.bytes_(name)
            act["from"] = np.array([lo])
            act["to"] = np.array([hi])
            act["delta"] = np.array([step])
    return str(path)


N_ANGLE, N_ENERGY, E_STEP = 40, 61, 0.01


def _phd_frame(hv, e_min):
    """A Fermi edge at E_kin = hv - W across every angle, stored the way the
    file stores it: (energy, angle), the transpose of how it is read."""
    energy = e_min + E_STEP * np.arange(N_ENERGY)
    edge = 1.0 / (1.0 + np.exp((energy - (hv - WORK_FUNCTION)) / 0.02))
    return (1000 * edge[:, None] * np.ones(N_ANGLE)[None, :]).astype(np.int32)


def write_phd(path, photon_energies,
              window=lambda hv: hv - WORK_FUNCTION - 0.4):
    """The layout of a real ANTARES photon-energy scan: one ``Phd_NNNN``
    entry per photon energy, each holding one MBS frame with its own scales
    and ``hv``, and a first entry with the beamline state and no frame."""
    with h5py.File(str(path), "w") as f:
        first = f.create_group("Phd_0001")
        first["title"] = "NbSCl"
        first.create_group("ANTARES/i12-m-c04-op-mono1")["energy"] = [photon_energies[0]]
        for index, hv in enumerate(photon_energies):
            entry = f.create_group("Phd_%04d" % (index + 2))
            entry["title"] = "NbSCl"
            entry["start_time"] = "2026-10-21T23:18:59"
            entry.create_group("ANTARES/i12-m-c04-op-mono1")["energy"] = [hv]
            entry.create_group("User")["name"] = "someone"
            mbs = entry.create_group("MBS_0_%d" % index)
            e_min = window(hv)
            mbs["Image32_1"] = _phd_frame(hv, e_min)
            mbs["Escale_Min_1"] = [e_min]
            mbs["Escale_Mult_1"] = [E_STEP]
            mbs["Escale_Max_1"] = [e_min + E_STEP * (N_ENERGY - 1)]
            mbs["Xscale_Min_1"] = [-10.0]
            mbs["Xscale_Mult_1"] = [0.5]
            mbs["Xscale_Max_1"] = [-10.0 + 0.5 * (N_ANGLE - 1)]
            mbs["hv"] = [hv]
            mbs["Theta"] = [2.0]
            mbs["Phi"] = [float(index)]
    return str(path)
