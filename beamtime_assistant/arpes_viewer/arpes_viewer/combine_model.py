"""Combining datasets (stacking cuts into a map, joining pieces end to end): the parts of
arpes_viewer/ui/panels/stackcuts.py without a window, taken out by devtools/port36.py
(target arpes_viewer): do not edit. The dialog is tkviewer/combine.py."""
pass  # (from __future__ import annotations: Python 3.7+)

import numpy as np

from arpes_viewer.tools.processing import process as P
from arpes_viewer.tools.processing import combine as C
from arpes_viewer.tools.processing import stackcuts
from arpes_viewer.data_model import MemoryData

ROLES = ("temperature", "gate_voltage", "photon_energy", "delay",
         "position", "other")



def combined_dataset(cuts, order, role, name, unit, values, label,
                     truncation=None):
    """The stacked cube as a dataset for the list.

    ``cuts`` is ``[(name, data), ...]`` in the list's order, already checked
    with :func:`tools.processing.stackcuts.compatibility` -- or, for cuts
    that share one axis only, with
    :func:`tools.processing.stackcuts.truncation_plan`, whose plan is
    ``truncation``: the other axis is cut to the range all of them cover.
    ``order`` indexes it.
    """
    ordered = [cuts[i] for i in order]
    first = ordered[0][1]
    scan = first.scan
    labels = dict(scan.labels or {})
    angle_label = labels.get("x", "Angle (deg)")
    kind = stackcuts.kind_for_role(role, angle_label)
    new_labels = {"x": stackcuts.axis_label(name, unit), "k": angle_label,
                  "z": labels.get("y", "Energy (eV)")}
    frames = [data.cut_frame for _, data in ordered]
    x_axis = np.asarray(scan.x, dtype=float)
    y_axis = np.asarray(scan.y, dtype=float)
    if truncation is not None:
        frames = stackcuts.truncated_frames(
            frames, [(data.scan.x, data.scan.y) for _, data in ordered],
            truncation)
        if truncation["index"] == 0:
            x_axis = np.asarray(truncation["values"], dtype=float)
        else:
            y_axis = np.asarray(truncation["values"], dtype=float)
    cube = stackcuts.stack(frames)
    members = [n for n, _ in ordered]
    parameters = {"axis_role": role, "axis_name": name, "axis_unit": unit,
                  "axis_start": float(values[0]),
                  "axis_step": float(values[1] - values[0])
                  if len(values) > 1 else 0.0,
                  "members": members}
    if truncation is not None:
        parameters["truncated_axis"] = truncation["slot"]
        parameters["truncated_range"] = f"{truncation['lo']:.6g} to {truncation['hi']:.6g}"
    info = P.record_step(dict(scan.info or {}),
                         P.Step("combine_cuts", {"n": len(members),
                                                 "axis": name},
                                source=", ".join(members)))
    info["axis0.role"] = role
    info["combine.axis_values"] = np.asarray(values, dtype=float)
    return MemoryData(kind, (np.asarray(values, dtype=float), x_axis, y_axis),
                      cube, new_labels, source_label=label,
                      parameters=parameters, prefix="combine",
                      source_path=getattr(first, "path", ""),
                      source_info=info,
                      source_motors=dict(getattr(scan, "fourd_info", {})
                                         or {}))


def joined_dataset(datasets, order, axis, overlap, label):
    """The pieces joined end to end along ``axis``, as a dataset for the
    list.

    ``datasets`` is ``[(name, data), ...]`` in the list's order, all of one
    kind (cuts, or one kind of cube); ``order`` indexes it and decides
    which piece wins an overlap when ``overlap`` is "first" or "last".
    """
    from arpes_viewer.loader.scan import axis_slots

    ordered = [datasets[i] for i in order]
    first = ordered[0][1]
    kind = first.kind
    slots = axis_slots(kind, "constructor")
    pieces = []
    for _name, data in ordered:
        axes = tuple(np.asarray(getattr(data.scan, slot), dtype=float)
                     for slot in slots)
        values = data.cut_frame if kind == "cut" else data.scan.value
        pieces.append((axes, np.asarray(values)))
    names = [n for n, _ in ordered]
    axes, values, plan = C.join(pieces, axis, overlap, names)

    scan = first.scan
    labels = dict(scan.labels or {})
    n_first = np.asarray(getattr(scan, slots[axis])).size
    info = {}
    for key, value in dict(scan.info or {}).items():
        # Per-slice records (a kz map's fitted Fermi levels, one per photon
        # energy) describe the first piece's slices only.
        if (isinstance(value, np.ndarray) and value.ndim >= 1
                and value.shape[0] == n_first and axis == 0):
            continue
        info[key] = value
    info = P.record_step(info, P.Step(
        "join", {"n": len(names), "axis": labels.get(slots[axis], slots[axis]),
                 "overlap": overlap},
        source=", ".join(names)))
    parameters = {"axis": slots[axis], "overlap": overlap, "members": names,
                  "exact": bool(plan["exact"]),
                  "notes": " ".join(plan["notes"])}
    return MemoryData(kind, tuple(axes), values, labels, source_label=label,
                      parameters=parameters, prefix="join",
                      source_path=getattr(first, "path", ""),
                      source_info=info,
                      source_motors=dict(getattr(scan, "fourd_info", {}) or {}))
