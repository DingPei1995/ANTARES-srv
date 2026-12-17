"""ExportDialog and framed image rendering extracted from ui.viewers.widgets."""
from __future__ import annotations

import os
import weakref

import numpy as np
import pyqtgraph as pg
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QLabel, QDoubleSpinBox, QCheckBox, QPushButton,
                             QComboBox, QSpinBox, QDialog, QTabWidget,
                             QFormLayout, QLineEdit, QFileDialog, QMessageBox)

from arpes_viewer.tools.output import colormaps, export
from arpes_viewer.ui.viewers.plot_tools import draw_guides, guides_of



# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------
def _qimage_to_rgba(image: QImage) -> np.ndarray:
    """A QImage as an (h, w, 4) uint8 array, so the writing is done by PIL
    for every format rather than depending on which Qt image plugins the
    machine happens to have."""
    image = image.convertToFormat(QImage.Format_RGBA8888)
    width, height = image.width(), image.height()
    buffer = image.constBits()
    # byteCount() was renamed sizeInBytes() in Qt 5.10; both are around in
    # the wild, so ask for whichever this build has.
    size = (image.sizeInBytes() if hasattr(image, "sizeInBytes")
            else image.byteCount())
    buffer.setsize(int(size))
    array = np.frombuffer(buffer, dtype=np.uint8).reshape(height,
                                                          image.bytesPerLine() // 4, 4)
    return np.array(array[:, :width, :], copy=True)


def render_framed(rgba: np.ndarray, *, x_range, y_range, x_label: str = "",
                  y_label: str = "", font_px: float = 0.0, line_width: float = 0.0,
                  invert_x: bool = False, invert_y: bool = False,
                  background=(255, 255, 255)) -> np.ndarray:
    """Put the rendered data inside a drawn axis frame, at the same pixel
    scale.

    The axes are drawn here rather than screen-grabbed from the panel: a
    grab is only ever as sharp as the window, whereas this draws the frame,
    the ticks and the text at the export's own size. It uses the same tick
    machinery as the EPS export (:func:`export.tick_values`), so a
    framed PNG and the vector axes beside it carry identical ticks.

    ``rgba`` becomes the inside of the box, unchanged; the returned array is
    larger by the margins the labels need.
    """
    rgba = np.asarray(rgba, dtype=np.uint8)
    box_h, box_w = rgba.shape[0], rgba.shape[1]
    if font_px <= 0:
        # Legible at any export size: bigger pictures get proportionally
        # bigger type rather than 9-pt text lost in a 3000-px image.
        font_px = max(11.0, round(min(box_w, box_h) / 34.0))
    if line_width <= 0:
        line_width = max(1.0, font_px / 8.0)

    font = QFont("Helvetica")
    font.setPixelSize(int(round(font_px)))
    metrics = QFontMetricsF(font)

    def text_width(text: str) -> float:
        # QFontMetrics.width() is deprecated from Qt 5.11 in favour of
        # horizontalAdvance(); both exist somewhere in the versions this has
        # to run on, so prefer the newer name where it is there.
        if hasattr(metrics, "horizontalAdvance"):
            return metrics.horizontalAdvance(text)
        return metrics.width(text)

    x_ticks, x_step = export.tick_values(*x_range, target=5)
    y_ticks, y_step = export.tick_values(*y_range, target=5)
    x_texts = [export.tick_format(x_step) % v for v in x_ticks]
    y_texts = [export.tick_format(y_step) % v for v in y_ticks]

    gap = 0.4 * font_px
    text_h = metrics.height()
    left = int(round(gap * 2 + max([text_width(t) for t in y_texts] or [0])
                     + (text_h * 1.2 if y_label else 0)))
    bottom = int(round(gap * 2 + text_h + (text_h * 1.1 if x_label else 0)))
    top = int(round(text_h * 0.6))
    right = int(round(max(text_h * 0.6,
                          (text_width(x_texts[-1]) / 2 if x_texts else 0))))

    image = QImage(left + box_w + right, top + box_h + bottom,
                   QImage.Format_RGBA8888)
    image.fill(QColor(*background))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.TextAntialiasing, True)
    painter.setFont(font)

    # The buffer must outlive the QImage wrapping it -- a temporary here
    # would be collected while Qt is still reading from it.
    buffer = np.ascontiguousarray(rgba)
    data = QImage(buffer.data, box_w, box_h, box_w * 4, QImage.Format_RGBA8888)
    painter.drawImage(left, top, data)

    pen = QPen(QColor(0, 0, 0))
    pen.setWidthF(line_width)
    painter.setPen(pen)
    painter.drawRect(left, top, box_w, box_h)

    x0, x1 = float(min(x_range)), float(max(x_range))
    y0, y1 = float(min(y_range)), float(max(y_range))
    tick = max(3.0, font_px * 0.45)

    def to_px(value):
        frac = (value - x0) / (x1 - x0) if x1 > x0 else 0.0
        return left + (1.0 - frac if invert_x else frac) * box_w

    def to_py(value):
        frac = (value - y0) / (y1 - y0) if y1 > y0 else 0.0
        # screen y grows downward, so an un-inverted axis counts from the bottom
        return top + (frac if invert_y else 1.0 - frac) * box_h

    for value, text in zip(x_ticks, x_texts):
        x = to_px(value)
        painter.drawLine(int(x), top + box_h, int(x), int(top + box_h - tick))
        painter.drawLine(int(x), top, int(x), int(top + tick))
        painter.drawText(int(round(x - text_width(text) / 2)),
                         int(round(top + box_h + gap + metrics.ascent())), text)
    for value, text in zip(y_ticks, y_texts):
        y = to_py(value)
        painter.drawLine(left, int(y), int(left + tick), int(y))
        painter.drawLine(left + box_w, int(y), int(left + box_w - tick), int(y))
        painter.drawText(int(round(left - gap - text_width(text))),
                         int(round(y + metrics.ascent() / 2 - 1)), text)

    if x_label:
        painter.drawText(
            int(round(left + box_w / 2 - text_width(x_label) / 2)),
            int(round(top + box_h + gap + metrics.ascent() + text_h)), x_label)
    if y_label:
        painter.save()
        painter.translate(gap + metrics.ascent(), top + box_h / 2)
        painter.rotate(-90)
        painter.drawText(int(round(-text_width(y_label) / 2)), 0, y_label)
        painter.restore()
    painter.end()
    return _qimage_to_rgba(image)


