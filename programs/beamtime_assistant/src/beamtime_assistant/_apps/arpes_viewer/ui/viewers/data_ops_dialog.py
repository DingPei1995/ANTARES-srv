"""SwapAxesDialog and DataOperationsDialog extracted from ui.viewers.windows."""

import os

import numpy as np
import pyqtgraph as pg
from PyQt5.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QPainterPath
from arpes_viewer.ui.common import jobs, placement
from arpes_viewer.ui.common.screen import fits_screen
from arpes_viewer.ui.viewers.functions_menu import FunctionsMenuMixin
from PyQt5.QtWidgets import (QWidget, QMainWindow, QVBoxLayout, QHBoxLayout,
                              QLabel, QPushButton, QFileDialog, QMessageBox,
                              QComboBox, QCheckBox, QDialog, QFormLayout,
                              QDoubleSpinBox, QSpinBox, QDialogButtonBox,
                              QApplication, QLineEdit, QInputDialog, QMenu,
                              QTableWidget, QTableWidgetItem, QHeaderView,
                              QScrollArea, QFrame, QGraphicsPathItem,
                              QTabWidget, QRadioButton, QGroupBox, QStackedWidget,
                              QProgressDialog)

from arpes_viewer.tools.processing.analysis import (arbitrary_cut, fit_feature, fs_correction,
                                                    offset_per_channel)
from arpes_viewer.tools.spectra.fermi import (PARAMETERS, PARAMETER_LABELS, K_B, levels_along,
                                 initial_guess, fermi_edge_model,
                                 fit_fermi_edge, fit_channels, divide_fermi,
                                 measured_channels, plan_channel_fit,
                                 channel_fit_error)
from arpes_viewer.tools.processing.dataops import (truncate, self_normalize, compress,
                                      swap_axes,
                                      ARRAY_AXES, CONSTRUCTOR_AXES,
                                      normalise_presets)
from arpes_viewer.loader.cubecache import CubeCache
from arpes_viewer.loader.scan import CUBE_KINDS, CURVE_KINDS, MOMENTUM_KINDS, energy_slot

from arpes_viewer.ui.viewers.cursorlink import CursorLink
from arpes_viewer.ui.viewers.widgets import (SpatialImageView, FrameImageView, ImagePanel,
                                FrameWindow, KMapData, MemoryData,
                                _SliceControl, ViewOptionsBar, apply_colormap,
                                separator, section_label, scroll_strip,
                                strip_stock_menu, add_button, ButtonRow,
                                DragBox, _menu_action,
                                AXIS_COLORS, COLORMAP_NAMES)




# --------------------------------------------------------------------------
# Bulk operations on the datasets picked in the launcher
# --------------------------------------------------------------------------
def swapped_dataset(data, name: str, first: int, second: int):
    """A new dataset: ``data`` with its array axes ``first`` and ``second``
    exchanged (see :func:`tools.processing.dataops.swap_axes`), named
    ``name [swap a-b]``."""
    scan = data.scan
    slots = ARRAY_AXES.get(data.kind)
    if not slots:
        raise ValueError(f"a {data.kind} has no axes to swap")
    values = scan.value4d if data.kind == "spem_4d" else scan.value
    if hasattr(values, "materialise"):
        values = values.materialise()
    axes = [np.asarray(getattr(scan, slot), dtype=float) for slot in slots]
    values, axes, labels = swap_axes(values, axes, first, second,
                                     labels=dict(scan.labels or {}), slots=slots)
    by_slot = dict(zip(slots, axes))
    order = CONSTRUCTOR_AXES.get(data.kind, slots)
    names = [str((scan.labels or {}).get(slot) or slot).split(" (")[0] for slot in slots]
    return MemoryData(
        data.kind, tuple(by_slot[slot] for slot in order), np.asarray(values, dtype=float),
        labels, source_label=f"{name} [swap {names[first]}-{names[second]}]",
        parameters={"axes": f"{slots[first]}<->{slots[second]}"}, prefix="swap",
        source_path=getattr(data, "path", ""), source_info=dict(scan.info or {}),
        source_motors=dict(getattr(scan, "fourd_info", {}) or {}))


