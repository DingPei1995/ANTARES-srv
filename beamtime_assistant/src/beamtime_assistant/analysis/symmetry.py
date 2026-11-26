"""Judgment 1b: the in-plane orientation of the crystal, from the symmetry of a constant-energy map.

1. Fermi level: the steepest drop of the summed spectrum (or given).
2. The constant-energy contour at E_F + `energy` (± `window`), every pixel (deflector, slit angle) taken to
   momentum IN THE PLATE FRAME with the analyser geometry and the stage model of QuickAlignment (copied): the
   emission direction seen by the analyser, turned back by SRn / SRz. The map is then fixed to the sample:
   turning SRn turns it with the plate.
3. Gamma: the centre about which the map best repeats itself under the n-fold rotation (normalised
   cross-correlation of the map with its turned copies; coarse then fine search).
4. Mirror lines through Gamma: the angle psi (plate frame, degrees from +x towards +y) for which the map best
   matches its mirror image. With n even there are two families of mirror lines, 180/n apart, each repeating every
   360/n (hexagonal: Gamma-K and Gamma-M; square: Gamma-X and Gamma-M); which is which is not told by the symmetry:
   the family along which the contour is brighter is marked, and the person decides.
5. For each family, the SRn that turns it along the analyser slit (SRz kept), nearest first.
"""
pass  # (from __future__ import annotations: Python 3.7+)

import math

import numpy as np

from ..data.dataset import Dataset
from .._vendor.quickalignment.alignment.rotation import plate_to_lab_dir
from .imaging import bilinear, ncc, smooth, smooth1d

K_FACTOR = 0.5123
WORK_FUNCTION = 4.5
SYMMETRY = {"hexagonal": 6, "hex": 6, "square": 4, "tetragonal": 4, "rectangular": 2, "orthorhombic": 2,
            "trigonal": 3, "6": 6, "4": 4, "3": 3, "2": 2}


def fermi_level(energies: 'np.ndarray', cube: 'np.ndarray') -> 'float':
    """Energy of the steepest drop of the spectrum summed over the map (above its maximum)."""
    edc = np.nansum(cube, axis=tuple(range(cube.ndim - 1)))
    e = np.asarray(energies, float)
    s = smooth1d(edc, 1.5)
    g = np.gradient(s, e)
    start = int(np.nanargmax(s))
    if start >= len(e) - 2:
        start = 0
    i = start + int(np.nanargmin(g[start:]))
    return float(e[i])


def plate_k(stage, motors: 'dict', deflx: 'np.ndarray', angles: 'np.ndarray', ekin: 'float') -> 'np.ndarray':
    """(n_deflx, n_angle, 2) momentum in the plate frame (1/Å) of every map pixel."""
    m = stage.motors(motors)
    a, s, p = stage.geometry.axes()
    R = plate_to_lab_dir(stage.model, m.srn, m.srz)
    T, F = np.meshgrid(np.radians(np.asarray(deflx, float)), np.radians(np.asarray(angles, float)), indexing="ij")
    lab = (np.sin(T) * np.cos(F))[..., None] * p + np.sin(F)[..., None] * s + (np.cos(T) * np.cos(F))[..., None] * a
    plate = lab @ R            # rows: lab vectors -> plate frame (R.T @ v)
    k0 = K_FACTOR * math.sqrt(max(ekin, 0.1))
    return k0 * plate[..., :2]