#: The data tab's formats: (label, code, extension, file-dialog filter).
DATA_FORMATS = (
    (".nxs -- reopened by this program", "nxs", ".nxs", "NeXus files (*.nxs)"),
    ("Igor text (.itx)", "itx", ".itx", "Igor text (*.itx)"),
    ("Igor binary wave (.ibw)", "ibw", ".ibw", "Igor binary wave (*.ibw)"),
)


class ExportDialog(QDialog):
    """The one place a panel is written out from.

    Three tabs, because a figure is assembled from three different files and
    they must agree with one another:

    * **Data** -- the numbers: a .nxs reopenable here, or Igor .itx/.ibw.
    * **Image** -- what is drawn, at a chosen pixel size, with or without
      the axes around it.
    * **Axes (.eps)** -- the frame and its annotation as vector PostScript,
      nothing inside, to edit in Illustrator with the image placed in the
      box.

    All three cover the same region -- whatever the panel is showing, which
    is the data itself unless it has been zoomed -- so an axes-only EPS
    always matches the image meant to go inside it. That is the whole reason
    these live in one dialog instead of three menu entries.
    """

    TAB_DATA, TAB_IMAGE, TAB_AXES = 0, 1, 2

    def __init__(self, view, page: int = 0):
        super().__init__(view.window())
        # Weakly, and through a property: the panel keeps a reference to this
        # dialog while it is open, so a strong one back would be a reference
        # cycle -- and a cycle of Qt objects is destroyed whenever the
        # garbage collector happens to run, which is how pyqtgraph gets torn
        # down in the middle of one of its own calls.
        self._view_ref = weakref.ref(view)
        self.setWindowTitle("Export")
        self.setModal(False)
        self.resize(430, 470)

        layout = QVBoxLayout(self)

        header = QLabel("All three exports cover what the panel is showing:")
        header.setWordWrap(True)
        layout.addWidget(header)

        self.range_label = QLabel("")
        self.range_label.setWordWrap(True)
        self.range_label.setStyleSheet("color: #667ea1;")
        layout.addWidget(self.range_label)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_data_tab(), "Data (.nxs, Igor)")
        self.tabs.addTab(self._build_image_tab(), "Image")
        self.tabs.addTab(self._build_axes_tab(), "Axes (.eps)")
        self.tabs.setCurrentIndex(int(page))
        self.tabs.currentChanged.connect(lambda *_: self._refresh())
        layout.addWidget(self.tabs, 1)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        self.save_button = QPushButton("Save...")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.save)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        buttons.addStretch(1)
        buttons.addWidget(self.save_button)
        buttons.addWidget(close)
        layout.addLayout(buttons)

        # Both size pairs start at the shape on screen rather than at the
        # spin boxes' defaults.
        self._width_changed()
        self._eps_width_changed()

    @property
    def view(self):
        return self._view_ref()

    # -- the tabs ---------------------------------------------------------
    def _build_data_tab(self):
        page = QWidget()
        form = QFormLayout(page)
        self.name_edit = QLineEdit(self.view.export_name())
        self.name_edit.setToolTip("The dataset's name inside the file, and "
                                  "what the list shows when it is reopened.")
        form.addRow("Dataset name", self.name_edit)
        self.data_format_combo = QComboBox()
        for label, _code, _ext, _filter in DATA_FORMATS:
            self.data_format_combo.addItem(label)
        self.data_format_combo.setToolTip(
            "The .nxs is read back by this program. The Igor files open in "
            "Igor Pro with the axes scaled, the units set and the metadata "
            "in the wave note.")
        form.addRow("Format", self.data_format_combo)
        note = QLabel(
            "Writes the panel's array, both axes with their labels and this "
            "file's metadata: as a .nxs this program reads back as a dataset "
            "of its own, or for Igor Pro.")
        note.setWordWrap(True)
        form.addRow(note)
        self.data_shape_label = QLabel("")
        form.addRow("Size", self.data_shape_label)
        return page

    def _build_image_tab(self):
        page = QWidget()
        form = QFormLayout(page)
        self.format_combo = QComboBox()
        for label, _, _, _ in export.IMAGE_FORMATS:
            self.format_combo.addItem(label)
        form.addRow("Format", self.format_combo)

        self.width_box = QSpinBox()
        self.width_box.setRange(16, 20000)
        self.width_box.setValue(1600)
        self.width_box.setSingleStep(100)
        self.height_box = QSpinBox()
        self.height_box.setRange(16, 20000)
        self.height_box.setValue(1200)
        self.keep_aspect = QCheckBox("Keep the picture's proportions")
        self.keep_aspect.setToolTip(
            "The height follows the width at the shape the panel is drawn at "
            "-- the data's own shape when the ratio is locked. Untick it only "
            "to stretch the export deliberately.")
        self.keep_aspect.setChecked(True)
        self.width_box.valueChanged.connect(self._width_changed)
        self.keep_aspect.toggled.connect(self._width_changed)
        form.addRow("Width (px)", self.width_box)
        form.addRow("Height (px)", self.height_box)
        form.addRow("", self.keep_aspect)

        self.dpi_box = QSpinBox()
        self.dpi_box.setRange(36, 2400)
        self.dpi_box.setValue(300)
        self.dpi_box.setToolTip(
            "Written into the file as metadata: the pixel count is what is "
            "set above, this is how big a layout program places it.")
        form.addRow("Resolution (dpi)", self.dpi_box)

        self.with_axes = QCheckBox("Include the axes, ticks and labels")
        self.with_axes.setChecked(True)
        self.with_axes.setToolTip(
            "Off gives the coloured data alone, the exact size set above and "
            "with everything outside the data transparent -- which is what "
            "goes inside the box of the .eps axes.")
        self.with_axes.toggled.connect(lambda *_: self._refresh())
        form.addRow("", self.with_axes)

        self.smooth_export = QCheckBox("Interpolate between data points")
        self.smooth_export.setChecked(bool(getattr(self.view, "_smooth_on", False)))
        self.smooth_export.setToolTip(
            "Follows the panel's Smooth box by default. Off draws each "
            "measured point as a hard rectangle, which is the honest choice "
            "for a coarse scan.")
        form.addRow("", self.smooth_export)
        self.with_guides = QCheckBox("Include the Plot tools guides")
        self.with_guides.setChecked(True)
        self.with_guides.setToolTip(
            "Draw the guide lines and labels added with Plot tools on the "
            "image, as they are on screen.")
        self.with_guides.setVisible(bool(guides_of(self.view)))
        form.addRow("", self.with_guides)
        self.with_zone = QCheckBox("Include the Brillouin zone")
        self.with_zone.setChecked(True)
        self.with_zone.setToolTip("Draw the zone shown on the panel, and its "
                                  "labelled points, on the image.")
        self.with_zone.setVisible(self._zone() is not None)
        form.addRow("", self.with_zone)

        self.image_size_label = QLabel("")
        self.image_size_label.setWordWrap(True)
        form.addRow("File", self.image_size_label)
        return page

    def _build_axes_tab(self):
        page = QWidget()
        form = QFormLayout(page)
        note = QLabel(
            "Frame, ticks and labels only. The image export (axes off) drops "
            "into the empty box this reports.")
        note.setWordWrap(True)
        form.addRow(note)

        self.eps_width = QDoubleSpinBox()
        self.eps_width.setRange(5.0, 500.0)
        self.eps_width.setValue(80.0)
        self.eps_width.setSuffix(" mm")
        self.eps_height = QDoubleSpinBox()
        self.eps_height.setRange(5.0, 500.0)
        self.eps_height.setValue(60.0)
        self.eps_height.setSuffix(" mm")
        self.eps_keep_aspect = QCheckBox("Keep the picture's proportions")
        self.eps_keep_aspect.setChecked(True)
        self.eps_width.valueChanged.connect(self._eps_width_changed)
        self.eps_keep_aspect.toggled.connect(self._eps_width_changed)
        form.addRow("Box width", self.eps_width)
        form.addRow("Box height", self.eps_height)
        form.addRow("", self.eps_keep_aspect)

        self.eps_font = QDoubleSpinBox()
        self.eps_font.setRange(3.0, 40.0)
        self.eps_font.setValue(9.0)
        self.eps_font.setSuffix(" pt")
        form.addRow("Font size", self.eps_font)
        self.eps_line = QDoubleSpinBox()
        self.eps_line.setRange(0.1, 5.0)
        self.eps_line.setSingleStep(0.1)
        self.eps_line.setValue(0.8)
        self.eps_line.setSuffix(" pt")
        form.addRow("Line width", self.eps_line)
        self.eps_minor = QSpinBox()
        self.eps_minor.setRange(0, 9)
        self.eps_minor.setValue(1)
        self.eps_minor.setToolTip("Minor ticks between each pair of labelled ones.")
        form.addRow("Minor ticks", self.eps_minor)
        self.eps_inward = QCheckBox("Ticks inside the box")
        self.eps_inward.setChecked(True)
        form.addRow("", self.eps_inward)
        self.eps_zone = QCheckBox("Draw the Brillouin zone in the box")
        self.eps_zone.setChecked(True)
        self.eps_zone.setToolTip(
            "The zone shown on the panel and its labelled points, as vector "
            "lines in the box: the axes and the zone in one file, for the "
            "image to go under.")
        self.eps_zone.setVisible(self._zone() is not None)
        form.addRow("", self.eps_zone)
        return page

    def _zone(self):
        """The Brillouin zone drawn on the panel, or None."""
        state = getattr(self.view, "bz_overlay_state", None)
        return state() if callable(state) else None

    def _zone_paths(self):
        """The zone as ``axes_eps``'s ``paths`` and ``points``."""
        state = self._zone() or {}
        paths = []
        from arpes_viewer.tools.crystal.bz2d import unique_edges
        for layer in (state.get("layers") or {}).values():
            for (x0, y0), (x1, y1) in unique_edges(layer["polygons"]):
                paths.append(([x0, x1], [y0, y1], layer.get("color", "#39c2ff"),
                              0.8 * float(layer.get("width", 1.4))))
        return paths, [tuple(label) for label in state.get("labels") or []]

    # -- state ------------------------------------------------------------
    def ranges(self):
        return self.view.export_ranges()

    def _aspect(self) -> float:
        """Height / width of the export.

        Asked of the panel (:meth:`_InteractiveImageBase.export_aspect`): a
        locked ratio gives the data's own shape, an unlocked one the shape
        the panel is drawn at. Never the window's shape -- an export must not
        change proportions because a window was dragged wider.
        """
        return self.view.export_aspect()

    def _width_changed(self, *_):
        if self.keep_aspect.isChecked():
            self.height_box.blockSignals(True)
            self.height_box.setValue(max(16, int(round(self.width_box.value()
                                                        * self._aspect()))))
            self.height_box.blockSignals(False)
        self.height_box.setEnabled(not self.keep_aspect.isChecked())
        self._refresh()

    def _eps_width_changed(self, *_):
        if self.eps_keep_aspect.isChecked():
            self.eps_height.blockSignals(True)
            self.eps_height.setValue(max(5.0, self.eps_width.value() * self._aspect()))
            self.eps_height.blockSignals(False)
        self.eps_height.setEnabled(not self.eps_keep_aspect.isChecked())
        self._refresh()

    def _refresh(self):
        (x0, x1), (y0, y1) = self.ranges()
        xl = self.view.x_label or "x"
        yl = self.view.y_label or "y"
        self.range_label.setText(f"{xl}: {x0:.6g} to {x1:.6g}\n{yl}: {y0:.6g} to {y1:.6g}")
        cropped = self._cropped()
        if cropped is not None:
            array = cropped[0]
            self.data_shape_label.setText(f"{array.shape[0]} x {array.shape[1]} points")
        self.image_size_label.setText(
            f"{self.width_box.value()} x {self.height_box.value()} px of data"
            + (", plus the margins the labels need" if self.with_axes.isChecked()
               else ", transparent outside the data"))

    def _cropped(self):
        """The panel's arrays restricted to what is on screen. Unzoomed that
        is all of it; zoomed in, the .nxs holds the part being looked at,
        like the other two exports."""
        arrays = self.view.export_arrays()
        if arrays is None or arrays[0] is None:
            return None
        array, xaxis, yaxis = arrays
        array = np.asarray(array, dtype=float)
        xaxis, yaxis = np.asarray(xaxis, dtype=float), np.asarray(yaxis, dtype=float)
        (x0, x1), (y0, y1) = self.ranges()
        keep_x = (xaxis >= min(x0, x1)) & (xaxis <= max(x0, x1))
        keep_y = (yaxis >= min(y0, y1)) & (yaxis <= max(y0, y1))
        if not keep_x.any() or not keep_y.any():
            return array, xaxis, yaxis
        return array[np.ix_(keep_x, keep_y)], xaxis[keep_x], yaxis[keep_y]

    # -- writing ----------------------------------------------------------
    def _ask_path(self, title, suffix, file_filter):
        stem = "".join(ch for ch in self.view.export_name()
                       if ch.isalnum() or ch in "._- ") or "export"
        folder = os.path.dirname(self.view.export_source_path or "") or os.getcwd()
        path, _ = QFileDialog.getSaveFileName(self, title,
                                              os.path.join(folder, stem + suffix),
                                              file_filter)
        if not path:
            return None
        if not path.lower().endswith(suffix.lower()):
            path += suffix
        return path

    def save(self):
        index = self.tabs.currentIndex()
        try:
            if index == self.TAB_DATA:
                return self.save_dataset()
            if index == self.TAB_IMAGE:
                return self.save_image()
            return self.save_axes()
        except (OSError, PermissionError, ValueError) as exc:
            QMessageBox.warning(self, "Export", f"Could not write the file:\n{exc}")
            return None

    def save_dataset(self, path: str = None):
        cropped = self._cropped()
        if cropped is None:
            return None
        array, xaxis, yaxis = cropped
        _label, code, ext, file_filter = DATA_FORMATS[
            max(0, self.data_format_combo.currentIndex())]
        path = path or self._ask_path("Export data", ext, file_filter)
        if path is None:
            return None
        if code != "nxs" and not path.lower().endswith(ext):
            path += ext
        name = self.name_edit.text().strip() or self.view.export_name()
        info = dict(self.view.export_info or {})
        info.update({"export.source": os.path.basename(self.view.export_source_path or ""),
                     "export.panel": self.view.export_title or "",
                     "export.region": "%.6g..%.6g, %.6g..%.6g" % (
                         *self.ranges()[0], *self.ranges()[1])})
        item = {
            "name": name, "kind": "cut", "axes": (xaxis, yaxis),
            "labels": {"x": self.view.x_label or "x", "y": self.view.y_label or "y"},
            "value": array, "info": info, "motors": {}}
        if code == "nxs":
            save_dataset(path, [item])
        else:
            from arpes_viewer.tools.output import igor
            igor.write_datasets(path, [item], code)
        self.status.setText(f"Wrote {os.path.basename(path)} "
                            f"({array.shape[0]} x {array.shape[1]} points).")
        return path

    def rendered(self) -> np.ndarray:
        """The image as it will be written, framed or not."""
        arrays = self.view.export_arrays()
        if arrays is None or arrays[0] is None:
            raise ValueError("nothing displayed to export")
        array, xaxis, yaxis = arrays
        x_range, y_range = self.ranges()
        rgba = export.render_rgba(
            array, xaxis, yaxis, x_range=x_range, y_range=y_range,
            lut=self.view.export_lut(), levels=getattr(self.view, "_levels", None),
            gamma=getattr(self.view, "_gamma", 1.0),
            width=self.width_box.value(), height=self.height_box.value(),
            interpolate=self.smooth_export.isChecked(),
            invert_x=self.view.axis_inverted(0), invert_y=self.view.axis_inverted(1))
        guides = guides_of(self.view)
        if guides and self.with_guides.isChecked():
            # Line widths as on screen, scaled with the picture: a 1.5 px
            # line on a 3000 px export would vanish.
            shown = self.view.view_box.sceneBoundingRect().width()
            rgba = draw_guides(
                rgba, guides, x_range=x_range, y_range=y_range,
                invert_x=self.view.axis_inverted(0),
                invert_y=self.view.axis_inverted(1),
                scale=max(1.0, self.width_box.value() / max(shown, 1.0)))
        if self.with_zone.isChecked() and self._zone() is not None:
            shown = self.view.view_box.sceneBoundingRect().width()
            from arpes_viewer.ui.viewers.controls import draw_zone
            rgba = draw_zone(rgba, self._zone(), x_range=x_range, y_range=y_range,
                             invert_x=self.view.axis_inverted(0),
                             invert_y=self.view.axis_inverted(1),
                             scale=max(1.0, self.width_box.value() / max(shown, 1.0)))
        if not self.with_axes.isChecked():
            return rgba
        return render_framed(rgba, x_range=x_range, y_range=y_range,
                             x_label=self.view.x_label or "",
                             y_label=self.view.y_label or "",
                             invert_x=self.view.axis_inverted(0),
                             invert_y=self.view.axis_inverted(1))

    def save_image(self, path: str = None):
        label, suffix, pil_format, alpha = export.IMAGE_FORMATS[
            self.format_combo.currentIndex()]
        path = path or self._ask_path("Export image", suffix,
                                      f"{pil_format} (*{suffix})")
        if path is None:
            return None
        rgba = self.rendered()
        export.write_image(path, rgba, pil_format=pil_format,
                               keep_alpha=alpha, dpi=self.dpi_box.value())
        self.status.setText(f"Wrote {os.path.basename(path)} "
                            f"({rgba.shape[1]} x {rgba.shape[0]} px).")
        return path

    def save_axes(self, path: str = None):
        path = path or self._ask_path("Export axes", ".eps", "EPS (*.eps)")
        if path is None:
            return None
        x_range, y_range = self.ranges()
        box = export.axes_eps(
            path, x_range=x_range, y_range=y_range,
            x_label=self.view.x_label or "", y_label=self.view.y_label or "",
            width_mm=self.eps_width.value(), height_mm=self.eps_height.value(),
            font_size=self.eps_font.value(), line_width=self.eps_line.value(),
            minor_ticks=self.eps_minor.value(),
            ticks_inward=self.eps_inward.isChecked(),
            invert_x=self.view.axis_inverted(0), invert_y=self.view.axis_inverted(1),
            **(dict(zip(("paths", "points"), self._zone_paths()))
               if self.eps_zone.isChecked() and self._zone() is not None else {}))
        self.status.setText(
            f"Wrote {os.path.basename(path)}. Place the image (axes off) at "
            f"x {box['x']:.1f} pt, y {box['y']:.1f} pt, "
            f"{box['width']:.1f} x {box['height']:.1f} pt -- the empty box.")
        return box
