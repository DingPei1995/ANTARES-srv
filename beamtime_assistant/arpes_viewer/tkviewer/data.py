"""
tkviewer/data.py
================
The dataset objects every Tk window works on: ARPES viewer's own data model (``arpes_viewer.data_model``,
converted from the Beamtime Assistant's copy: NxsData, MemoryData, KMapData), with the few helpers of its Qt
modules the Tk windows need (``curve_dataset`` from ui/viewers/curves.py) and two of this port.
"""
import numpy as np

from arpes_viewer.data_model import (KMapData, MemoryData, NxsData, smooth2d,  # noqa: F401
                                     spatial_profile, upsample2d, interp_factor)
from arpes_viewer.tools.processing import process as P
from arpes_viewer.tools.spectra import curves as C


def curve_dataset(kind, x, values, names, *, x_label, value_label, name,
                  step, parameters=None, source_info=None, source_path="",
                  prefix="curve", source=""):
    """A curve table as a :class:`MemoryData`, with its channels named and
    the operation that made it recorded (ARPES viewer's ui/viewers/curves.py)."""
    values = np.asarray(values, dtype=float)
    if values.ndim == 1:
        values = values[:, None]
    info = P.record_step(dict(source_info or {}),
                         P.Step(step, dict(parameters or {}),
                                source=source or name))
    info.update(C.curve_info(names, value_label))
    return MemoryData(kind, (np.asarray(x, dtype=float),
                             np.arange(values.shape[1], dtype=float)),
                      values, {"x": x_label, "y": "Channel"},
                      source_label=name, parameters=parameters, prefix=prefix,
                      source_path=source_path, source_info=info)


def unit_of(label):
    """The unit in an axis label, e.g. "Angle, deflector (deg)" -> "deg"."""
    if label and "(" in label and label.rstrip().endswith(")"):
        return label[label.rfind("(") + 1:-1]
    return ""


def full_array(data):
    """The dataset's whole array in memory (a lazy one is read)."""
    scan = data.scan
    values = scan.value4d if data.kind == "spem_4d" and getattr(scan, "value4d", None) is not None \
        else scan.value
    if hasattr(values, "materialise"):
        values = values.materialise()
    return np.asarray(values, dtype=float)