def to_grid(k: 'np.ndarray', values: 'np.ndarray', step: 'float') -> 'tuple[np.ndarray, np.ndarray, np.ndarray]':
    """Scattered map pixels -> a regular (kx, ky) grid (mean per cell, holes filled by smoothing)."""
    kx, ky = k[..., 0].ravel(), k[..., 1].ravel()
    v = np.asarray(values, float).ravel()
    ok = np.isfinite(v)
    kx, ky, v = kx[ok], ky[ok], v[ok]
    x = np.arange(kx.min(), kx.max() + step, step)
    y = np.arange(ky.min(), ky.max() + step, step)
    ix = np.clip(np.round((kx - x[0]) / step).astype(int), 0, len(x) - 1)
    iy = np.clip(np.round((ky - y[0]) / step).astype(int), 0, len(y) - 1)
    total = np.zeros((len(x), len(y)))
    count = np.zeros((len(x), len(y)))
    np.add.at(total, (ix, iy), v)
    np.add.at(count, (ix, iy), 1)
    with np.errstate(invalid="ignore"):
        grid = np.where(count > 0, total / np.maximum(count, 1), np.nan)
    filled = smooth(grid, 1.0)
    covered = smooth(np.where(count > 0, 1.0, np.nan), 1.5)
    filled[~np.isfinite(covered)] = np.nan
    return x, y, filled


class _Grid:
    def __init__(self, x, y, img):
        self.x, self.y, self.img = x, y, img
        self.step = float(x[1] - x[0])
        X, Y = np.meshgrid(x, y, indexing="ij")
        ok = np.isfinite(img)
        self.px, self.py, self.v = X[ok], Y[ok], img[ok]

    def at(self, qx, qy):
        return bilinear(self.img, (qx - self.x[0]) / self.step, (qy - self.y[0]) / self.step)

    def rotation_score(self, c, n, stride=1):
        px, py, v = self.px[::stride], self.py[::stride], self.v[::stride]
        dx, dy = px - c[0], py - c[1]
        scores = []
        for j in range(1, n):
            a = 2 * math.pi * j / n
            qx = c[0] + dx * math.cos(a) - dy * math.sin(a)
            qy = c[1] + dx * math.sin(a) + dy * math.cos(a)
            scores.append(ncc(v, self.at(qx, qy)))
        return float(np.mean(scores))

    def mirror_score(self, c, psi_deg, stride=1):
        px, py, v = self.px[::stride], self.py[::stride], self.v[::stride]
        a = math.radians(2 * psi_deg)
        dx, dy = px - c[0], py - c[1]
        qx = c[0] + dx * math.cos(a) + dy * math.sin(a)
        qy = c[1] + dx * math.sin(a) - dy * math.cos(a)
        return ncc(v, self.at(qx, qy))

    def ray_intensity(self, c, psi_deg, rmax):
        r = np.linspace(0.05 * rmax, rmax, 60)
        out = []
        for sgn in (1, -1):
            qx = c[0] + sgn * r * math.cos(math.radians(psi_deg))
            qy = c[1] + sgn * r * math.sin(math.radians(psi_deg))
            out.append(self.at(qx, qy))
        vals = np.concatenate(out)
        return float(np.nanmean(vals)) if np.isfinite(vals).any() else float("nan")


