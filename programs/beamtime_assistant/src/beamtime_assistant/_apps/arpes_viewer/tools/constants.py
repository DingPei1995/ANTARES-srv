"""
tools/constants.py
==================
Centralized CODATA 2018 physical constants for ARPES-viewer.

All momentum, spectral, and crystallographic tools import their fundamental
constants from here so kinetic-energy-to-momentum prefactors, photon momentum,
thermal broadening, and atomic-unit conversions stay strictly consistent across
the entire codebase.
"""
from __future__ import annotations

import math

#: Elementary charge *e* in C (CODATA 2018 / SI 2019 exact).
ELEMENTARY_CHARGE = 1.602176634e-19

#: Electron rest mass *m_e* in kg (CODATA 2018).
ELECTRON_MASS = 9.1093837015e-31

#: Planck constant *h* in J·s (CODATA 2018 / SI 2019 exact).
PLANCK_H = 6.62607015e-34

#: Reduced Planck constant *hbar = h / (2 pi)* in J·s.
HBAR = PLANCK_H / (2.0 * math.pi)

#: Speed of light in vacuum *c* in m/s (exact).
SPEED_OF_LIGHT = 299792458.0

#: Boltzmann constant *k_B* in J/K (CODATA 2018 / SI 2019 exact).
BOLTZMANN_K_J = 1.380649e-23

#: Boltzmann constant *k_B* in eV/K (CODATA 2018).
K_B = BOLTZMANN_K_J / ELEMENTARY_CHARGE  # 8.617333262145179e-5 eV/K

#: ``2 m_e e / hbar^2`` in A^-2 / eV, so ``k^2 = A_CONST * E_kin``.
A_CONST = 2.0 * ELECTRON_MASS * ELEMENTARY_CHARGE / (HBAR ** 2) * 1e-20  # ~0.26246843

#: ``sqrt(2 m_e e) / hbar`` in A^-1 / sqrt(eV), so ``|k| = K0_PER_SQRT_EV * sqrt(E_kin)``.
K0_PER_SQRT_EV = math.sqrt(A_CONST)  # ~0.51231672

#: ``hbar * c`` in eV·A (CODATA 2018).
HBAR_C_EV_A = HBAR * SPEED_OF_LIGHT / ELEMENTARY_CHARGE * 1e10  # ~1973.269804

#: Photon momentum prefactor ``1 / (hbar * c)`` in A^-1 / eV.
K_PHOTON_PER_EV = 1.0 / HBAR_C_EV_A  # ~5.0677307e-4 A^-1 / eV

#: Bohr radius *a_0* in A (CODATA 2018).
BOHR_ANGSTROM = 0.529177210903

#: Rydberg energy *Ry* in eV (CODATA 2018).
RYDBERG_EV = 13.605693122994

__all__ = [
    "ELEMENTARY_CHARGE",
    "ELECTRON_MASS",
    "PLANCK_H",
    "HBAR",
    "SPEED_OF_LIGHT",
    "BOLTZMANN_K_J",
    "K_B",
    "A_CONST",
    "K0_PER_SQRT_EV",
    "HBAR_C_EV_A",
    "K_PHOTON_PER_EV",
    "BOHR_ANGSTROM",
    "RYDBERG_EV",
]
