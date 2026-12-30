"""
loader/formats/ses.py
=====================
Scienta SES files, as every SES beamline writes them: Igor binary waves
(``.ibw``) for cuts, photon-energy scans and manipulator scans, the SES
``.zip`` for a deflector map, and the multi-region ``.txt`` export.

Written first for MAX IV Bloch against the headers of a cut, a photon-energy
scan, a spatial scan and the ``.ini`` files of a deflector-map zip, and
checked against the SES reader in peaks
(<https://github.com/phrgab/peaks>, ``peaks/core/fileIO/loaders``); then
extended with the headers from BESSY One Cube / One Square and SOLARIS
URANOS (``for loader/BESSY``, ``for loader/SOLARIS``). Nothing here is
specific to a beamline: each one is a :class:`SESLoader` subclass in
``loader/beamlines`` that says which files are its own (:meth:`claims`).

The ``.ibw``
------------
One Igor wave, format version 5. Igor stores a wave column-major, so the
array read in C order is ``(chunks, layers, columns, rows)`` -- which for
SES is already ``(*scanned axes, slit angle, energy)``:

=========  ===========================================  ==================
dimension  SES writes                                   becomes
=========  ===========================================  ==================
rows       ``Kinetic Energy [eV]`` or ``Binding         energy
           Energy [eV]``
columns    ``Y-Scale [deg]``, the angle along the slit  angle
layers     ``Photon Energy [eV]`` (CIS), ``Point``      the scanned axis
           (manipulator scan), a deflector angle
chunks     ``Position`` (the slow manipulator axis)     the second one
=========  ===========================================  ==================

Each axis is ``start + i * delta`` from the wave's own scaling. The wave
note is the SES header: ``[SES]`` (region, lens, pass energy, hv, ...),
``[Run Mode Information]`` and ``[Manipulator]`` (``A P T X Y Z``).

A manipulator scan's ``Point`` and ``Position`` are named in the run-mode
table, which lists every point's ``Position, Point`` and the motors
(``A P T X Y Z`` at Bloch, ``P-Axis R-Axis Z-Axis`` at One Square,
``X: Y: Z: R1: R2: R3:`` at URANOS). The motor a dimension steps is found
in that table: the one whose column repeats ``Point`` (Bloch), the one that
repeats the wave's own axis (One Square), or the one that moves along that
dimension and nowhere else -- whose readback then replaces an axis SES only
numbered ``1, 2, 3 ...`` (URANOS). Two manipulator axes make a spatial scan
(``spem_4d``) even when one of them is an angle; one makes a map.

A binding-energy axis (SES's ``Energy Scale=Binding``, positive below E_F)
is turned into ``E - E_F`` by negating it, without a work function: SES has
already referred it. A CIS scan recorded on a kinetic scale keeps one
binding window, so each hv's kinetic axis is the first one shifted by the
change in hv.

The ``.zip``
------------
SES's own map format: ``viewer.ini`` lists the regions (whitespace- or
semicolon-separated) and each channel's ``width``/``height``/``depth``,
offsets, deltas, labels and ``.bin`` path; ``Spectrum_<name>.ini`` may
carry the same axis metadata beside ``<name>.ini`` (the SES header). A zip
with one 2-D region per photon energy (as URANOS saves hv scans) opens as
one ``kz_map``; any other multi-region zip lists one dataset per region. A
``.bin`` stored uncompressed is read in place; a compressed one is read into
memory.

The ``.txt``
------------
SES's text export, parsed by :func:`loader.beamlines.cassiopee.parse_scienta`:
one ``[Region n]`` per spectrum. A file whose regions were taken at
different photon energies (URANOS writes a whole photon-energy scan into
one file this way) opens as one kz map, each spectrum referred to E_F by its
own ``hv``; otherwise every region is a cut.

Everything but a kz map stays on disk and is read as it is looked at.

Nothing in here imports Qt.
"""
from __future__ import annotations

import configparser
import io
import os
import re
import struct
import zipfile
from dataclasses import dataclass

import numpy as np

from arpes_viewer.loader.beamlines.antares import _resample_energy
from arpes_viewer.loader.formats.nexus_arpes import (Dim, Layout, build_scan,
                                        list_layout, motor_role, plan_entries,
                                        straighten)
from arpes_viewer.loader.scan import ANGLE_UNIT, ENERGY_UNIT, KIND_LABELS, NxsScan
from arpes_viewer.loader.registry import Loader

__all__ = ["SESLoader", "ses_header", "ses_location", "IgorWave",
           "read_ibw", "parse_ses_note", "read_layout_ibw",
           "read_layouts_zip", "read_layout_text", "is_ses_ibw",
           "is_ses_zip", "is_ses_text", "text_header"]

FACILITY = "Scienta SES"
PREFIX = "SES_"

# --------------------------------------------------------------------------
# Igor binary wave, version 5
# --------------------------------------------------------------------------
_BIN_HEADER = 64
_WAVE_HEADER = 320
_IGOR_TYPES = {
    0x02: "f4", 0x04: "f8",
    0x08: "i1", 0x10: "i2", 0x20: "i4",
    0x48: "u1", 0x50: "u2", 0x60: "u4",
}


@dataclass
class IgorWave:
    """A wave's header, and where its numbers are in the file.

    ``shape`` is Igor's ``(rows, columns, layers, chunks)`` cut to the
    dimensions in use; ``start``/``delta``/``units`` go with it. The array
    itself is not read: :meth:`array` maps it.
    """
    path: str
    name: str
    shape: tuple
    start: tuple
    delta: tuple
    units: tuple
    dtype: np.dtype
    offset: int
    note: str
    data_units: str = ""

    def array(self) -> np.ndarray:
        """The numbers, memory-mapped, in C order: ``shape`` reversed."""
        return np.memmap(self.path, dtype=self.dtype, mode="r",
                         offset=self.offset, shape=tuple(reversed(self.shape)))

    def axis(self, i: int) -> np.ndarray:
        return self.start[i] + self.delta[i] * np.arange(self.shape[i])