def judge_orientation(d: 'Dataset', stage, criteria: 'dict', symmetry="hexagonal", energy: 'float' = 0.0,
                      window: 'float' = 0.03, ef: 'float | None' = None, gamma_search: 'float' = 0.3) -> 'dict':
    if d.kind != "map" or d.cube is None:
        raise ValueError(f"{d.name} is a {d.kind}: the orientation is judged on a map (DeflX scan)")
    n = SYMMETRY.get(str(symmetry).strip().lower())
    if n is None:
        raise ValueError(f"symmetry: one of {sorted(set(SYMMETRY))}")
    e = np.asarray(d.energies, float)
    ef = fermi_level(e, d.cube) if ef is None else float(ef)
    sel = np.abs(e - (ef + energy)) <= window
    if sel.sum() == 0:
        sel = np.abs(e - (ef + energy)) == np.min(np.abs(e - (ef + energy)))
    ce = d.cube[:, :, sel].mean(axis=2)
    ce = ce / max(float(np.nanpercentile(ce, 99)), 1e-12)
    k = plate_k(stage, d.motors, d.x, d.angles, ef + energy)
    span = float(np.nanmax(np.hypot(k[..., 0], k[..., 1])))
    step = max(span / 70.0, 0.008)
    gx, gy, img = to_grid(k, ce, step)
    g = _Grid(gx, gy, img)
    # ---- Gamma: coarse then fine search for the centre of the n-fold symmetry
    best, best_c = -2.0, (0.0, 0.0)
    coarse = np.arange(-gamma_search, gamma_search + 1e-9, max(step * 2, 0.02))
    for cx in coarse:
        for cy in coarse:
            sc = g.rotation_score((cx, cy), n, stride=3)
            if sc > best:
                best, best_c = sc, (cx, cy)
    fine = np.arange(-2 * step, 2 * step + 1e-9, step / 2)
    for cx in best_c[0] + fine:
        for cy in best_c[1] + fine:
            sc = g.rotation_score((cx, cy), n, stride=1)
            if sc > best:
                best, best_c = sc, (float(cx), float(cy))
    c = best_c
    sym_score = g.rotation_score(c, n)
    # ---- mirror lines
    psis = np.arange(0.0, 180.0, 0.5)
    mir = np.array([g.mirror_score(c, p, stride=2) for p in psis])
    p0 = float(psis[int(np.argmax(mir))])
    fine_psi = np.arange(p0 - 0.6, p0 + 0.61, 0.05)
    mfine = np.array([g.mirror_score(c, p) for p in fine_psi])
    psi = float(fine_psi[int(np.argmax(mfine))]) % 180.0
    mirror = float(np.max(mfine))
    rmax = 0.9 * min(span, max(abs(gx[0]), abs(gx[-1]), abs(gy[0]), abs(gy[-1])))
    period = 360.0 / n if n % 2 == 0 else 180.0 / n
    fam_angles = [psi % period] + ([(psi + 180.0 / n) % period] if n % 2 == 0 else [])
    families = []
    for name, ang in zip(("A", "B"), fam_angles):
        lines = sorted(((ang + j * period) % 180.0) for j in range(int(round(180.0 / period))))
        families.append({"family": name, "axes_deg": [round(x, 2) for x in lines],
                         "mirror_score": round(g.mirror_score(c, ang), 3),
                         "intensity_along": round(g.ray_intensity(c, ang, rmax), 4)})
    if len(families) == 2:
        bright = max(families, key=lambda f: f["intensity_along"] if np.isfinite(f["intensity_along"]) else -1)
        bright["brighter"] = True
    m = stage.motors(d.motors)
    slit = stage.slit_azimuth(m.srn, m.srz)
    for f in families:
        f["srn_options"] = stage.srn_for_azimuth(f["axes_deg"][0], d.motors, period=period)
        delta = min(abs(((slit - a + 90.0) % 180.0) - 90.0) for a in f["axes_deg"])
        f["off_slit_deg"] = round(delta, 2)
    ok = sym_score >= criteria["min_symmetry_score"]
    gamma_r = math.hypot(*c)
    verdict = "ok" if ok else "unclear"
    why = (f"{n}-fold symmetry found (score {sym_score:.2f}); Gamma at ({c[0]:+.3f}, {c[1]:+.3f}) 1/Å in the plate "
           f"frame; the slit lies at {slit:.2f}° on the plate." if ok else
           f"The map does not show a clear {n}-fold symmetry (score {sym_score:.2f} < "
           f"{criteria['min_symmetry_score']:g}): is Gamma in the map, the energy right, the lattice right?")
    return {"judgment": "orientation", "file": d.name, "verdict": verdict, "why": why, "symmetry": n,
            "fermi_level_eV": round(ef, 4), "energy_vs_EF_eV": energy,
            "gamma_plate_k": [round(c[0], 4), round(c[1], 4)], "gamma_off_normal_inv_A": round(gamma_r, 4),
            "symmetry_score": round(sym_score, 3), "mirror_score": round(mirror, 3),
            "slit_azimuth_deg": round(slit, 2), "families": families,
            "ask_user": ("Which direction should lie along the slit? Family A or B (see the figure: A red, B blue; "
                         "the brighter one is marked). For a hexagonal lattice one family is Γ–K, the other Γ–M."),
            "_figure": {"x": gx, "y": gy, "img": img, "c": c, "families": families, "slit": slit,
                        "psis": psis, "mirror": mir, "rmax": rmax}}
