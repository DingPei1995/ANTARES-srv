"""
tools/curves.py
===============
One-dimensional data -- EDCs and MDCs taken off a viewer -- as tables.

A curve dataset is a table: ``x`` (energy, or angle/momentum for an MDC)
against one or more **channels**, stored ``(n_points, n_channels)``. Its
channel names travel in the metadata, ``info["curve.channels"]``, joined
with ``|``, and what the numbers are in ``info["curve.value_label"]``.

A channel called ``σ <name>`` is the standard deviation of the channel
called ``<name>`` (drawn as error bars).
"""

import numpy as np

SIGMA_PREFIX = "σ "
CHANNEL_SEPARATOR = "|"


# --------------------------------------------------------------------------
# Channel bookkeeping
# --------------------------------------------------------------------------
def channel_names(info, n_channels, kind=""):
    """The channel names recorded with a dataset, or numbered defaults.

    A plain EDC or MDC with no names is one channel called after its kind;
    anything that does not add up (a name list of the wrong length) falls
    back to numbering rather than mislabelling.
    """
    text = str((info or {}).get("curve.channels", "") or "")
    names = [n.strip() for n in text.split(CHANNEL_SEPARATOR)] if text else []
    if len(names) == n_channels and all(names):
        return names
    if n_channels == 1:
        kind = str(kind or (info or {}).get("_kind", "")).upper()
        return [kind if kind in ("EDC", "MDC") else "intensity"]
    return [f"channel {i}" for i in range(n_channels)]


def value_label(info):
    return str((info or {}).get("curve.value_label", "") or "Intensity")


def is_sigma(name):
    return str(name).startswith(SIGMA_PREFIX)


def sigma_name(name):
    return SIGMA_PREFIX + str(name)


def data_channels(names):
    """Indices of the channels that are data rather than uncertainties."""
    return [i for i, name in enumerate(names) if not is_sigma(name)]


def sigma_of(names, index):
    """Index of the uncertainty channel belonging to channel ``index``, or
    None."""
    wanted = sigma_name(names[index])
    for i, name in enumerate(names):
        if name == wanted:
            return i
    return None


def looks_like_counts(values):
    finite = np.asarray(values, dtype=float)
    finite = finite[np.isfinite(finite)]
    return bool(finite.size and finite.min() >= 0
                and np.all(np.abs(finite - np.round(finite)) < 1e-6))


def curve_info(names, value_text):
    """The metadata entries that describe a table's channels."""
    return {"curve.channels": CHANNEL_SEPARATOR.join(str(n) for n in names),
            "curve.value_label": str(value_text)}


def table(x, columns):
    """``(x, values, names)`` from ``[(name, array), ...]``, with the
    table sorted so ``x`` ascends."""
    x = np.asarray(x, dtype=float).reshape(-1)
    names = [str(name) for name, _ in columns]
    values = np.column_stack([np.asarray(col, dtype=float).reshape(-1)
                              for _, col in columns])
    if values.shape[0] != x.size:
        raise ValueError(f"{values.shape[0]} values against {x.size} x points")
    order = np.argsort(x, kind="stable")
    return x[order], values[order], names