class SwapAxesDialog(QDialog):
    """**Swap axes...** (tool panel, Datasets box): pick two axes of the
    selected dataset; **Swap** lists a copy with the two exchanged -- the
    data, the axis values and their titles. The original stays as it was."""

    datasetCreated = pyqtSignal(object)

    def __init__(self, data, name: str, parent=None):
        super().__init__(parent)
        self.data, self.name = data, name
        self.setWindowTitle("Swap axes")
        scan = data.scan
        self.slots = ARRAY_AXES.get(data.kind, ())
        layout = QVBoxLayout(self)
        intro = QLabel(f"<b>{name}</b> ({data.kind}): choose two axes to exchange. "
                       "A copy is added to the list; tools then read the axes "
                       "in their new places.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        self.boxes = []
        for text in ("Axis", "with"):
            box = QComboBox()
            for slot in self.slots:
                axis = np.asarray(getattr(scan, slot))
                box.addItem(f"{(scan.labels or {}).get(slot) or slot}  "
                            f"[{axis.size} points]")
            form.addRow(text, box)
            self.boxes.append(box)
        if len(self.slots) > 1:
            self.boxes[1].setCurrentIndex(1)
        layout.addLayout(form)
        buttons = QDialogButtonBox()
        self.swap_button = buttons.addButton("Swap", QDialogButtonBox.AcceptRole)
        buttons.addButton(QDialogButtonBox.Close)
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def apply(self, first: int = None, second: int = None):
        """Swap the two axes chosen (or ``first``/``second``) and emit the
        new dataset; returns it."""
        first = self.boxes[0].currentIndex() if first is None else int(first)
        second = self.boxes[1].currentIndex() if second is None else int(second)
        if first == second:
            QMessageBox.warning(self, "Swap axes", "Choose two different axes.")
            return None
        try:
            result = jobs.busy_work(self, "Swapping the axes", swapped_dataset,
                                    self.data, self.name, first, second)
        except Exception as exc:                            # noqa: BLE001
            QMessageBox.warning(self, "Swap axes", str(exc))
            return None
        self.datasetCreated.emit(result)
        self.accept()
        return result


class DataOperationsDialog(QDialog):
    """Truncate, self-normalise or compress the selected datasets.

    One dialog for the three, because they are the same action from the
    user's side: pick datasets, set a few numbers per axis, get new
    datasets. Each result is listed under the original's name with a suffix
    (``_tk``, ``_s_nor``, ``_comb``), so a chain
    of operations reads back off the names.

    Every tab drives **all** the selected datasets at once. That only means
    anything if they have the same shape -- one set of bounds cannot describe
    two different axes -- so the launcher checks that before opening this and
    says so if they disagree, rather than producing a batch of quietly wrong
    results.

    Resampling, the other half of ``data_comb_resamp_demo``, is deliberately
    not here: it keeps every Nth point and discards the rest, which throws
    away most of the counts in a photon-starved scan. Compressing sums each
    block instead, so the counts are kept and the noise improves.
    """

    #: the datasets this dialog produced, for the launcher to list
    datasetsCreated = pyqtSignal(list)

    #: operation -> (the tab it is, the window's title)
    OPERATIONS = {"truncate": (0, "Truncate (crop)"),
                  "normalise": (1, "Self-normalise"),
                  "compress": (2, "Compress (bin)")}

    def __init__(self, datasets, parent=None, operation=None):
        super().__init__(parent)
        self.datasets = list(datasets)          # [(name, data), ...]
        self.setWindowTitle("Crop / bin / normalise")
        self.setModal(False)

        kind = self.datasets[0][1].kind
        self.kind = kind
        self.axis_names = ARRAY_AXES.get(kind, ())
        scan = self.datasets[0][1].scan
        self.axes = [np.asarray(getattr(scan, name), dtype=float)
                     for name in self.axis_names]
        self.axis_labels = [scan.labels.get(name, name) for name in self.axis_names]

        layout = QVBoxLayout(self)
        shape = " x ".join(str(a.size) for a in self.axes)
        names = ", ".join(name for name, _ in self.datasets[:4])
        if len(self.datasets) > 4:
            names += f", ... ({len(self.datasets)} in all)"
        header = QLabel(f"<b>{len(self.datasets)} dataset(s)</b> of kind "
                        f"<b>{kind}</b>, {shape} points<br>{names}")
        header.setWordWrap(True)
        layout.addWidget(header)

        self.tabs = QTabWidget()
        # Kept: a page left out of the tabs belongs to nothing else.
        self._pages = pages = ((self._truncate_tab(), "Crop (truncate)"),
                               (self._normalise_tab(), "Normalise"),
                               (self._compress_tab(), "Bin (compress)"))
        # Each operation has its own button under the main list, so the
        # window it opens is that operation alone: the other two tabs would
        # only be a second, hidden way to the other buttons. (All three
        # pages are still built; the settings live on them.)
        self.operation = None
        if operation is None:
            for page, text in pages:
                self.tabs.addTab(page, text)
        else:
            self.operation, title = self.OPERATIONS[operation]
            self.tabs.addTab(*pages[self.operation])
            self.tabs.tabBar().hide()
            self.setWindowTitle(title)
        layout.addWidget(self.tabs)

        self.note = QLabel("")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        buttons = ButtonRow()
        add_button(buttons, "Apply", QDialogButtonBox.ApplyRole).clicked.connect(
            self.apply)
        add_button(buttons, "Close", QDialogButtonBox.RejectRole).clicked.connect(
            self.reject)
        layout.addWidget(buttons)

    # -- tabs -------------------------------------------------------------
    def _axis_caption(self, index: int) -> str:
        axis = self.axes[index]
        return (f"{self.axis_labels[index]}  "
                f"[{axis.min():.4g} .. {axis.max():.4g}, {axis.size} pts]")

    def _truncate_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        self.trunc_boxes = []
        for i in range(len(self.axes)):
            row = QWidget()
            box = QHBoxLayout(row)
            box.setContentsMargins(0, 0, 0, 0)
            lo, hi = QLineEdit(), QLineEdit()
            for edit, which in ((lo, "from"), (hi, "to")):
                edit.setPlaceholderText(which)
                edit.setMaximumWidth(90)
                edit.setToolTip("Leave blank for the end of the data.")
                box.addWidget(edit)
            box.addStretch(1)
            form.addRow(self._axis_caption(i), row)
            self.trunc_boxes.append((lo, hi))

        self.trunc_by_value = QRadioButton("by value")
        self.trunc_by_index = QRadioButton("by index (1-based)")
        self.trunc_by_value.setChecked(True)
        mode = QWidget()
        mode_box = QHBoxLayout(mode)
        mode_box.setContentsMargins(0, 0, 0, 0)
        mode_box.addWidget(self.trunc_by_value)
        mode_box.addWidget(self.trunc_by_index)
        mode_box.addStretch(1)
        form.addRow("Bounds mean", mode)
        self.trunc_by_index.toggled.connect(self._trunc_mode_changed)
        return page

    @staticmethod
    def _retype(edit, axis, to_index: bool):
        """Rewrite a typed bound for the other reading of the same boxes:
        a value as the 1-based index of the nearest point, an index as that
        point's value. Switching "by value"/"by index" then keeps pointing
        at the same data instead of silently reading 1.2 eV as point 1.2.
        Blank or unreadable text is left as it is."""
        text = edit.text().strip()
        axis = np.asarray(axis, dtype=float)
        if not text or axis.size == 0:
            return
        try:
            number = float(text)
        except ValueError:
            return
        if to_index:
            edit.setText(str(int(np.argmin(np.abs(axis - number))) + 1))
        else:
            i = int(np.clip(round(number), 1, axis.size)) - 1
            edit.setText(f"{axis[i]:.6g}")

    def _trunc_mode_changed(self, to_index: bool):
        for axis, (lo, hi) in zip(self.axes, self.trunc_boxes):
            self._retype(lo, axis, to_index)
            self._retype(hi, axis, to_index)

    def _norm_mode_changed(self, to_index: bool):
        dim = self.norm_window_axis.currentData()
        if dim is None:
            return
        for edit in (self.norm_from, self.norm_to):
            self._retype(edit, self.axes[dim], to_index)

    def _normalise_tab(self) -> QWidget:
        """Choose what is divided by its own intensity.

        The preset says it in ARPES terms (each EDC, each cut...) and ticks
        the axes for it; the ticks stay editable for anything else. The
        sentence under them spells out what the current ticks do, because
        "along" alone was read as "the axis that is kept" and the opposite
        normalisation was applied without anyone noticing.
        """
        page = QWidget()
        form = QFormLayout(page)
        self.norm_presets = normalise_presets(self.kind, len(self.axes))
        self.norm_preset = QComboBox()
        for text, dims in self.norm_presets:
            self.norm_preset.addItem(text)
        self.norm_preset.addItem("custom (tick the axes below)")
        self.norm_preset.setToolTip(
            "What is divided by its own total. The first entry is the usual "
            "choice for this kind of data: each EDC for a cut, each cut "
            "(slit × energy) for a map or kz map.")
        form.addRow("Normalise", self.norm_preset)

        self.norm_checks = []
        directions = QWidget()
        box = QHBoxLayout(directions)
        box.setContentsMargins(0, 0, 0, 0)
        for i, label in enumerate(self.axis_labels):
            check = QCheckBox(self._short_label(i))
            check.setToolTip(
                "The axes summed over. Tick one axis to divide every line "
                "along it by that line's own total; tick two to divide every "
                "plane by the plane's total.")
            check.toggled.connect(self._norm_checks_changed)
            box.addWidget(check)
            self.norm_checks.append(check)
        box.addStretch(1)
        form.addRow("Summed over", directions)
        self.norm_explain = QLabel("")
        self.norm_explain.setWordWrap(True)
        form.addRow("", self.norm_explain)

        window = QWidget()
        wbox = QHBoxLayout(window)
        wbox.setContentsMargins(0, 0, 0, 0)
        self.norm_window_axis = QComboBox()
        self.norm_window_axis.setToolTip(
            "The axis the window below is on: one of the axes summed over.")
        wbox.addWidget(self.norm_window_axis)
        self.norm_from, self.norm_to = QLineEdit(), QLineEdit()
        for edit, which in ((self.norm_from, "from"), (self.norm_to, "to")):
            edit.setPlaceholderText(which)
            edit.setMaximumWidth(90)
            edit.setToolTip(
                "Optional: only these points of the chosen axis are summed "
                "to make the normalisation. Blank means all of them.")
            wbox.addWidget(edit)
        self.norm_by_value = QRadioButton("by value")
        self.norm_by_index = QRadioButton("by index")
        self.norm_by_value.setChecked(True)
        wbox.addWidget(self.norm_by_value)
        wbox.addWidget(self.norm_by_index)
        wbox.addStretch(1)
        form.addRow("Sum only over", window)
        self.norm_by_index.toggled.connect(self._norm_mode_changed)

        self.norm_to_peak = QCheckBox("normalise to the peak instead of the sum")
        self.norm_to_peak.toggled.connect(self._norm_checks_changed)
        form.addRow("", self.norm_to_peak)

        self.norm_preset.currentIndexChanged.connect(self._norm_preset_changed)
        self._norm_preset_changed()
        return page

    def _short_label(self, index: int) -> str:
        return self.axis_labels[index].split(" (")[0]

    def _norm_dims(self):
        return [i for i, check in enumerate(self.norm_checks) if check.isChecked()]

    def _norm_preset_changed(self, *_):
        index = self.norm_preset.currentIndex()
        if not 0 <= index < len(self.norm_presets):
            return                                  # custom: keep the ticks
        dims = self.norm_presets[index][1]
        for i, check in enumerate(self.norm_checks):
            check.blockSignals(True)
            check.setChecked(i in dims)
            check.blockSignals(False)
        self._norm_checks_changed()

    def _norm_checks_changed(self, *_):
        dims = self._norm_dims()
        # Ticks that match a preset show it; anything else is "custom".
        match = next((i for i, (_, preset) in enumerate(self.norm_presets)
                      if tuple(preset) == tuple(dims)), len(self.norm_presets))
        self.norm_preset.blockSignals(True)
        self.norm_preset.setCurrentIndex(match)
        self.norm_preset.blockSignals(False)

        previous = self.norm_window_axis.currentData()
        self.norm_window_axis.clear()
        for d in dims:
            self.norm_window_axis.addItem(self._short_label(d), d)
        # The window is nearly always an energy range, and energy is the last
        # array axis of every kind, so prefer it when it is ticked.
        keep = self.norm_window_axis.findData(previous)
        self.norm_window_axis.setCurrentIndex(
            keep if keep >= 0 else self.norm_window_axis.count() - 1)

        what = "maximum" if self.norm_to_peak.isChecked() else "total"
        if not dims:
            text = "Tick the axes to sum over, or pick a preset above."
        elif len(dims) > 2:
            text = "Sum over one axis (lines) or two (planes), not three."
        elif len(dims) == len(self.norm_checks):
            text = f"The whole dataset is divided by its own {what}."
        else:
            kept = [self._short_label(i) for i in range(len(self.norm_checks))
                    if i not in dims]
            shape = "line" if len(dims) == 1 else "plane"
            text = (f"Each {shape} over "
                    f"{' × '.join(self._short_label(d) for d in dims)} is divided "
                    f"by its own {what} — one factor for every "
                    f"{' and '.join(kept)}.")
        self.norm_explain.setText(f"<i>{text}</i>")

    def _compress_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        self.compress_boxes = []
        for i, axis in enumerate(self.axes):
            spin = QSpinBox()
            spin.setRange(1, max(1, int(axis.size)))
            spin.setValue(1)
            spin.setMaximumWidth(80)
            spin.setToolTip(
                "Points summed into one. The axis takes each block's mean "
                "position; a remainder too short for a whole block is dropped.")
            spin.valueChanged.connect(self._update_compress_note)
            form.addRow(self._axis_caption(i), spin)
            self.compress_boxes.append(spin)
        self.compress_note = QLabel("")
        form.addRow("Result", self.compress_note)
        self._update_compress_note()
        return page

    def _update_compress_note(self, *_):
        sizes = [axis.size // spin.value()
                 for axis, spin in zip(self.axes, self.compress_boxes)]
        before = int(np.prod([axis.size for axis in self.axes]))
        after = int(np.prod(sizes)) if all(sizes) else 0
        self.compress_note.setText(
            " x ".join(str(s) for s in sizes) +
            (f"  ({100.0 * after / before:.1f}% of the points)" if before else ""))

    # -- applying ---------------------------------------------------------
    @staticmethod
    def _number(edit):
        text = edit.text().strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            raise ValueError(f"{text!r} is not a number")

    def _values_and_axes(self, data):
        scan = data.scan
        values = scan.value4d if data.kind == "spem_4d" else scan.value
        if hasattr(values, "materialise"):
            values = values.materialise()
        axes = [np.asarray(getattr(scan, name), dtype=float)
                for name in self.axis_names]
        return np.asarray(values, dtype=float), axes

    def apply(self):
        tab = self.tabs.currentIndex() if self.operation is None else self.operation
        try:
            if tab == 0:
                operation, suffix, prefix = self._apply_truncate, " [crop]", "trunc"
            elif tab == 1:
                operation, suffix, prefix = self._apply_normalise, " [norm]", "snorm"
            else:
                operation, suffix, prefix = self._apply_compress, " [bin]", "compress"
            settings = operation(None, probe=True)
        except ValueError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return

        if not self._confirm_size():
            return

        created = []
        datasets = list(self.datasets)
        # the settings read now, on the GUI thread: the job touches no widget
        operation = operation(_FROZEN)

        def work(report):
            out = []
            for index, (name, data) in enumerate(datasets):
                report(index / len(datasets),
                       f"{name} ({index + 1} of {len(datasets)})")
                try:
                    values, axes = self._values_and_axes(data)
                    out.append(operation((values, axes)))
                except Exception as exc:
                    raise ValueError(f"{name}: {exc}") from exc
            return out

        try:
            results = jobs.run_blocking(self, self.windowTitle(), work)
        except jobs.JobCancelled:
            return
        except ValueError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for (name, data), (new_values, new_axes) in zip(datasets, results):
                by_name = dict(zip(self.axis_names, new_axes))
                order = CONSTRUCTOR_AXES.get(data.kind, self.axis_names)
                created.append(MemoryData(
                    data.kind, tuple(by_name[n] for n in order), new_values,
                    dict(data.scan.labels), source_label=f"{name}{suffix}",
                    parameters=settings, prefix=prefix,
                    source_path=getattr(data, "path", ""),
                    source_info=dict(data.scan.info),
                    source_motors=dict(data.scan.fourd_info)))
        finally:
            QApplication.restoreOverrideCursor()

        self.datasetsCreated.emit(created)
        shapes = " x ".join(str(a.size) for a in created[0].scan_axes()) \
            if hasattr(created[0], "scan_axes") else ""
        self.note.setText(f"Created {len(created)} dataset(s) ending in "
                          f"“{suffix}”. {shapes}")
        return created

    def _confirm_size(self) -> bool:
        """A spatial scan's cube has to be in memory to be operated on, and
        a real one is GB-sized -- so say so before spending the minutes and
        the RAM, rather than appearing to hang."""
        if self.kind != "spem_4d":
            return True
        points = int(np.prod([a.size for a in self.axes])) * len(self.datasets)
        gigabytes = points * 8 / 1e9
        if gigabytes < 2.0:
            return True
        answer = QMessageBox.question(
            self, self.windowTitle(),
            f"This reads about {gigabytes:.1f} GB of cube into memory "
            f"({len(self.datasets)} spatial scan(s)). Continue?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    def _apply_truncate(self, payload, probe: bool = False):
        bounds = [(self._number(lo), self._number(hi)) for lo, hi in self.trunc_boxes]
        by_index = self.trunc_by_index.isChecked()
        if probe:
            if all(lo is None and hi is None for lo, hi in bounds):
                raise ValueError("Set at least one bound to truncate.")
            return {"bounds": [list(b) for b in bounds],
                    "by": "index" if by_index else "value"}
        def run(data):
            return truncate(data[0], data[1], bounds, by_index=by_index)
        return run if payload is _FROZEN else run(payload)

    def _apply_normalise(self, payload, probe: bool = False):
        dims = self._norm_dims()
        window = (self._number(self.norm_from), self._number(self.norm_to))
        window_dim = self.norm_window_axis.currentData()
        by_index = self.norm_by_index.isChecked()
        to_peak = self.norm_to_peak.isChecked()
        if probe:
            if not dims:
                raise ValueError("Tick the axis (or two axes) to sum over.")
            if len(dims) > 2:
                raise ValueError("Sum over one axis (lines) or two (planes), "
                                 "not three.")
            settings = {"along": [self.axis_names[d] for d in dims],
                        "window": list(window),
                        "by": "index" if by_index else "value",
                        "to_peak": bool(to_peak)}
            if window != (None, None) and window_dim is not None:
                settings["window_on"] = self.axis_names[window_dim]
            return settings
        def run(data):
            values, axes = data
            return (self_normalize(values, axes, dims, window=window,
                                   by_index=by_index, to_peak=to_peak,
                                   window_dim=window_dim), axes)
        return run if payload is _FROZEN else run(payload)

    def _apply_compress(self, payload, probe: bool = False):
        factors = [spin.value() for spin in self.compress_boxes]
        if probe:
            if all(f == 1 for f in factors):
                raise ValueError("Set a factor above 1 on at least one axis.")
            return {"factors": list(factors)}
        def run(data):
            return compress(data[0], data[1], factors)
        return run if payload is _FROZEN else run(payload)


#: passed to a data operation instead of data: "read your settings now and
#: return the computation", so it can run off the GUI thread
_FROZEN = object()
