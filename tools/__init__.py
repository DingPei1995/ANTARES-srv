"""
tools -- the algorithms, with no GUI in any of them.

Everything a viewer does to data rather than with widgets: momentum
conversion (maps, cuts, kz maps), the Fermi edge and the kz alignment, cuts
and corrections, the lattice geometry the kz conversion needs. Each is
usable from a plain script, which is why they are kept apart from ``ui``.
Needs numpy and scipy only (Python 3.6, numpy 1.15, scipy 1.5 are enough).
"""
