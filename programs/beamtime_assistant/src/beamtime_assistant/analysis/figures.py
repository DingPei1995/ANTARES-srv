"""The pictures of the judgments (PNG), for the window and for a model that can look at images.

Matplotlib with the Agg canvas (no window); numbers on the axes in the standard format
(axes.formatter.use_locale stays False).
"""
from __future__ import annotations

import io
import math

import numpy as np


def _figure(w_in: float, h_in: float):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    fig = Figure(figsize=(w_in, h_in), dpi=100)
    FigureCanvasAgg(fig)
    return fig


def _png(fig, path: str | None) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    data = buf.getvalue()
    if path:
        with open(path, "wb") as fh:
            fh.write(data)
    return data


def _extent(x, y):
    return [float(x[0]), float(x[-1]), float(y[0]), float(y[-1])]


#: How ARPES viewer draws ANTARES spatial scans (its loader/beamlines/antares.py, ANTARES_REVERSED), so that a SPEM
#: picture here looks like the same scan there: ST / PIX across, SZ / PIY up; ST, SZ and PIX reversed.
_REVERSED = {"st": True, "sz": True, "pix": True, "piy": False}
_HORIZONTAL, _VERTICAL = ("st", "pix"), ("sz", "piy")


def _stage(label) -> str | None:
    text = str(label or "").split("(")[0].strip().lower()
    for ch in " -_./":
        text = text.replace(ch, "")
    return text if text in _REVERSED else None


def spatial_orientation(x_label, y_label) -> tuple[bool, bool, bool]:
    """(swap, invert_x, invert_y) of a picture of a scan of x_label x y_label, as ARPES viewer."""
    s1, s2 = _stage(x_label), _stage(y_label)
    if s1 in _HORIZONTAL and s2 in _VERTICAL:
        return False, _REVERSED[s1], _REVERSED[s2]
    if s1 in _VERTICAL and s2 in _HORIZONTAL:
        return True, _REVERSED[s2], _REVERSED[s1]
    return False, False, False


def _limits(ax, inv_x: bool, inv_y: bool):
    for get, put, inv in ((ax.get_xlim, ax.set_xlim, inv_x), (ax.get_ylim, ax.set_ylim, inv_y)):
        lo, hi = sorted(get())
        put((hi, lo) if inv else (lo, hi))


def position_figure(j: dict, path: str | None = None) -> bytes:
    f = j["_figure"]
    fig = _figure(10.5, 3.6)
    titles = ("SPEM measured", "reference where the model puts it", "reference, best shift")
    imgs = (f["measured"], f["ref_model"], f["ref_best"])
    swap, inv_x, inv_y = spatial_orientation(f["x_axis"], f["y_axis"])
    across, up = (f["y_axis"], f["x_axis"]) if swap else (f["x_axis"], f["y_axis"])
    for i, (t, im) in enumerate(zip(titles, imgs)):
        ax = fig.add_subplot(1, 3, i + 1)
        im = np.asarray(im, float)                      # im[ix, iy]
        if swap:
            ax.imshow(im, origin="lower", extent=_extent(f["y"], f["x"]), aspect="auto",
                      cmap="gray" if i else "inferno")
        else:
            ax.imshow(im.T, origin="lower", extent=_extent(f["x"], f["y"]), aspect="auto",
                      cmap="gray" if i else "inferno")
        ax.set_xlabel(across)
        if i == 0:
            ax.set_ylabel(up)
        ax.set_title(t, fontsize=9)
        if f["found_xy"] and i in (0, 2):
            ax.plot([f["found_xy"].get(across)], [f["found_xy"].get(up)], "c+", ms=14, mew=2)
        _limits(ax, inv_x, inv_y)
    fig.suptitle(f"{j['target']}: {j['verdict']} — shift {j['shift_um']:.0f} µm, match {j['match_score']:.2f}, "
                 f"peak ratio {j['peak_ratio']:.2f} ({j['reference']})", fontsize=10)
    return _png(fig, path)


def focus_figure(j: dict, path: str | None = None) -> bytes:
    f = j["_figure"]
    fig = _figure(9.0, 3.6)
    ax = fig.add_subplot(1, 2, 1)
    ax.imshow(np.asarray(f["image"], float).T, origin="lower", extent=_extent(f["optic"], f["y"]), aspect="auto",
              cmap="inferno")
    ax.axvline(f["best"], color="c", lw=1.5)
    ax.set_xlabel(j["optic_axis"])
    ax.set_ylabel(f["y_axis"])
    ax.set_title("focus scan", fontsize=9)
    ax = fig.add_subplot(1, 2, 2)
    ax.plot(f["optic"], f["sharp"], "o-", ms=3)
    ax.axvline(f["best"], color="c", lw=1.5, label=f"best {f['best']:.4f}")
    if j.get("current_optic") is not None:
        ax.axvline(j["current_optic"], color="0.5", ls="--", lw=1, label="now")
    if j.get("model_optic") is not None:
        ax.axvline(j["model_optic"], color="g", ls=":", lw=1, label="model")
    ax.set_xlabel(j["optic_axis"])
    ax.set_ylabel("edge sharpness")
    ax.legend(fontsize=8)
    fig.suptitle(f"focus: {j['verdict']} — edge width {j.get('edge_width_um')} µm", fontsize=10)
    return _png(fig, path)


def orientation_figure(j: dict, path: str | None = None) -> bytes:
    f = j["_figure"]
    fig = _figure(10.0, 4.4)
    ax = fig.add_subplot(1, 2, 1)
    ax.imshow(np.asarray(f["img"], float).T, origin="lower", extent=_extent(f["x"], f["y"]), cmap="inferno",
              aspect="equal")
    c, r = f["c"], f["rmax"]
    colours = {"A": "red", "B": "deepskyblue"}
    for fam in f["families"]:
        for a in fam["axes_deg"]:
            t = math.radians(a)
            ax.plot([c[0] - r * math.cos(t), c[0] + r * math.cos(t)], [c[1] - r * math.sin(t), c[1] + r * math.sin(t)],
                    color=colours[fam["family"]], lw=1.0, alpha=0.9)
    t = math.radians(f["slit"])
    ax.plot([c[0] - r * math.cos(t), c[0] + r * math.cos(t)], [c[1] - r * math.sin(t), c[1] + r * math.sin(t)],
            color="white", ls="--", lw=1.5, label="slit now")
    ax.plot([c[0]], [c[1]], "w+", ms=12, mew=2)
    ax.set_xlabel("k along plate x (1/Å)")
    ax.set_ylabel("k along plate y (1/Å)")
    ax.legend(fontsize=8, loc="lower right")
    ax.set_title("constant energy, plate frame: A red, B blue", fontsize=9)
    ax = fig.add_subplot(1, 2, 2)
    ax.plot(f["psis"], f["mirror"])
    for fam in f["families"]:
        for a in fam["axes_deg"]:
            ax.axvline(a, color=colours[fam["family"]], lw=0.8)
    ax.axvline(f["slit"], color="0.4", ls="--", lw=1)
    ax.set_xlabel("mirror line angle on the plate (deg)")
    ax.set_ylabel("mirror match")
    fig.suptitle(f"orientation: {j['verdict']} — {j['symmetry']}-fold, score {j['symmetry_score']:.2f}", fontsize=10)
    return _png(fig, path)


FIGURES = {"position": position_figure, "focus": focus_figure, "orientation": orientation_figure}


def figure(j: dict, path: str | None = None) -> bytes:
    return FIGURES[j["judgment"]](j, path)