def _cstr(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("latin-1").strip()


def _read_ibw_stream(f, *, path: str = "", base_offset: int = 0) -> IgorWave:
    """Parse a version-5 ``.ibw`` header from an open binary stream starting
    at ``base_offset``."""
    f.seek(base_offset)
    head = f.read(_BIN_HEADER + _WAVE_HEADER)
    if len(head) < _BIN_HEADER + _WAVE_HEADER:
        raise ValueError("too short for an Igor binary wave")
    for order in "<>":
        if struct.unpack(order + "h", head[:2])[0] == 5:
            break
    else:
        raise ValueError("not a version-5 Igor binary wave")
    (_v, _chk, wfm_size, formula_size, note_size, data_eunits_size
     ) = struct.unpack(order + "hhiiii", head[:20])
    dim_eunits = struct.unpack(order + "4i", head[20:36])
    w = head[_BIN_HEADER:]
    npnts, = struct.unpack(order + "i", w[12:16])
    type_code, = struct.unpack(order + "h", w[16:18])
    name = _cstr(w[28:60])
    n_dim = struct.unpack(order + "4i", w[68:84])
    sf_a = struct.unpack(order + "4d", w[84:116])
    sf_b = struct.unpack(order + "4d", w[116:148])
    data_units = _cstr(w[148:152])
    dim_units = [_cstr(w[152 + 4 * i:156 + 4 * i]) for i in range(4)]
    if type_code not in _IGOR_TYPES:
        raise ValueError(f"unsupported Igor number type {type_code:#x}")
    dtype = np.dtype(order + _IGOR_TYPES[type_code])
    ndim = next((i for i, n in enumerate(n_dim) if n == 0), 4)
    shape = tuple(int(n) for n in n_dim[:ndim]) or (int(npnts),)
    if int(np.prod(shape)) != npnts:
        raise ValueError("wave dimensions do not match its point count")

    f.seek(base_offset + _BIN_HEADER + wfm_size + formula_size)
    note = f.read(max(note_size, 0)).decode("latin-1")
    extended = f.read(max(data_eunits_size, 0)).decode("latin-1")
    data_units = extended.strip("\0 ") or data_units
    units = []
    for i in range(4):
        text = f.read(max(dim_eunits[i], 0)).decode("latin-1").strip("\0 ")
        units.append(text or dim_units[i])
    return IgorWave(path=path, name=name, shape=shape,
                    start=tuple(sf_b[:len(shape)]),
                    delta=tuple(sf_a[:len(shape)]),
                    units=tuple(units[:len(shape)]), dtype=dtype,
                    offset=base_offset + _BIN_HEADER + _WAVE_HEADER,
                    note=note, data_units=data_units)


def read_ibw(path: str) -> IgorWave:
    """The header of a version-5 ``.ibw``. Raises ``ValueError`` on
    anything else."""
    with open(path, "rb") as f:
        return _read_ibw_stream(f, path=path, base_offset=0)


# --------------------------------------------------------------------------
# The SES header
# --------------------------------------------------------------------------
def parse_ses_note(note: str) -> dict:
    """``{section: [lines]}`` of an SES header (the wave note or a region's
    ``.ini``). Lines keep their ``\\x0b`` separators: the run-mode table
    uses them between columns."""
    sections: dict = {}
    current = None
    for line in re.split(r"\r\n|\r|\n", note):
        stripped = line.strip()
        match = re.fullmatch(r"\[(.+)\]", stripped)
        if match:
            current = match.group(1).strip()
            sections.setdefault(current, [])
        elif current is not None and stripped:
            sections[current].append(line.strip("\r\n"))
    return sections


def _keys(lines) -> dict:
    out = {}
    for line in lines or ():
        if "=" in line and "\x0b" not in line:
            key, value = line.split("=", 1)
            out.setdefault(key.strip(), value.strip())
    return out


def _float(value):
    try:
        return float(str(value).split()[0])
    except (TypeError, ValueError, IndexError):
        return None


def _run_mode_table(lines) -> dict:
    """``{column: values}`` from a manipulator scan's run-mode table.

    SES separates the columns with ``\\x0b`` and the rows with line breaks;
    a dump that turned every separator into a line break is read too, by
    counting the header's columns."""
    tokens = []
    for line in lines or ():
        if "=" in line and "\x0b" not in line:
            continue                    # Name=..., Point 1=30 eV, ...
        tokens.extend(t.strip() for t in line.split("\x0b"))
    tokens = [t for t in tokens if t]
    header = []
    for token in tokens:
        if _float(token) is not None and not re.search(r"[A-Za-z]", token):
            break
        header.append(token)
    numbers = [_float(t) for t in tokens[len(header):]]
    if not header or not numbers or any(v is None for v in numbers):
        return {}
    rows = len(numbers) // len(header)
    if rows == 0:
        return {}
    table = np.asarray(numbers[:rows * len(header)]).reshape(rows,
                                                             len(header))
    return {name: table[:, i] for i, name in enumerate(header)}


#: Manipulator columns of the run-mode table, by their folded name:
#: ``(label, unit)``. Bloch writes ``A P T X Y Z``, APE ``polar tilt X Y Z``,
#: One Square ``P-Axis R-Axis Z-Axis``, URANOS ``X: Y: Z: R1: R2: R3:``.
_MOTORS = {
    "x": ("X", "mm"), "y": ("Y", "mm"), "z": ("Z", "mm"),
    "x-axis": ("X", "mm"), "y-axis": ("Y", "mm"), "z-axis": ("Z", "mm"),
    "p": ("Polar", "deg"), "polar": ("Polar", "deg"),
    "p-axis": ("Polar", "deg"),
    "t": ("Tilt", "deg"), "tilt": ("Tilt", "deg"),
    "t-axis": ("Tilt", "deg"),
    "a": ("Azimuth", "deg"), "azi": ("Azimuth", "deg"),
    "azimuth": ("Azimuth", "deg"), "r-axis": ("Rotation", "deg"),
    "r1": ("R1", "deg"), "r2": ("R2", "deg"), "r3": ("R3", "deg"),
}


def _fold(name: str) -> str:
    """A run-mode column's name as :data:`_MOTORS` keys it: URANOS ends
    its motor names with a colon (``X:``)."""
    return name.strip().rstrip(":").strip().casefold()


def _motor_for(table: dict, column: str, axis=None, index: int = 0,
               counts: tuple = ()):
    """``(label, unit, readback)`` of the manipulator axis that scanned
    dimension ``index`` of ``counts`` (slowest first) steps, or None.

    Tried in turn, spatial motors first each time: the motor whose column
    repeats the dimension's own column (``Point``, ``Position``); the one
    that repeats the wave's ``axis`` point by point; and the one that moves
    along this dimension and stays put along every other. ``readback`` is
    that motor's positions along the dimension when they are what places
    it -- the third case, where the wave's own axis is only a count -- and
    None otherwise."""
    motors = sorted((name for name in table if _fold(name) in _MOTORS),
                    key=lambda n: _MOTORS[_fold(n)][1] != "mm")
    values = table.get(column)
    if values is not None:
        for name in motors:
            other = table[name]
            if other.size == values.size and np.allclose(other, values,
                                                         atol=1e-6):
                return _MOTORS[_fold(name)] + (None,)
    if axis is None or not counts:
        return None
    rows = int(np.prod(counts))
    if not motors or table[motors[0]].size != rows:
        return None
    axis = np.asarray(axis, dtype=float)
    grids = np.meshgrid(*[np.arange(n) for n in counts], indexing="ij")
    expected = axis[grids[index].reshape(-1)]
    step = abs(axis[1] - axis[0]) if axis.size > 1 else 1.0
    for name in motors:
        if np.allclose(table[name], expected, atol=max(1e-6, 1e-3 * step)):
            return _MOTORS[_fold(name)] + (None,)
    for name in motors:
        grid = table[name].reshape(counts)
        along = np.moveaxis(grid, index, -1).reshape(-1, counts[index])
        if counts[index] < 2 or np.ptp(along[0]) <= 1e-9:
            continue
        if np.allclose(along, along[0], atol=1e-6 + 1e-3 * np.ptp(along[0])):
            return _MOTORS[_fold(name)] + (along[0].astype(float),)
    return None


def _split_label(label: str) -> tuple:
    """``("Photon Energy", "eV")`` from ``"Photon Energy [eV]"``."""
    match = re.fullmatch(r"\s*(.*?)\s*\[(.*)\]\s*", label or "")
    if match:
        return match.group(1), match.group(2)
    return (label or "").strip(), ""


_HV_POINT_KEY = re.compile(r"^(?:point|step)\s*(\d+)$", re.IGNORECASE)
_HV_VALUE_EV = re.compile(
    r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*eV\b", re.IGNORECASE)
_HV_COL_NAMES = {
    "photon energy", "photon_energy", "photonenergy", "hv", "hν", "hnu",
    "excitation energy", "beamline energy", "mono", "monochromator",
    "pgm", "pgm energy",
}


def _is_hv_label(label: str) -> bool:
    name, _unit = _split_label(label)
    folded = name.casefold().strip()
    if not folded:
        return False
    if "photon" in folded or folded in _HV_COL_NAMES:
        return True
    return bool(re.fullmatch(r"h[vν](?:[\s_\-(]*ev\)?)?", folded))


def _cis_photon_energies(sections: dict, count: int):
    """Extract per-step photon energies from ``[Run Mode Information]`` when
    a scan is a CIS / hv series (either ``Point k=<hv> eV`` entries or a
    photon-energy column in the run-mode table)."""
    run_lines = sections.get("Run Mode Information")
    if not run_lines or count <= 1:
        return None
    run_keys = _keys(run_lines)
    is_cis = run_keys.get("Name", "").strip().casefold() == "cis"
    points = []
    all_ev = True
    for key, raw in run_keys.items():
        match = _HV_POINT_KEY.match(key.strip())
        if not match:
            continue
        idx = int(match.group(1))
        ev_match = _HV_VALUE_EV.match(raw)
        if ev_match:
            points.append((idx, float(ev_match.group(1))))
        elif is_cis:
            val = _float(raw)
            if val is not None:
                all_ev = False
                points.append((idx, val))
    if len(points) == count and (all_ev or is_cis):
        points.sort(key=lambda item: item[0])
        vals = np.array([v for _, v in points], dtype=float)
        if np.all(np.isfinite(vals)) and np.ptp(vals) > 0:
            return vals
    table = _run_mode_table(run_lines)
    for col, vals in table.items():
        folded = _fold(col)
        if (folded in _HV_COL_NAMES or "photon" in folded) \
                and vals.size == count and np.ptp(vals) > 0:
            return vals.astype(float)
    return None


def _scan_dim(label: str, axis, table: dict, index: int = 0,
              counts: tuple = ()) -> Dim:
    """What a scanned SES dimension is, from its label -- and, for a
    manipulator scan, from the run-mode table: ``index`` is this
    dimension's place in ``counts``, the scanned dimensions' sizes slowest
    first, which is the order the table lists its points in."""
    name, unit = _split_label(label)
    folded = name.casefold()
    if _is_hv_label(label):
        return Dim(name or "Photon energy", unit or "eV", axis,
                   "photon_energy", f"Photon energy ({ENERGY_UNIT})")
    if folded.startswith("theta") or "deflector" in folded:
        return Dim(name, unit or "deg", axis, "angle",
                   f"Deflector {name} ({ANGLE_UNIT})")
    if folded in {"point", "position"}:
        motor = _motor_for(table, label) or _motor_for(
            table, name, axis, index, counts)
        if motor is not None:
            pretty, motor_unit, readback = motor
            if readback is not None:
                axis = straighten(readback)
            role, text = motor_role(pretty)
            if motor_unit == "mm":
                role, text = "position", f"{pretty} ({motor_unit})"
            return Dim(pretty, motor_unit, axis, role, text or "")
        return Dim(name, "" if unit == "unit" else unit, axis, "position")
    role, text = motor_role(name)
    return Dim(name or "Scan", unit, axis, role, text or "")


def _ses_section_keys(sections: dict) -> dict:
    """The ``[SES]`` keys of a parsed note, falling back to ``[Info 1]`` /
    ``[Info]`` when a beamline wrote an export-style header."""
    for name in ("SES", "Info 1", "Info"):
        keys = _keys(sections.get(name))
        if keys:
            return keys
    for name, lines in sections.items():
        if re.fullmatch(r"Info\s*\d*", name, re.IGNORECASE):
            keys = _keys(lines)
            if keys:
                return keys
    return {}


def _info(sections: dict) -> dict:
    """The metadata worth showing, from an SES header."""
    info = {}
    ses = _ses_section_keys(sections)
    for key, value in ses.items():
        number = _float(value)
        info[f"ses.{key}"] = number if number is not None \
            and re.fullmatch(r"[-+0-9.eE]+", value) else value
    for key, value in _keys(sections.get("Manipulator")).items():
        number = _float(value)
        info[f"manipulator.{key}"] = number if number is not None else value
    if ses.get("Spectrum Name"):
        info["title"] = ses["Spectrum Name"]
    if ses.get("Date"):
        info["start_time"] = f"{ses['Date']} {ses.get('Time', '')}".strip()
    hv = _float(ses.get("Excitation Energy"))
    if hv is not None:
        info["photon_energy_eV"] = hv
    for key, out in (("Pass Energy", "analyser.pass_energy"),
                     ("Lens Mode", "analyser.lens_mode"),
                     ("Acquisition Mode", "analyser.acquisition_mode")):
        if key in ses:
            info[out] = _float(ses[key]) if key == "Pass Energy" \
                else ses[key]
    return info


# --------------------------------------------------------------------------
# A memory-mapped array as NexusView wants it
# --------------------------------------------------------------------------
class _Source:
    """Wraps a (memory-mapped) array so that every read is a copy in native
    float32 -- a view of a read-only map must not leak into code that
    writes to what it gets."""

    def __init__(self, array: np.ndarray, name: str):
        self._array = array
        self.name = name
        self.shape = tuple(array.shape)
        self.ndim = array.ndim
        self.dtype = np.dtype(np.float32)

    def __getitem__(self, key):
        return np.array(self._array[key], dtype=np.float32)


class _ShapeSource:
    """Metadata-only stand-in for a zip member during entry listing, so
    compressed ``.bin`` files are not decompressed just to list a file."""

    def __init__(self, shape: tuple, name: str):
        self.shape = tuple(int(n) for n in shape)
        self.ndim = len(self.shape)
        self.dtype = np.dtype(np.float32)
        self.name = name

    def __getitem__(self, key):
        return self


def _energy(axis: np.ndarray, label: str, array, energy_scale_hint: str = ""):
    """``(energy, scale, array)``: a binding axis turned into ``E - E_F``,
    ascending, with the array's last axis flipped to match (a view)."""
    name, _unit = _split_label(label)
    folded = name.casefold()
    axis = np.asarray(axis, dtype=float)
    scale = "kinetic"
    hint = str(energy_scale_hint or "").casefold()
    if "binding" in folded or ("kinetic" not in folded and "binding" in hint):
        if axis.size and np.nanmedian(axis) > 0:
            axis = -axis
        scale = "binding"
    if axis.size > 1 and axis[0] > axis[-1]:
        axis = axis[::-1].copy()
        array = array[..., ::-1]
    return axis, scale, array


def _layout(array, name, energy_axis, energy_label, angle_axis, dims,
            info) -> Layout:
    energy, scale, array = _energy(
        energy_axis, energy_label, array, info.get("ses.Energy Scale", ""))
    energies = None
    hv_dims = [d for d in dims if d.role == "photon_energy"]
    if scale == "binding":
        info["energy_reference"] = "binding energy from SES, negated"
    elif len(dims) == 1 and hv_dims:
        # CIS on a kinetic scale: one binding window, so each hv's kinetic
        # axis is the first one moved by the change in hv.
        hv = hv_dims[0].axis
        energies = energy[None, :] + (hv - hv[0])[:, None]
    dataset = array if isinstance(array, _ShapeSource) \
        else _Source(array, name)
    return Layout(dataset=dataset,
                  perm=tuple(range(array.ndim)), dims=dims,
                  angle=np.asarray(angle_axis, dtype=float), energy=energy,
                  facility=FACILITY, prefix=PREFIX, energy_scale=scale,
                  energies=energies, info=info)


# --------------------------------------------------------------------------
# .ibw
# --------------------------------------------------------------------------
def is_ses_ibw(path: str) -> bool:
    if not path.lower().endswith(".ibw"):
        return False
    wave = read_ibw(path)
    return "[SES]" in wave.note and len(wave.shape) >= 2


def _layout_from_wave(wave: IgorWave, array, *, name: str = None,
                      extra_info: dict = None) -> Layout:
    if len(wave.shape) < 2:
        raise ValueError("a one-dimensional wave is not a spectrum")
    sections = parse_ses_note(wave.note)
    info = _info(sections)
    if extra_info:
        for k, v in extra_info.items():
            info.setdefault(k, v)
    info["ibw.wave"] = wave.name
    table = _run_mode_table(sections.get("Run Mode Information"))
    # C order: (chunks, layers, columns, rows) -> scanned axes slowest first.
    scanned = list(reversed(range(2, len(wave.shape))))
    counts = tuple(wave.shape[i] for i in scanned)
    dims = [_scan_dim(wave.units[i], wave.axis(i), table, n, counts)
            for n, i in enumerate(scanned)]
    manipulator = [d for i, d in zip(scanned, dims)
                   if _split_label(wave.units[i])[0].casefold()
                   in {"point", "position"} and d.axis.size > 1]
    if len(manipulator) == 2:
        # A two-motor manipulator scan is a spatial scan, even when one of
        # the motors is an angle (One Square steps the polar against Z).
        for dim in manipulator:
            dim.role = "position"
    return _layout(array, name or wave.name, wave.axis(0), wave.units[0],
                   wave.axis(1), dims, info)


def read_layout_ibw(path: str) -> Layout:
    wave = read_ibw(path)
    return _layout_from_wave(wave, wave.array())


# --------------------------------------------------------------------------
# .zip
# --------------------------------------------------------------------------
def _decode_ini(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _ini(text) -> configparser.ConfigParser:
    if isinstance(text, (bytes, bytearray)):
        text = _decode_ini(bytes(text))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    parser = configparser.ConfigParser(strict=False, interpolation=None,
                                       allow_no_value=True, delimiters=("=",))
    parser.optionxform = str
    parser.read_string(text)
    return parser


def _split_ini_list(value: str) -> list:
    """Split a ``region_list`` or ``channel_list`` value: SES separates
    multiple entries with semicolons (``region_0;region_1``), while other
    writers use whitespace or commas."""
    return [tok for tok in re.split(r"[;,\s]+", (value or "").strip()) if tok]


def _find_member(names: set, lower_map: dict, target: str,
                 prefix: str = "") -> str | None:
    if not target:
        return None
    clean = target.strip().strip('"').strip("'").replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    if not clean:
        return None
    base = os.path.basename(clean)
    candidates = [prefix + clean, clean] if prefix else [clean]
    if base and base != clean:
        candidates.extend([prefix + base, base] if prefix else [base])
    for cand in candidates:
        if cand in names:
            return cand
    for cand in candidates:
        found = lower_map.get(cand.casefold())
        if found is not None:
            return found
    return None


@dataclass
class _ZipRegion:
    title: str
    region_id: str
    bin_member: str
    spectrum_ini: str | None
    ses_ini: str | None
    channel_meta: dict


def _find_viewer_ini(namelist: list) -> tuple:
    """``(viewer_member, folder_prefix)`` or ``(None, "")``."""
    if "viewer.ini" in namelist:
        return "viewer.ini", ""
    matches = [n for n in namelist
               if not n.endswith("/")
               and os.path.basename(n).casefold() == "viewer.ini"]
    if not matches:
        return None, ""
    matches.sort(key=lambda n: (n.count("/"), n))
    chosen = matches[0]
    prefix = chosen[:-len(os.path.basename(chosen))]
    return chosen, prefix


def _zip_regions(z: zipfile.ZipFile) -> list:
    """List of :class:`_ZipRegion` entries in an SES zip."""
    namelist = z.namelist()
    names = set(namelist)
    lower_map = {n.casefold(): n for n in namelist}
    regions: list[_ZipRegion] = []

    viewer_member, prefix = _find_viewer_ini(namelist)
    if viewer_member is not None:
        viewer = _ini(z.read(viewer_member))
        sec_map = {s.casefold(): s for s in viewer.sections()}
        viewer_sec = sec_map.get("viewer")

        region_ids = []
        if viewer_sec is not None:
            region_ids.extend(_split_ini_list(
                viewer.get(viewer_sec, "region_list", fallback="")))
            cur = viewer.get(viewer_sec, "current_region", fallback="").strip()
            if cur and cur not in region_ids:
                region_ids.append(cur)
        # Also discover any [viewer.<region>] / [viewer.<region>.<channel>]
        # sections directly in file order (as URANOS's Zipped_data_loader does).
        for sec in viewer.sections():
            parts = sec.split(".")
            if len(parts) >= 2 and parts[0].casefold() == "viewer":
                reg = parts[1]
                if reg and reg not in region_ids:
                    region_ids.append(reg)

        for region in region_ids:
            reg_sec = sec_map.get(f"viewer.{region}".casefold())
            reg_title = (viewer.get(reg_sec, "name", fallback="").strip()
                         if reg_sec is not None else "")
            ini_path = (viewer.get(reg_sec, "ini_path", fallback="").strip()
                        if reg_sec is not None else "")

            channel_ids = []
            if reg_sec is not None:
                channel_ids.extend(_split_ini_list(
                    viewer.get(reg_sec, "channel_list", fallback="")))
                cur_ch = viewer.get(reg_sec, "current_channel",
                                    fallback="").strip()
                if cur_ch and cur_ch not in channel_ids:
                    channel_ids.append(cur_ch)
            for sec in viewer.sections():
                parts = sec.split(".")
                if len(parts) == 3 and parts[0].casefold() == "viewer" \
                        and parts[1].casefold() == region.casefold():
                    if parts[2] and parts[2] not in channel_ids:
                        channel_ids.append(parts[2])

            reg_channels = []
            for channel in channel_ids:
                ch_sec = sec_map.get(f"viewer.{region}.{channel}".casefold())
                ch_meta = ({k.strip().casefold(): (v or "").strip()
                            for k, v in viewer.items(ch_sec)}
                           if ch_sec is not None else {})
                ch_name = ch_meta.get("name") or reg_title or region
                raw_path = ch_meta.get("path", "")
                bin_member = None
                for cand in (raw_path, f"Spectrum_{ch_name}.bin",
                             f"Spectrum_{reg_title}.bin" if reg_title else ""):
                    bin_member = _find_member(names, lower_map, cand, prefix)
                    if bin_member is not None:
                        break
                if bin_member is None:
                    continue
                reg_channels.append((channel, ch_name, bin_member, ch_meta))

            multi_ch = len(reg_channels) > 1
            for channel, ch_name, bin_member, ch_meta in reg_channels:
                stem = os.path.splitext(os.path.basename(bin_member))[0]
                # Resolve ses_ini first when ini_path is stated explicitly, so
                # a region whose .bin and SES .ini share one stem (e.g.
                # hv_0.bin + hv_0.ini) never misclassifies the SES header as a
                # Spectrum_*.ini file.
                ses_ini = _find_member(names, lower_map, ini_path, prefix)
                if ses_ini == viewer_member:
                    ses_ini = None

                spec_ini = None
                for cand in (
                    bin_member[:-4] + ".ini"
                    if bin_member.lower().endswith(".bin") else "",
                    f"Spectrum_{ch_name}.ini",
                    f"Spectrum_{reg_title}.ini" if reg_title else "",
                ):
                    found = _find_member(names, lower_map, cand, prefix)
                    if found is not None and found not in (viewer_member,
                                                           ses_ini):
                        if ses_ini is None and not os.path.basename(
                                found).casefold().startswith("spectrum_"):
                            peek = _decode_ini(z.read(found))
                            if "[SES]" in peek and "[spectrum]" not in peek.lower():
                                ses_ini = found
                                continue
                        spec_ini = found
                        break

                if ses_ini is None:
                    ses_candidates = [f"{reg_title}.ini" if reg_title else "",
                                      f"{ch_name}.ini"]
                    if stem.startswith("Spectrum_"):
                        ses_candidates.append(f"{stem[len('Spectrum_'):]}.ini")
                    if re.search(r"_\d+$", stem):
                        ses_candidates.append(
                            f"{re.sub(r'_\\d+$', '', stem)}.ini")
                    for cand in ses_candidates:
                        found = _find_member(names, lower_map, cand, prefix)
                        if found is not None and found not in (viewer_member,
                                                               spec_ini):
                            ses_ini = found
                            break

                if multi_ch:
                    title = ch_name if ch_name != reg_title \
                        else f"{reg_title}_{channel}"
                else:
                    title = reg_title or ch_name or region
                regions.append(_ZipRegion(
                    title=title, region_id=f"{region}.{channel}",
                    bin_member=bin_member, spectrum_ini=spec_ini,
                    ses_ini=ses_ini, channel_meta=ch_meta))

    if not regions:
        for member in sorted(names):
            base = os.path.basename(member)
            folder = member[:-len(base)]
            match = re.fullmatch(r"Spectrum_(.+)\.bin", base)
            if match:
                name = match.group(1)
                spec_ini = _find_member(names, lower_map,
                                        f"Spectrum_{name}.ini", folder)
                ses_ini = _find_member(names, lower_map, f"{name}.ini", folder)
                regions.append(_ZipRegion(
                    title=name, region_id=name, bin_member=member,
                    spectrum_ini=spec_ini, ses_ini=ses_ini, channel_meta={}))
    return regions


def _natural_key(text: str) -> list:
    return [int(tok) if tok.isdigit() else tok.casefold()
            for tok in re.split(r"(\d+)", text)]


def _zip_ibw_members(z: zipfile.ZipFile) -> list:
    """Valid ``.ibw`` member names inside a zip, naturally sorted, ignoring
    macOS metadata entries."""
    out = []
    for name in z.namelist():
        if name.endswith("/"):
            continue
        parts = name.split("/")
        if any(p == "__MACOSX" or p.startswith("._") for p in parts):
            continue
        if name.lower().endswith(".ibw"):
            out.append(name)
    out.sort(key=_natural_key)
    return out


def _zip_member_data_offset(path: str, item: zipfile.ZipInfo) -> int:
    with open(path, "rb") as f:
        f.seek(item.header_offset)
        local = f.read(30)
    name_len, extra_len = struct.unpack("<HH", local[26:30])
    return item.header_offset + 30 + name_len + extra_len


def _read_zip_ibw(path: str, z: zipfile.ZipFile, member: str,
                  *, load_data: bool = True) -> tuple:
    """``(IgorWave, array_or_shape_source)`` for an ``.ibw`` inside a zip."""
    item = z.getinfo(member)
    if item.compress_type == zipfile.ZIP_STORED:
        data_offset = _zip_member_data_offset(path, item)
        with open(path, "rb") as f:
            wave = _read_ibw_stream(f, path=path, base_offset=data_offset)
        array = (wave.array() if load_data
                 else _ShapeSource(tuple(reversed(wave.shape)), member))
        return wave, array
    raw = z.read(member)
    wave = _read_ibw_stream(io.BytesIO(raw), path="", base_offset=0)
    c_shape = tuple(reversed(wave.shape))
    if load_data:
        count = int(np.prod(wave.shape))
        array = np.frombuffer(
            raw, dtype=wave.dtype, offset=wave.offset, count=count
        ).reshape(c_shape)
    else:
        array = _ShapeSource(c_shape, member)
    return wave, array


def _parse_uranos_logbook(text: str) -> dict:
    """Extract beamline metadata from a URANOS ``*_LOGBOOK.txt`` sidecar."""
    out = {}
    for pattern, key in (
        (r"Average sample temperature:\s*([-+]?\d+(?:\.\d+)?)",
         "SampleTemperature_K"),
        (r"Average cryostat temperature:\s*([-+]?\d+(?:\.\d+)?)",
         "uranos.cryostat_temperature_K"),
        (r"Average pressure:\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)",
         "uranos.pressure_mbar"),
        (r"Monochromator energy \[eV\]:\s*([-+]?\d+(?:\.\d+)?)",
         "photon_energy_eV"),
        (r"Beam current \[mA\]:\s*([-+]?\d+(?:\.\d+)?)",
         "uranos.beam_current_mA"),
        (r"Undulator gap:\s*([-+]?\d+(?:\.\d+)?)",
         "uranos.undulator_gap"),
        (r"Undulator phase:\s*([-+]?\d+(?:\.\d+)?)",
         "uranos.undulator_phase"),
    ):
        match = re.search(pattern, text)
        if match:
            out[key] = float(match.group(1))
    return out


def is_ses_zip(path: str) -> bool:
    if not path.lower().endswith(".zip") or not zipfile.is_zipfile(path):
        return False
    with zipfile.ZipFile(path) as z:
        if _zip_regions(z):
            return True
        for member in _zip_ibw_members(z):
            try:
                wave, _ = _read_zip_ibw(path, z, member, load_data=False)
            except Exception:
                continue
            if "[SES]" in wave.note and len(wave.shape) >= 2:
                return True
    return False


def _member_array(path: str, z: zipfile.ZipFile, member: str, shape,
                  dtype: str = "<f4"):
    """A ``.bin`` member as float32/float64 of ``shape``: mapped in place
    when it is stored uncompressed, else read."""
    item = z.getinfo(member)
    dt = np.dtype(dtype)
    count = int(np.prod(shape))
    expected_bytes = dt.itemsize * count
    if item.compress_type == zipfile.ZIP_STORED \
            and item.file_size == expected_bytes:
        offset = _zip_member_data_offset(path, item)
        return np.memmap(path, dtype=dt, mode="r", offset=offset, shape=shape)
    raw = z.read(member)
    if len(raw) < expected_bytes:
        raise ValueError(f"{member} holds {len(raw)} bytes, "
                         f"{expected_bytes} expected")
    return np.frombuffer(raw, dtype=dt, count=count).reshape(shape)


def _zip_axis_param(meta: dict, axis: str, param: str, default):
    for key in (f"{axis}{param}", f"{axis}_{param}"):
        val = meta.get(key)
        if val is not None and str(val).strip() != "":
            return val
    return default


def _zip_region_meta(z: zipfile.ZipFile, region: _ZipRegion) -> dict:
    """Merge ``[viewer.<region>.<channel>]`` with ``Spectrum_<name>.ini``
    when present: ``Spectrum_<name>.ini`` takes precedence where non-empty,
    while ``viewer.ini`` supplies everything when no spectrum ini exists."""
    meta = dict(region.channel_meta)
    if region.spectrum_ini is not None:
        spec = _ini(z.read(region.spectrum_ini))
        sec_map = {s.casefold(): s for s in spec.sections()}
        sec = sec_map.get("spectrum") or (spec.sections()[0]
                                          if spec.sections() else None)
        if sec is not None:
            for key, val in spec.items(sec):
                text = (val or "").strip()
                if text != "":
                    meta[key.strip().casefold()] = text
    return meta


def read_layouts_zip(path: str, *, load_data: bool = True,
                     only: str = None, progress=None) -> dict:
    """``{region name: Layout}`` for an SES map, multi-region zip, or
    zipped collection of SES ``.ibw`` files.

    Pass ``load_data=False`` to read only the headers and shapes (for entry
    listing without decompressing ``.bin`` members), or ``only=<key>`` to
    read one region's data.
    """
    layouts = {}
    seen_keys = set()
    with zipfile.ZipFile(path) as z:
        regions = _zip_regions(z)
        for idx, region in enumerate(regions):
            meta = _zip_region_meta(z, region)
            if "width" not in meta or "height" not in meta:
                continue
            key = region.title
            if key in seen_keys:
                key = f"{region.title} ({region.region_id})"
                n = 2
                while key in seen_keys:
                    key = f"{region.title} ({n})"
                    n += 1
            seen_keys.add(key)
            if only is not None and key != only:
                continue
            if progress is not None and load_data:
                progress(idx, len(regions), f"Reading {region.title}")

            width = int(float(meta["width"]))
            height = int(float(meta["height"]))
            depth = int(float(meta.get("depth", 1) or 1)) or 1
            sizes = [width, height, depth]
            axes = [
                float(_zip_axis_param(meta, k, "offset", 0))
                + float(_zip_axis_param(meta, k, "delta", 1)) * np.arange(n)
                for k, n in zip(("width", "height", "depth"), sizes)
            ]
            labels = [
                str(_zip_axis_param(meta, k, "label", ""))
                for k in ("width", "height", "depth")
            ]
            bpp = int(float(meta.get("byteperpoint", 4) or 4))
            dtype = "<f8" if bpp == 8 else "<f4"

            sections = (parse_ses_note(_decode_ini(z.read(region.ses_ini)))
                        if region.ses_ini is not None else {})
            info = _info(sections)
            info.setdefault("title", region.title)
            info["zip.region"] = key

            shape = (sizes[2], sizes[1], sizes[0])
            array = (_member_array(path, z, region.bin_member, shape, dtype)
                     if load_data else _ShapeSource(shape, region.bin_member))

            run_lines = sections.get("Run Mode Information")
            run_keys = _keys(run_lines)
            cis_hv = (_cis_photon_energies(sections, sizes[2])
                      if sizes[2] > 1 else None)
            if cis_hv is not None:
                dims = [Dim("Photon energy", "eV", cis_hv, "photon_energy",
                            f"Photon energy ({ENERGY_UNIT})")]
            elif sizes[2] > 1 \
                    and run_keys.get("Name", "").strip().casefold() == "cis":
                dims = [Dim("Photon energy", "eV", axes[2], "photon_energy",
                            f"Photon energy ({ENERGY_UNIT})")]
            else:
                table = _run_mode_table(run_lines)
                dims = [_scan_dim(labels[2], axes[2], table, 0, (sizes[2],))]
            layouts[key] = _layout(array, region.bin_member, axes[0],
                                   labels[0], axes[1], dims, info)

        if not layouts:
            ibw_members = _zip_ibw_members(z)
            namelist = z.namelist()
            names = set(namelist)
            lower_map = {n.casefold(): n for n in namelist}
            for idx, member in enumerate(ibw_members):
                stem = os.path.splitext(os.path.basename(member))[0]
                key = stem
                if key in seen_keys:
                    n = 2
                    while f"{stem} ({n})" in seen_keys:
                        n += 1
                    key = f"{stem} ({n})"
                seen_keys.add(key)
                if only is not None and key != only:
                    continue
                if progress is not None and load_data:
                    progress(idx, len(ibw_members),
                             f"Reading {os.path.basename(member)}")
                try:
                    wave, array = _read_zip_ibw(
                        path, z, member, load_data=load_data)
                except Exception:
                    continue
                if "[SES]" not in wave.note or len(wave.shape) < 2:
                    continue
                extra = {"zip.region": key}
                log_member = _find_member(
                    names, lower_map, f"{member[:-4]}_LOGBOOK.txt")
                if log_member is not None:
                    extra.update(_parse_uranos_logbook(
                        _decode_ini(z.read(log_member))))
                layouts[key] = _layout_from_wave(
                    wave, array, name=member, extra_info=extra)
    return layouts


def _is_zip_photon_energy_scan(layouts: dict) -> bool:
    """Multi-region / multi-ibw zip whose entries are 2-D cuts each taken at
    its own photon energy (as URANOS saves hv scans)."""
    if len(layouts) <= 1:
        return False
    items = list(layouts.values())
    if not all(plan_entries(layout)[0] == "cut" for layout in items):
        return False
    if len({layout.angle.size for layout in items}) != 1:
        return False
    hv = np.array([_float(layout.info.get("photon_energy_eV")) or np.nan
                   for layout in items], dtype=float)
    return bool(np.all(np.isfinite(hv))
                and np.unique(np.round(hv, 4)).size == hv.size)


def _cut_frame(layout: Layout, count: int) -> np.ndarray:
    """Extract a 2-D ``(angle, energy)`` slice from either a 2-D ``.ibw``
    layout or a 3-D ``depth == 1`` zip region layout."""
    arr = np.asarray(layout.dataset[...], dtype=np.float32)
    while arr.ndim > 2:
        arr = arr[0]
    return arr[:, :count]


def _combine_zip_hv_scan(path: str, layouts: dict) -> Layout:
    """Stack a multi-region or multi-``.ibw`` zip's 2-D cuts into one
    ``kz_map`` layout."""
    items = list(layouts.values())
    hv = np.array([float(layout.info["photon_energy_eV"]) for layout in items],
                  dtype=float)
    angle = np.asarray(items[0].angle, dtype=float)
    count = min(layout.energy.size for layout in items)
    info = dict(items[0].info)
    info.pop("zip.region", None)
    if info.get("ses.Sample"):
        info["title"] = info["ses.Sample"]
    info["ses.regions"] = len(items)
    if any(layout.energy.size != count for layout in items):
        info["energy_trimmed"] = (
            f"regions cut to the {count} energy points they all have")

    all_binding = all(layout.energy_scale == "binding" for layout in items)
    if all_binding:
        axes = [np.asarray(layout.energy[:count], dtype=float)
                for layout in items]
        first = axes[0]
        step = abs(first[1] - first[0]) if first.size > 1 else 1.0
        if all(np.max(np.abs(ax - first)) < 0.01 * step for ax in axes):
            cube = np.stack([_cut_frame(layout, count) for layout in items])
            energy = first
        else:
            low = max(float(ax.min()) for ax in axes)
            high = min(float(ax.max()) for ax in axes)
            if high <= low:
                raise ValueError(
                    "the binding-energy windows of this photon-energy scan "
                    "do not overlap")
            energy = low + step * np.arange(
                int(np.floor((high - low) / step + 1e-9)) + 1)
            cube = np.empty((len(items), angle.size, energy.size),
                            dtype=np.float32)
            for idx, (layout, ax) in enumerate(zip(items, axes)):
                frame = _cut_frame(layout, count)
                cube[idx] = _resample_energy(frame, ax, energy)
            info["energy_resampled"] = (
                f"spectra resampled onto their common range, "
                f"{energy[0]:.4g} to {energy[-1]:.4g} eV")
        energies = None
        scale = "binding"
    else:
        cube = np.stack([_cut_frame(layout, count) for layout in items])
        energies = np.stack([np.asarray(layout.energy[:count], dtype=float)
                             for layout in items])
        energy = energies[0]
        scale = "kinetic"

    dims = [Dim("Photon energy", "eV", hv, "photon_energy",
                f"Photon energy ({ENERGY_UNIT})")]
    return Layout(dataset=_Source(cube, os.path.basename(path)),
                  perm=(0, 1, 2), dims=dims, angle=angle, energy=energy,
                  facility=FACILITY, prefix=PREFIX, energy_scale=scale,
                  energies=energies, info=info)


def ses_header(path: str) -> dict:
    """The ``[SES]`` keys of an SES ``.ibw`` or ``.zip`` -- ``Location``,
    ``Instrument``, ... -- or of the first region of a ``.txt``."""
    lower = path.lower()
    if lower.endswith(".txt"):
        return text_header(path)
    if lower.endswith(".ibw"):
        return _ses_section_keys(parse_ses_note(read_ibw(path).note))
    with zipfile.ZipFile(path) as z:
        seen = set()
        for region in _zip_regions(z):
            if region.ses_ini and region.ses_ini not in seen:
                seen.add(region.ses_ini)
                keys = _ses_section_keys(
                    parse_ses_note(_decode_ini(z.read(region.ses_ini))))
                if keys:
                    return keys
        # Fallback: scan any remaining .ini member other than viewer/spectrum.
        for member in sorted(z.namelist()):
            base = os.path.basename(member).casefold()
            if member in seen or not base.endswith(".ini") \
                    or base == "viewer.ini" or base.startswith("spectrum_"):
                continue
            keys = _ses_section_keys(
                parse_ses_note(_decode_ini(z.read(member))))
            if keys:
                return keys
        # Zipped collection of SES .ibw files (e.g. URANOS hv-scan archive).
        for member in _zip_ibw_members(z):
            try:
                wave, _ = _read_zip_ibw(path, z, member, load_data=False)
            except Exception:
                continue
            keys = _ses_section_keys(parse_ses_note(wave.note))
            if keys:
                return keys
    return {}


def ses_location(path: str) -> str:
    """The ``Location`` an SES file names in its header (``Bloch`` at MAX
    IV), or ``""``."""
    return ses_header(path).get("Location", "")


# --------------------------------------------------------------------------
# .txt
# --------------------------------------------------------------------------
def is_ses_text(path: str) -> bool:
    if not path.lower().endswith(".txt"):
        return False
    from arpes_viewer.loader.beamlines.cassiopee import CassiopeeLoader
    return CassiopeeLoader().can_open(path)


def text_header(path: str) -> dict:
    """The ``key=value`` lines of a text export's first ``[Info n]``
    section (where SES writes ``Location``, ``Instrument``, ...), read from
    the head of the file only -- a photon-energy scan is many megabytes."""
    with open(path, "rb") as handle:
        head = handle.read(65536).decode("latin-1")
    out, inside = {}, False
    for line in head.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if inside:
                break
            inside = bool(re.fullmatch(r"\[Info \d+\]", stripped))
            continue
        if inside and "=" in stripped:
            key, value = stripped.split("=", 1)
            out.setdefault(key.strip(), value.strip())
    return out


def _photon_energies(regions) -> np.ndarray:
    return np.array([_float(r.info.get("photon_energy_eV")) or np.nan
                     for r in regions], dtype=float)


def is_photon_energy_scan(regions) -> bool:
    """Several regions, each at its own photon energy."""
    hv = _photon_energies(regions)
    return len(regions) > 1 and np.all(np.isfinite(hv)) \
        and np.unique(np.round(hv, 4)).size == hv.size


def read_layout_text(path: str, regions=None) -> Layout:
    """A multi-region text export taken at one photon energy per region, as
    the layout of a kz map: ``(hv, angle, energy)`` with each region's own
    kinetic axis in ``energies``, which :func:`build_scan` refers to E_F
    region by region."""
    from arpes_viewer.loader.beamlines.cassiopee import parse_scienta
    regions = parse_scienta(path) if regions is None else regions
    if not is_photon_energy_scan(regions):
        raise ValueError(f"{os.path.basename(path)} is not a photon-energy "
                         f"scan: its regions do not each have their own hv")
    angle = regions[0].angle
    if any(r.angle.size != angle.size for r in regions):
        raise ValueError(f"{os.path.basename(path)}: the regions do not "
                         f"share one angle axis")
    count = min(r.energy.size for r in regions)
    info = {key: value for key, value in regions[0].info.items()
            if not key.startswith("scienta.Region")}
    if any(r.energy.size != count for r in regions):
        info["energy_trimmed"] = (f"regions cut to the {count} energy points "
                                  f"they all have")
    cube = np.stack([np.asarray(r.values[:, :count], dtype=np.float32)
                     for r in regions])
    energies = np.stack([np.asarray(r.energy[:count], dtype=float)
                         for r in regions])
    hv = _photon_energies(regions)
    info["title"] = info.get("scienta.Spectrum Name") or regions[0].name
    if info.get("date"):
        info["start_time"] = f"{info['date']} {info.get('time', '')}".strip()
    info["ses.regions"] = len(regions)
    dims = [Dim("Photon energy", "eV", hv, "photon_energy",
                f"Photon energy ({ENERGY_UNIT})")]
    return Layout(dataset=_Source(cube, os.path.basename(path)),
                  perm=(0, 1, 2), dims=dims, angle=np.asarray(angle, float),
                  energy=energies[0], facility=FACILITY, prefix=PREFIX,
                  energy_scale="kinetic", energies=energies, info=info)


# --------------------------------------------------------------------------
# The loaders
# --------------------------------------------------------------------------
class SESLoader(Loader):
    """Scienta SES ``.ibw`` and ``.zip`` -- and ``.txt`` when
    ``reads_text`` is set -- for one facility.

    A subclass sets ``name``, ``facility`` and ``prefix`` and, when it
    should only claim its own files, :meth:`claims`, which is handed the
    file's ``[SES]`` keys: SES writes the ``Location`` and ``Instrument``
    set up on the acquisition PC, which is how two beamlines writing the
    same format are told apart."""

    facility = FACILITY
    prefix = PREFIX
    patterns = ("*.ibw", "*.zip")
    reads_text = False

    def claims(self, header: dict) -> bool:
        return True

    def can_open(self, path: str) -> bool:
        try:
            lower = path.lower()
            if lower.endswith(".txt"):
                if not (self.reads_text and is_ses_text(path)):
                    return False
            elif not (is_ses_ibw(path) or is_ses_zip(path)):
                return False
            return self.claims(ses_header(path))
        except Exception:
            return False

    def _own(self, layout: Layout) -> Layout:
        layout.facility, layout.prefix = self.facility, self.prefix
        return layout

    @staticmethod
    def _close_memmap(layout) -> None:
        ds = getattr(layout, "dataset", layout)
        base = getattr(ds, "_array", ds)
        while getattr(base, "base", None) is not None and not isinstance(base, np.memmap):
            base = base.base
        mm = getattr(base, "_mmap", None)
        if mm is not None:
            try:
                mm.close()
            except Exception:
                pass

    def list_entries(self, path: str) -> list:
        base = os.path.splitext(os.path.basename(path))[0]
        try:
            lower = path.lower()
            if lower.endswith(".txt"):
                return self._list_text(path, base)
            if lower.endswith(".zip"):
                layouts = read_layouts_zip(path, load_data=False)
                if _is_zip_photon_energy_scan(layouts):
                    items = list(layouts.values())
                    hv = np.array([float(l.info["photon_energy_eV"])
                                   for l in items], dtype=float)
                    return [{"entry": "hv scan",
                             "kind": KIND_LABELS["kz_map"],
                             "name": f"{base} {hv.min():g}-{hv.max():g}eV",
                             "title": (items[0].info.get("ses.Sample")
                                       or items[0].info.get("title")),
                             "start_time": items[0].info.get("start_time")}]
                rows = []
                for region, layout in layouts.items():
                    name = base if len(layouts) == 1 else f"{base} {region}"
                    for row in list_layout(layout, name,
                                           layout.info.get("title"),
                                           layout.info.get("start_time")):
                        row["entry"] = f"region {region}"
                        rows.append(row)
                return rows
            layout = read_layout_ibw(path)
            try:
                return list_layout(layout, base, layout.info.get("title"),
                                   layout.info.get("start_time"))
            finally:
                self._close_memmap(layout)
        except Exception:
            return []

    def load(self, path: str, entry: str = None, progress=None):
        lower = path.lower()
        if lower.endswith(".txt"):
            return self._load_text(path, entry)
        if lower.endswith(".zip"):
            meta = read_layouts_zip(path, load_data=False)
            if not meta:
                raise ValueError(f"no SES region in {path}")
            if entry and entry.startswith("region "):
                region = entry[len("region "):]
                if region not in meta:
                    raise KeyError(f"no dataset {entry!r} in {path}")
                layouts = read_layouts_zip(path, load_data=True, only=region)
                layout = layouts[region]
                return build_scan(self._own(layout), None)
            if entry in (None, "", "hv scan") \
                    and _is_zip_photon_energy_scan(meta):
                layouts = read_layouts_zip(
                    path, load_data=True, progress=progress)
                try:
                    combined = _combine_zip_hv_scan(path, layouts)
                finally:
                    for layout in layouts.values():
                        self._close_memmap(layout)
                return build_scan(self._own(combined), None)
            first_key = next(iter(meta))
            layouts = read_layouts_zip(path, load_data=True, only=first_key)
            return build_scan(self._own(layouts[first_key]), None)
        layout = self._own(read_layout_ibw(path))
        try:
            return build_scan(layout, entry)
        except KeyError:
            raise KeyError(f"no dataset {entry!r} in {path}") from None

    # -- text exports ------------------------------------------------------
    def _list_text(self, path: str, base: str) -> list:
        from arpes_viewer.loader.beamlines.cassiopee import parse_scienta
        regions = parse_scienta(path)
        if is_photon_energy_scan(regions):
            hv = _photon_energies(regions)
            return [{"entry": "hv scan", "kind": KIND_LABELS["kz_map"],
                     "name": f"{base} {hv.min():g}-{hv.max():g}eV",
                     "title": regions[0].name,
                     "start_time": regions[0].info.get("date")}]
        return [{"entry": f"region {i + 1}" if len(regions) > 1 else "cut",
                 "kind": KIND_LABELS["cut"], "name": region.name or base,
                 "title": region.name,
                 "start_time": region.info.get("date")}
                for i, region in enumerate(regions)]

    def _load_text(self, path: str, entry: str = None):
        from arpes_viewer.loader.beamlines.cassiopee import parse_scienta
        regions = parse_scienta(path)
        if not regions:
            raise ValueError(f"{os.path.basename(path)}: no spectrum in it")
        if entry in (None, "", "hv scan") and is_photon_energy_scan(regions):
            return build_scan(self._own(read_layout_text(path, regions)))
        index = 0
        if entry and entry.startswith("region "):
            index = int(entry.split()[1]) - 1
        region = regions[min(index, len(regions) - 1)]
        scan = NxsScan(kind="cut", filename_prefix=self.prefix)
        scan.x, scan.y = region.angle, region.energy
        scan.value = region.values
        scan.labels = {"x": region.angle_label, "y": region.energy_label}
        scan.info.update(region.info)
        scan.info["facility"] = self.facility
        return scan
