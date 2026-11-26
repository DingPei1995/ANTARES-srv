# -*- coding: utf-8 -*-
"""
Pictures of assets/images for Tk 8.5 (srv12), which reads neither PNG nor JPEG.

PIL (srv12: Pillow 8.4, PyScientific3Root) opens, trims and scales the picture; it is
handed to Tk as a PPM file, the one colour format every Tk version reads. matplotlib's
PNG reader is the fallback when PIL is missing (PNG only).

    photo(master, name, width, height, same_height=False)  -> tk.PhotoImage or None
"""
import os
import tempfile
import tkinter as tk

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGES = os.path.join(ROOT, "assets", "images")
_cache = {}


def _load_rgb(path):
    """-> uint8 array (h, w, 3) on a white background, or None."""
    try:
        from PIL import Image
        image = Image.open(path)
        if image.mode in ("RGBA", "LA", "P"):
            image = image.convert("RGBA")
            white = Image.new("RGBA", image.size, (255, 255, 255, 255))
            white.paste(image, mask=image.split()[3])
            image = white
        return np.asarray(image.convert("RGB"), dtype=np.uint8)
    except ImportError:
        pass
    except Exception:
        return None
    if not path.lower().endswith(".png"):
        return None
    try:
        import matplotlib.image as mpimg
        a = mpimg.imread(path)
        if a.dtype != np.uint8:
            a = (np.clip(a, 0, 1) * 255).astype(np.uint8)
        if a.ndim == 2:
            a = np.stack([a] * 3, axis=-1)
        if a.shape[2] == 4:
            alpha = a[..., 3:4].astype(float) / 255.0
            a = (a[..., :3] * alpha + 255 * (1 - alpha)).astype(np.uint8)
        return a[..., :3]
    except Exception:
        return None


def _trimmed(a):
    """The picture without its white margins (drawings of the same height look the same height)."""
    ink = (a < 236).any(axis=2)
    rows, cols = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    if not len(rows) or not len(cols):
        return a
    return a[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]


def _resize(a, width, height):
    try:
        from PIL import Image
        return np.asarray(Image.fromarray(a).resize((max(1, width), max(1, height)), Image.LANCZOS))
    except ImportError:
        ys = (np.arange(height) * a.shape[0] / float(height)).astype(int)
        xs = (np.arange(width) * a.shape[1] / float(width)).astype(int)
        return a[ys][:, xs]


def scaled_array(name, width, height, same_height=False):
    """The picture as an RGB array, scaled as upstream's synoptic.picture() does."""
    a = _load_rgb(os.path.join(IMAGES, name.lower()))
    if a is None:
        return None
    h0, w0 = a.shape[:2]
    if same_height:
        a = _trimmed(a)
        h0, w0 = a.shape[:2]
        w = int(round(w0 * height / float(h0)))
        if w > 3 * width:
            scale = min(3.0 * width / w0, height / float(h0))
            return _resize(a, int(w0 * scale), int(h0 * scale))
        return _resize(a, w, height)
    scale = min(width / float(w0), height / float(h0))
    return _resize(a, max(1, int(w0 * scale)), max(1, int(h0 * scale)))


def photo_from_array(master, a):
    """An RGB uint8 array -> tk.PhotoImage (through a PPM file: Tk 8.5 reads it)."""
    a = np.ascontiguousarray(a[..., :3], dtype=np.uint8)
    h, w = a.shape[:2]
    fd, path = tempfile.mkstemp(suffix=".ppm")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(b"P6\n%d %d\n255\n" % (w, h))
            fh.write(a.tobytes())
        return tk.PhotoImage(master=master, file=path)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def photo(master, name, width, height, same_height=False):
    """Scaled picture from assets/images as a tk.PhotoImage, or None."""
    if not name:
        return None
    key = (str(master.winfo_toplevel()), name.lower(), width, height, same_height)
    if key not in _cache:
        a = scaled_array(name, width, height, same_height)
        _cache[key] = None if a is None else photo_from_array(master, a)
    return _cache[key]


def clear():
    """Forget the pictures (call before the Tk root is destroyed: no Tk call at interpreter exit)."""
    _cache.clear()
