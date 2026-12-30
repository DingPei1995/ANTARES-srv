"""
ui/viewers/windows.py
=====================
The per-file viewer windows. The main ``ARPES_viewer`` window is only a
launcher -- a file list plus metadata -- and double-clicking a file opens
one of these on top of it:

- :class:`SpatialScanWindow` (``spem_4d`` / ``spem_1d``): the spatial map,
  with the E-vs-k spectrum at the cursor in a window of its own
  (:class:`SpemCutWindow`, the cut viewer); the two close together.
- :class:`CutWindow` (``cut``): the single E-vs-k spectrum.
- :class:`ContourWindow` (``map``): the constant-energy contour, which is
  what a deflector map is normally opened on. Its two buttons open the two
  orthogonal cuts through the cube, each in its own :class:`MapCutWindow`.

Why separate windows rather than the stacked pages this replaced: one
window per thing you are looking at means several files (or several cuts
of one file) can be on screen at once and arranged however you like, which
a single fixed layout cannot do.

Exporting belongs to the panel rather than to the window -- a window can
hold two pictures -- so it lives in each panel's own right-click menu (see
``ExportDialog`` in ``ui.viewers.widgets``): the data as ``.nxs``, the
picture as an image at a chosen size, and the axes alone as an ``.eps`` to
edit in Illustrator. The launcher keeps the metadata table and its CSV
export, since metadata belongs to the file rather than to any one view.
"""
from __future__ import annotations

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



from arpes_viewer.ui.viewers.bz_dialog import (
    _OrbitViewBox, CutPlanePreviewDialog, BrillouinZoneDialog,
)
from arpes_viewer.ui.viewers.fermi_dialog import (
    FERMI_FIT_KEY, _unit_of, _PickerDialog, fermi_fit_of, FSCorrectionDialog,
    reference_frame, metadata_temperature, cut_deflector_angle,
    subtracted_fermi_level, EnergyReferenceRows, FermiFitDialog,
    unsuitable_for_channels, ChannelFitPlanDialog, run_channel_fit,
)
from arpes_viewer.ui.viewers.kconv_dialog import (
    OUTPUT_EF_KEY, KConversionDialog, conversion_arguments, output_energy,
    slice_source_info, _energy_axis_problem, cut_k_conversion_blocked,
    sample_rotations, CutKConversionDialog,
)
from arpes_viewer.ui.viewers.data_ops_dialog import (
    swapped_dataset, SwapAxesDialog, DataOperationsDialog,
)

#: Windows that must stay open after the window that made them has closed:
#: a popped-out snapshot, or a viewer opened for a computed dataset with no
#: launcher to hold it. Without this their only reference would be a list on
#: the closed window, and when Python's cycle collector reclaimed that
#: window it would take a still-visible window with it -- which pyqtgraph
#: does not survive (its named ViewBoxes unregister from a ``destroyed``
#: callback that runs mid-collection and crashes the interpreter).
_DETACHED = []


def keep_alive(window):
    """Hold ``window`` until it is closed; see :data:`_DETACHED`."""
    if window in _DETACHED:
        return window
    _DETACHED.append(window)
    signal = getattr(window, "closed", None)
    if signal is not None:
        signal.connect(lambda *_: _DETACHED.remove(window)
                       if window in _DETACHED else None)
    return window


def close_child_windows(owner):
    """Close every window Qt parents to ``owner`` that is still on screen.

    A dialog or panel opened from a viewer belongs to it: it acts on the
    viewer's data and draws on its plots. Left open after the viewer
    closes, it would be a window whose owner is garbage -- see
    :data:`_DETACHED` for why that ends in a crash, not just in a stale
    window.
    """
    from PyQt5 import sip

    # Only dialogs and main windows -- what a viewer opens -- and the type
    # test done by Qt itself (findChildren with a class), not on every child
    # widget: asking for every QWidget handed Python wrappers of Qt's own
    # internal widgets (popup containers, tooltips), which Qt deletes without
    # telling Python, and touching one of those crashed the program now and
    # then. Asked afresh after every close, since closing one window can
    # delete another.
    done = set()
    while True:
        try:
            candidates = owner.findChildren(QDialog) + owner.findChildren(QMainWindow)
            pending = [child for child in candidates
                       if sip.unwrapinstance(child) not in done
                       and child.isWindow() and child.isVisible()]
        except RuntimeError:          # the owner itself is gone
            return
        if not pending:
            return
        child = pending[0]
        done.add(sip.unwrapinstance(child))
        try:
            child.close()
        except RuntimeError:          # deleted by an earlier close
            pass


#: The Functions menu's Export section: (entry, export-window page, tooltip).
#: The same three a frozen slice's Export button offers.
EXPORT_ENTRIES = (
    ("Export data (.nxs, Igor)...", 0,
     "Write the data of a picture -- exactly the range shown -- with its axes "
     "and metadata, as a dataset this program opens again, or for Igor Pro "
     "(.itx / .ibw)."),
    ("Export image...", 1,
     "Render a picture at a chosen size and format, with or without its axes, "
     "the Plot tools guides and the Brillouin zone."),
    ("Export axes (.eps)...", 2,
     "A picture's frame, ticks and labels as vector PostScript, to place the "
     "image in, in Illustrator."),
)


class ViewerWindow(FunctionsMenuMixin, QMainWindow):
    """Shared scaffolding for every viewer: title, colormap propagation,
    export of whatever this window currently shows, and deregistration on
    close."""

    closed = pyqtSignal(object)
    #: a dataset computed in this window (a saved slice, an arbitrary cut, a
    #: corrected map), for the launcher to list
    datasetCreated = pyqtSignal(object)

    def __init__(self, data, filename: str, colormap: str, flip: bool):
        super().__init__()
        self.data = data
        self.popout_windows = []
        self.filename = filename
        self.colormap = colormap
        self.flip = flip
        self.setWindowTitle(f"{filename}  [{data.kind}]")
        self.resize(1150, 820)

        self._central = QWidget()
        self.setCentralWidget(self._central)
        self.root = QVBoxLayout(self._central)
        self.root.setContentsMargins(4, 4, 4, 4)

        self.statusBar()

    def export_panel(self, page: int, index: int = None):
        """Open the export window (``page`` 0: data, 1: image, 2: axes) for
        one of :meth:`image_panels` -- ``index``, or, with several and no
        index, the one the person picks. Returns the dialog, or None."""
        panels = list(self.image_panels())
        if not panels:
            QMessageBox.information(self, "Export", "Nothing to export here.")
            return None
        if index is None:
            index = 0
            if len(panels) > 1:
                names = [(panel.title_label.text() if hasattr(panel, "title_label")
                          else "") or f"Panel {n + 1}" for n, panel in enumerate(panels)]
                names = [f"{n + 1}. {name}" for n, name in enumerate(names)]
                choice, ok = QInputDialog.getItem(
                    self, "Export", "Which picture?", names, 0, False)
                if not ok:
                    return None
                index = names.index(choice)
        return panels[index].view._open_export_dialog(page)

    # -- subclasses implement these ------------------------------------
    def image_panels(self):
        """Every ImagePanel this window owns, for colormap and display
        options."""
        return ()

    def exportable_panels(self):
        """``(suffix, array2d, x_axis, y_axis, x_label, y_label)`` for each
        panel worth writing out; arrays in (x, y) order matching the axes."""
        return []

    # -- shared behaviour ----------------------------------------------
    # The Functions menu (add_function, function_actions) comes from
    # FunctionsMenuMixin, shared with the curve viewer.

    def build_toolbar(self, extra_widgets=()):
        """The one control row along the top of every viewer.

        Left to right: the few buttons a window keeps in sight (a map's
        Scan-axis cut and Slit cut), the **Functions** menu with everything
        else this window can do, the colormap, and the view controls (axis
        ranges, invert, grid). Vertical rules separate the blocks.

        Tools are in the menu rather than in a row of buttons because a map
        can do a dozen things and a row of a dozen buttons is a window that
        cannot be made narrow -- and a contour wants to open at its data's
        aspect ratio. New tools go in the menu too (:meth:`add_function`).

        Exporting a panel is in the menu's **Export** section (asking which
        panel when the window has several); the right-click menu keeps only
        what acts on the picture under the mouse.

        The colormap lives here rather than in the launcher so two windows can
        be tinted differently -- useful when comparing a faint map against a
        bright one, where one shared colormap suits neither.
        """
        bar_widget = QWidget()
        bar = QHBoxLayout(bar_widget)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(6)
        self._toolbar_tools = list(extra_widgets)
        for widget in extra_widgets:
            bar.addWidget(widget)
        if extra_widgets:
            self._toolbar_tools.append(separator())
            bar.addWidget(self._toolbar_tools[-1])

        # What to do with the slice on screen: last in the menu, for every
        # viewer.
        self.save_slice_action = self.add_function(
            "Save slice to the main list", self.save_slice_to_list,
            "Put the slice on screen in the launcher's list as a dataset of its "
            "own, to reopen, compare or save to a file later.", section="Slice")
        self.popout_action = self.add_function(
            "Freeze slice in a new window", self.pop_out_slice,
            "Open the slice on screen in a window of its own that stays put "
            "while this one moves on -- to compare two positions side by "
            "side, or to make a figure of it (Figure composer).",
            section="Slice")

        for text, page, tip in EXPORT_ENTRIES:
            self.add_function(text, lambda page=page: self.export_panel(page),
                              tip, section="Export")

        bar.addWidget(self.make_functions_button())
        self.functions_button.setToolTip(
            "Everything this window can do: analysis, conversions, figures, "
            "and saving or freezing the slice on screen.")
        # Drawing on the plot in front of you -- guide lines, labels -- is
        # used while looking, so it is a button rather than a menu entry.
        from arpes_viewer.ui.viewers.plot_tools import plot_tools_button
        self.plot_tools_button = plot_tools_button(self)
        bar.addWidget(self.plot_tools_button)
        self._toolbar_tools += [self.functions_button, self.plot_tools_button,
                                separator()]
        bar.addWidget(self._toolbar_tools[-1])

        bar.addWidget(section_label("Colormap"))
        self.colormap_combo = QComboBox()
        self.colormap_combo.addItems(COLORMAP_NAMES)
        self.colormap_combo.setCurrentText(self.colormap)
        self.colormap_combo.setToolTip("Colormap for this window only.")
        self.colormap_combo.setMaximumWidth(132)
        bar.addWidget(self.colormap_combo)
        self.flip_cb = QCheckBox("Flip")
        self.flip_cb.setChecked(self.flip)
        self.flip_cb.setToolTip("Reverse the colormap (invert the intensity scale).")
        bar.addWidget(self.flip_cb)
        self.colormap_combo.currentTextChanged.connect(self._on_colormap_control_changed)
        self.flip_cb.toggled.connect(self._on_colormap_control_changed)

        # The view controls on the same row: axis ranges, invert, grid.
        bar.addWidget(separator())
        self.view_bar = ViewOptionsBar(self)
        bar.addWidget(self.view_bar)
        bar.addStretch(1)

        # In a scroll strip: the row is wider than a narrow window, and
        # without this its width would become the window's minimum -- which
        # would defeat opening a tall-narrow map at its own aspect ratio.
        self.root.addWidget(scroll_strip(bar_widget))

    # -- the slice on screen, as a dataset or its own window --------------
    def slice_label(self) -> str:
        """How the slice currently on screen is identified -- the energy or
        angle it sits at. Windows that slice a cube override this; for a
        window showing one fixed image there is nothing to say."""
        return ""

    def _choose_panel(self, title: str):
        """Which panel to act on. One panel needs no question; two (a
        spatial scan) do, and the answer names them as the panels do."""
        panels = self.exportable_panels()
        if not panels:
            QMessageBox.warning(self, title, "Nothing displayed yet.")
            return None
        if len(panels) == 1:
            return panels[0]
        names = [entry[0] for entry in panels]
        choice, ok = QInputDialog.getItem(self, title, "Which panel?", names, 0, False)
        if not ok:
            return None
        return panels[names.index(choice)]

    def _display_levels(self, array) -> dict:
        """The colour window (user-set min/max, or None) and gamma of the
        panel showing ``array``, for a snapshot of it to open with."""
        panels = tuple(self.image_panels())
        for panel in panels:
            shown = getattr(panel.view, "last_frame", None)
            if shown is None:
                shown = getattr(panel.view, "_image2d", None)
            if shown is not None and np.may_share_memory(shown, array):
                break
        else:
            if len(panels) != 1:
                return {}
            panel = panels[0]
        return {"levels": panel.user_levels(), "gamma": panel.level_bar.gamma()}

    def _slice_name(self, suffix: str) -> str:
        label = self.slice_label()
        # tagged as a slice (tools.runtime.naming), with the panel it is
        stem = f"{self.filename} [slice {suffix}]"
        return f"{stem} {label}" if label else stem

    def save_slice_to_list(self):
        """Put the displayed slice in the launcher's list as a dataset of
        its own. From there it can be reopened, compared with others and
        saved to a file like any measurement."""
        entry = self._choose_panel("Save slice")
        if entry is None:
            return None
        suffix, array, xaxis, yaxis, xlabel, ylabel = entry
        default = self._slice_name(suffix)
        name, ok = QInputDialog.getText(self, "Save slice", "Name for the slice:",
                                        text=default)
        if not ok or not name.strip():
            return None
        data = MemoryData(
            "cut", (np.asarray(xaxis, dtype=float), np.asarray(yaxis, dtype=float)),
            np.array(array, dtype=float, copy=True),
            {"x": xlabel, "y": ylabel},
            source_label=name.strip(),
            parameters={"source": self.filename, "panel": suffix,
                        "position": self.slice_label() or "n/a"},
            prefix="slice",
            source_path=getattr(self.data, "path", ""),
            source_info=slice_source_info(getattr(self.data.scan, "info", {}), suffix))
        self.datasetCreated.emit(data)
        self.statusBar().showMessage(f"Saved slice as {name.strip()}")
        return data

    def pop_out_slice(self):
        """Open the displayed slice in a window of its own, frozen. Several
        can be open at once,
        which is the point -- two energies, or two cuts, side by side while
        this window moves on."""
        entry = self._choose_panel("Pop out")
        if entry is None:
            return None
        suffix, array, xaxis, yaxis, xlabel, ylabel = entry
        label = self.slice_label()
        title = f"{self.filename} · {suffix}" + (f" · {label}" if label else "")
        window = FrameWindow(title, np.asarray(array, dtype=float),
                             np.asarray(xaxis, dtype=float),
                             np.asarray(yaxis, dtype=float),
                             x_label=xlabel, y_label=ylabel,
                             colormap=self.colormap, flip=self.flip,
                             **self._display_levels(array))
        self._arm_figure_source(window)
        window.closed.connect(lambda w: self.popout_windows.remove(w)
                              if w in self.popout_windows else None)
        self.popout_windows.append(window)
        window.show()
        self.statusBar().showMessage(f"Popped out {suffix} {label}".strip())
        return window

    # -- Fermi-surface correction ----------------------------------------
    def fs_angle_axis(self):
        """The axis the correction is fitted along -- the angle axis of the
        image on screen. Windows that offer the correction provide it."""
        return None

    def open_fs_correction(self, bound: bool = False):
        """The Fermi-surface correction, step by step
        (:class:`FSCorrectionDialog`): how the curve of the Fermi edge is
        found (clicked on this window's picture, or fitted on a reference
        of the main list), the points, then the fit and *Correct*.
        Modeless, because the points are picked on the image behind the
        dialog.

        ``bound`` ties the two together, as the launcher's tool panel opens
        them: closing either closes the other. The window was opened for
        the correction, and has nothing left to do without it -- but it is
        closed only after the corrected data has been listed."""
        existing = getattr(self, "_fs_dialog", None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return existing
        problem = _energy_axis_problem(self)
        if problem:
            QMessageBox.information(self, "Fermi-surface correction",
                                    f"There is no Fermi edge to correct here: {problem}.")
            return None
        entry = self.exportable_panels()
        if not entry or self.fs_correction_target() is None:
            QMessageBox.warning(self, "Fermi-surface correction",
                                "Nothing to correct here: a cut, or a map's "
                                "slit cut, is corrected.")
            return None
        _, _, _, _, x_label, y_label = entry[0]
        dialog = FSCorrectionDialog(self, self.image_panels()[0].view, x_label, y_label)
        self._fs_dialog = dialog

        def on_accepted():
            self._fs_dialog = None
            try:
                if dialog.method() == "reference":
                    self.apply_reference_fit(dialog.reference_choice())
                else:
                    self.run_fs_correction(
                        dialog.coefficients(), name=dialog.name_box.text().strip(),
                        order=dialog.order_box.value(), points=dialog.points())
            finally:
                if bound:
                    self.close()

        def on_rejected():
            self._fs_dialog = None
            if bound:
                self.close()

        dialog.accepted.connect(on_accepted)
        dialog.rejected.connect(on_rejected)
        if bound:
            self.closed.connect(lambda *_: dialog.close())
        dialog.show()
        dialog.raise_()
        return dialog

    def apply_reference_fit(self, choice, open_window: bool = True):
        """The Fermi-surface correction from a reference: its recorded Fermi
        edge fit (``choice`` from :meth:`FSCorrectionDialog.reference_choice`)
        applied to this data -- ``"offset"``, the energy axis shifted by
        the reference's E_F; ``"channels"``, every channel put on its own
        E - E_F by the reference's E_F in that channel, the blank borders
        and the channels it did not fit cut off. Lists the result."""
        if not choice:
            return None
        fits, label = choice["fits"], choice.get("label", "")
        if choice["mode"] == "channels":
            channels = fits["channels"]
            info = {"reference": label, "reference_angle_label":
                    channels.get("angle_label", ""),
                    "reference_temperature": channels.get("temperature", float("nan"))}
            result = self.offset_energy_per_channel(channels["angle"],
                                                    channels["ef"], info)
        else:
            edge = fits["edge"]
            info = {"reference": label,
                    "reference_resolution": edge.get("resolution", float("nan")),
                    "reference_temperature": edge.get("temperature", float("nan"))}
            result = self.offset_energy_axis(float(edge["ef"]), info)
        if result is not None and open_window:
            self.open_computed(result)
        return result

    def run_fs_correction(self, coeffs, name=None, order=2, points=(),
                          open_window: bool = True):
        """Apply the fit to this window's data and list the result.

        Subclasses say *what* is corrected (one cut, or the whole cube a cut
        was taken from) through :meth:`fs_correction_target`; the shifting
        itself is the same operation either way.
        """
        target = self.fs_correction_target()
        if target is None or coeffs is None:
            return None
        values, angle_axis, energy_axis, angle_dim, energy_dim, kind, axes_of = target
        try:
            # every spectrum of a map shifted: seconds for a big one
            corrected, new_energy = jobs.busy_work(
                self, "Straightening the bands", fs_correction,
                values, angle_axis, energy_axis, coeffs,
                angle_dim=angle_dim, energy_dim=energy_dim)
        except Exception as exc:
            QMessageBox.warning(self, "Fermi-surface correction",
                                f"The correction failed:\n{exc}")
            return None

        scan = self.data.scan
        source_info = {k: v for k, v in scan.info.items()
                       if not k.startswith("fscorr.") and k != FERMI_FIT_KEY}
        data = MemoryData(
            kind, axes_of(new_energy), corrected, dict(scan.labels),
            source_label=name or f"{self.filename} [FS corr]",
            parameters={"order": order, "coefficients": list(map(float, coeffs)),
                        "points": [list(map(float, p)) for p in points],
                        "angle_axis": self.fs_angle_label()},
            prefix="fscorr",
            source_path=getattr(self.data, "path", ""),
            source_info=source_info,
            source_motors=dict(scan.fourd_info))
        self.datasetCreated.emit(data)
        grew = new_energy.size - np.asarray(energy_axis).size
        self.statusBar().showMessage(
            f"Fermi-surface correction applied (order {order}); the energy axis "
            f"grew by {grew} bins -- added to the file list")
        if open_window:
            self.open_computed(data)
        return data

    def fs_correction_target(self):
        """What the correction acts on, or None when this window does not
        offer it."""
        return None

    def fs_angle_label(self) -> str:
        return ""

    # -- Fermi-edge fitting ------------------------------------------------
    def open_fermi_fit(self, bound: bool = False):
        """Fit the Fermi edge of what this window shows. Modeless, because
        the region it fits is the selection box on the image behind it.

        ``bound`` ties the two together, as the launcher's tool panel opens
        them: closing either closes the other. The window was opened for
        the fit, and has nothing left to do without it."""
        existing = getattr(self, "_fermi_dialog", None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return existing
        problem = _energy_axis_problem(self)
        if problem:
            QMessageBox.information(self, "Fermi level fitting",
                                    f"There is no Fermi edge to fit here: {problem}.")
            if bound:
                self.close()
            return None
        try:
            dialog = FermiFitDialog(self)
        except ValueError as exc:
            QMessageBox.warning(self, "Fermi level fitting", str(exc))
            return None
        self._fermi_dialog = dialog
        dialog.finished.connect(lambda *_: setattr(self, "_fermi_dialog", None))
        if bound:
            dialog.finished.connect(lambda *_: self.close())
            self.closed.connect(lambda *_: dialog.close())
        dialog.show()
        dialog.raise_()
        return dialog

    def show_picture_only(self):
        """Keep only the picture and how it is displayed: no Functions menu,
        no plot tools, no cut buttons. For a window opened to serve one tool
        (a k conversion picks Γ on it), where anything else on offer would
        be a way to wander off from the job."""
        self._picture_only = True
        for widget in getattr(self, "_toolbar_tools", ()):
            widget.setVisible(False)
        return self

    def fermi_frame(self):
        """``(angles, energy, frame, angle label, energy label)``: the
        angle-vs-energy picture the Fermi fit works on. A cut is that
        already; a map's slit-cut window overrides this with the cut it
        shows."""
        return reference_frame(self.data)

    def offset_energy_axis(self, ef: float, info: dict = None):
        """List a copy of this dataset with the energy axis shifted so the
        fitted E_F is zero. The axis is relabelled ``E - E_F`` -- after the
        shift the numbers are no longer the analyser's kinetic energies, and
        a label that still said "Energy" would be a lie."""
        data = self.data
        scan = data.scan
        axes_names = CONSTRUCTOR_AXES.get(data.kind)
        energy_name = energy_slot(data.kind)
        if axes_names is None or energy_name is None:
            QMessageBox.warning(self, "Offset energy axis",
                                 f"{data.kind} has no energy axis to shift.")
            return None
        values = scan.value4d if data.kind == "spem_4d" else scan.value
        if hasattr(values, "materialise"):
            values = values.materialise()
        axes = []
        for name in axes_names:
            axis = np.asarray(getattr(scan, name), dtype=float)
            axes.append(axis - float(ef) if name == energy_name else axis)
        labels = dict(scan.labels)
        unit = _unit_of(labels.get(energy_name, "")) or "eV"
        labels[energy_name] = f"E - E_F ({unit})"

        name = f"{self.filename} [E-E_F]"
        naming = getattr(self, "existing_names", None)
        taken = set(naming()) if callable(naming) else set()
        if name in taken:
            n = 2
            while f"{name} {n}" in taken:
                n += 1
            name = f"{name} {n}"
        parameters = dict(info or {})
        parameters["ef_subtracted"] = float(ef)
        result = MemoryData(data.kind, tuple(axes), np.asarray(values, dtype=float),
                            labels, source_label=name, parameters=parameters,
                            prefix="fitEF", source_path=getattr(data, "path", ""),
                            source_info={k: v for k, v in scan.info.items()
                                         if k != FERMI_FIT_KEY},
                            source_motors=dict(scan.fourd_info))
        self.datasetCreated.emit(result)
        self.statusBar().showMessage(
            f"Energy axis shifted by {ef:.6g} eV -- added to the file list")
        return result

    def offset_energy_per_slice(self, levels, info: dict = None):
        """List a copy of this map with each slice along its first axis
        shifted by its own Fermi level ``levels`` (one per slice), so every
        one has E_F at zero.

        Shifted by different amounts, the slices no longer share a range,
        so the result keeps the energies all of them still reach
        (:func:`tools.momentum.kzmap.align`, the kz map's own alignment).
        """
        from arpes_viewer.tools.momentum.kzmap import align

        data = self.data
        if data.kind not in CUBE_KINDS:
            raise ValueError(f"{data.kind} has no slices to shift one by one")
        scan = data.scan
        values = scan.value
        if hasattr(values, "materialise"):
            values = values.materialise()
        cube, energy, trimmed = align(np.asarray(values, dtype=float),
                                      np.asarray(scan.z, dtype=float), levels)
        labels = dict(scan.labels)
        unit = _unit_of(labels.get("z", "")) or "eV"
        labels["z"] = f"E - E_F ({unit})"
        name = f"{self.filename} [E-E_F]"
        naming = getattr(self, "existing_names", None)
        taken = set(naming()) if callable(naming) else set()
        if name in taken:
            n = 2
            while f"{name} {n}" in taken:
                n += 1
            name = f"{name} {n}"
        parameters = dict(info or {})
        levels = np.asarray(levels, dtype=float)
        parameters.update({"ef_min": float(levels.min()),
                           "ef_max": float(levels.max()),
                           "trimmed_eV": float(trimmed)})
        result = MemoryData(data.kind, (np.asarray(scan.x, dtype=float),
                                        np.asarray(scan.k, dtype=float), energy),
                            cube, labels, source_label=name,
                            parameters=parameters, prefix="fitEF",
                            source_path=getattr(data, "path", ""),
                            source_info={k: v for k, v in scan.info.items()
                                         if k != FERMI_FIT_KEY},
                            source_motors=dict(scan.fourd_info))
        self.datasetCreated.emit(result)
        self.statusBar().showMessage(
            f"Each slice shifted by its own E_F ({levels.min():.5g} to "
            f"{levels.max():.5g} eV); {trimmed * 1000:.3g} meV trimmed so they "
            f"share one range -- added to the file list")
        return result

    def divide_fermi_cutoff(self, fit, cutoff_kt: float, info: dict = None):
        """Divide this dataset by the resolution-broadened Fermi function and
        list the result."""
        data = self.data
        scan = data.scan
        axes_names = CONSTRUCTOR_AXES.get(data.kind)
        energy_name = energy_slot(data.kind)
        if axes_names is None or energy_name is None:
            return None
        values = scan.value4d if data.kind == "spem_4d" else scan.value
        if hasattr(values, "materialise"):
            values = values.materialise()
        values = np.asarray(values, dtype=float)
        array_names = ARRAY_AXES[data.kind]
        energy_dim = array_names.index(energy_name)
        energy = np.asarray(getattr(scan, energy_name), dtype=float)

        divided = divide_fermi(
            energy, values, ef=fit.values["ef"],
            temperature=fit.values["temperature"],
            resolution=fit.values["resolution"], energy_dim=energy_dim,
            cutoff_kt=float(cutoff_kt),
            background=(fit.values["bkg0"], fit.values["bkg1"]))

        name = f"{self.filename} [dFD]"
        parameters = dict(info or {})
        parameters["cutoff_kT"] = float(cutoff_kt)
        result = MemoryData(
            data.kind,
            tuple(np.asarray(getattr(scan, n), dtype=float) for n in axes_names),
            divided, dict(scan.labels), source_label=name,
            parameters=parameters, prefix="dFD",
            source_path=getattr(data, "path", ""),
            source_info=dict(scan.info), source_motors=dict(scan.fourd_info))
        self.datasetCreated.emit(result)
        kept = float(np.isfinite(divided).mean() * 100)
        self.statusBar().showMessage(
            f"Fermi cut-off divided out above {cutoff_kt:g} kT "
            f"({kept:.0f}% of the cube kept) -- added to the file list")
        return result

    def fit_channels_here(self, *, temperature, fixed, window, half_width,
                          step=1, start=None, hold_shape=False):
        """Fit the edge channel by channel on this window's own data and draw
        the result over the image. The blank borders of the cut are left
        out (:func:`run_channel_fit`); the channels fitted are kept with the
        dataset's row (:meth:`record_fermi_fit`), where the Fermi-surface
        correction finds them when this is its reference."""
        try:
            angles, energy, frame, _, _ = self.fermi_frame()
        except ValueError as exc:
            QMessageBox.warning(self, "Fermi level fitting", str(exc))
            return None
        result = run_channel_fit(self, angles, energy, frame,
                                 temperature=temperature, fixed=fixed,
                                 window=window, half_width=half_width,
                                 step=step, start=start, hold_shape=hold_shape,
                                 draw_on=self.view)
        if result is not None and result[2].any():
            fitted, ef, ok = result
            self.record_fermi_fit(channels={
                "angle": [float(v) for v in fitted[ok]],
                "ef": [float(v) for v in ef[ok]],
                "angle_label": self.fs_angle_label(),
                "temperature": float(temperature),
                "half_width": int(half_width), "step": int(step)})
        return result

    # -- the Fermi edge fit, kept with the dataset ----------------------------
    def fermi_fit_state(self) -> dict:
        """The Fermi edge fits recorded on this dataset (see
        :data:`FERMI_FIT_KEY`): ``{"edge": {...}, "channels": {...}}``,
        either part missing when it has not been fitted."""
        return fermi_fit_of(getattr(self.data.scan, "info", {}) or {})

    def record_fermi_fit(self, **parts):
        """Keep a Fermi edge fit with this dataset -- on it, and on its row
        in the launcher's list, so it outlives this window and the dataset
        being re-read: ``edge`` (the whole edge: E_F, its error, the
        resolution, the temperature) and/or ``channels`` (E_F channel by
        channel). This is what makes the row a reference for the
        Fermi-surface correction."""
        import json
        state = self.fermi_fit_state()
        state.update({k: v for k, v in parts.items() if v is not None})
        text = json.dumps(state, separators=(",", ":"))
        self.data.scan.info[FERMI_FIT_KEY] = text
        keep = getattr(self, "_set_row_properties", None)
        if callable(keep):
            keep({FERMI_FIT_KEY: text})
        return state

    def offset_energy_per_channel(self, angles, levels, info: dict = None):
        """List a copy of this dataset with every angle channel on its own
        E - E_F: ``levels`` (E_F fitted channel by channel at ``angles``,
        here or on a reference) subtracted channel by channel. The blank
        borders and the channels outside the fitted ones are cut off
        (:func:`tools.processing.analysis.offset_per_channel`). A map's slit
        cut does this to the whole map, along the slit."""
        target = self.fs_correction_target()
        if target is None:
            QMessageBox.warning(self, "Offset channel by channel",
                                "Only a cut, or a map's slit cut, is offset "
                                "channel by channel.")
            return None
        values, angle_axis, energy_axis, angle_dim, energy_dim, kind, _ = target
        moved = np.moveaxis(np.asarray(values, dtype=float), (angle_dim, energy_dim),
                            (0, -1))
        measured = measured_channels(moved)
        try:
            shifted, new_angles, new_energy = jobs.busy_work(
                self, "Offsetting channel by channel", offset_per_channel,
                values, angle_axis, energy_axis, angles, levels,
                angle_dim=angle_dim, energy_dim=energy_dim, measured=measured)
        except Exception as exc:                            # noqa: BLE001
            QMessageBox.warning(self, "Offset channel by channel", str(exc))
            return None
        scan = self.data.scan
        names = ARRAY_AXES[kind]
        axes = [np.asarray(getattr(scan, n), dtype=float) for n in names]
        axes[angle_dim] = np.asarray(new_angles, dtype=float)
        axes[energy_dim if energy_dim >= 0 else len(axes) + energy_dim] = new_energy
        labels = dict(scan.labels)
        energy_name = names[energy_dim]
        unit = _unit_of(labels.get(energy_name, "")) or "eV"
        labels[energy_name] = f"E - E_F ({unit})"
        name = f"{self.filename} [E-E_F ch]"
        naming = getattr(self, "existing_names", None)
        taken = set(naming()) if callable(naming) else set()
        if name in taken:
            n = 2
            while f"{name} {n}" in taken:
                n += 1
            name = f"{name} {n}"
        levels = np.asarray(levels, dtype=float)
        parameters = dict(info or {})
        parameters.update({"channels": int(np.isfinite(levels).sum()),
                           "ef_min": float(np.nanmin(levels)),
                           "ef_max": float(np.nanmax(levels)),
                           "kept_channels": f"{new_angles[0]:.6g}..{new_angles[-1]:.6g}"})
        source_info = {k: v for k, v in scan.info.items() if k != FERMI_FIT_KEY}
        result = MemoryData(kind, tuple(axes), shifted, labels,
                            source_label=name, parameters=parameters,
                            prefix="fitEF", source_path=getattr(self.data, "path", ""),
                            source_info=source_info,
                            source_motors=dict(scan.fourd_info))
        self.datasetCreated.emit(result)
        self.statusBar().showMessage(
            f"Every channel put on its own E - E_F ({levels.size} fitted, "
            f"{len(new_angles)} kept) -- added to the file list")
        return result

    def adopt_child(self, window):
        """Pass this window's launcher hooks to one it just opened.

        A cut window is opened by its contour, not by the launcher, so it
        would otherwise have no way to list a dataset it computes (the whole
        point of the Fermi correction living there). Its results are
        forwarded up through this window, which the launcher does listen to.
        """
        window._name_source = getattr(self, "_name_source", None)
        window._dataset_opener = getattr(self, "_dataset_opener", None)
        # the main list, for a tool that works from another of its datasets
        # (the Fermi-surface correction's reference)
        # (the Fermi-surface correction's reference), and the row it shows,
        # to keep what is learnt about it (a Fermi edge fit)
        for hook in ("_dataset_entries", "_dataset_loader", "_fermi_references",
                     "_set_row_properties"):
            if callable(getattr(self, hook, None)):
                setattr(window, hook, getattr(self, hook))
        window._row_key = getattr(self, "_row_key", None)
        window.datasetCreated.connect(self.datasetCreated.emit)
        return window

    def open_computed(self, data):
        """Show a dataset this window has just computed.

        Goes through the launcher when there is one, so the new window is
        registered, named and coloured exactly like a double-clicked one;
        standing alone (in tests) it opens the window directly.
        """
        opener = getattr(self, "_dataset_opener", None)
        if callable(opener):
            return opener(data)
        window = open_viewer(data, getattr(data, "source_label", "computed"),
                             self.colormap, self.flip)
        if window is not None:
            self.popout_windows.append(window)
            window.closed.connect(lambda w: self.popout_windows.remove(w)
                                  if w in self.popout_windows else None)
            window.show()
        return window

    def _on_colormap_control_changed(self, *_):
        self.set_colormap(self.colormap_combo.currentText(), self.flip_cb.isChecked())

    def set_colormap(self, name: str, flip: bool):
        self.colormap, self.flip = name, flip
        combo = getattr(self, "colormap_combo", None)
        if combo is not None and combo.currentText() != name:
            combo.blockSignals(True)
            combo.setCurrentText(name)
            combo.blockSignals(False)
        flip_cb = getattr(self, "flip_cb", None)
        if flip_cb is not None and flip_cb.isChecked() != flip:
            flip_cb.blockSignals(True)
            flip_cb.setChecked(flip)
            flip_cb.blockSignals(False)
        for panel in self.image_panels():
            apply_colormap(panel.view, name, flip)

    def apply_display_options(self):
        for panel in self.image_panels():
            panel.apply_display_options()
        # The panels only exist after build_toolbar has run, so the view bar
        # is pointed at them here -- every window ends its __init__ with this
        # call, which is exactly the moment they are all in place.
        view_bar = getattr(self, "view_bar", None)
        if view_bar is not None and not view_bar.panels:
            view_bar.bind(self.image_panels())
        self.arm_panel_exports()
        self._wire_curve_exports()

    # -- EDC / MDC to the list ----------------------------------------------
    def _wire_curve_exports(self):
        """Connect every panel's EDC/MDC export to this window, once."""
        wired = self.__dict__.setdefault("_curve_wired", set())
        for panel in self.image_panels():
            if id(panel) in wired or getattr(panel, "curves", None) is None:
                continue
            panel.curveToList.connect(self.curve_to_list)
            wired.add(id(panel))

    def curve_to_list(self, payload: dict):
        """List the EDC or MDC a panel sent out, as a one-dimensional
        dataset that remembers where it was taken.

        The kind follows the curve's own axis, not the button: an "EDC" of
        a constant-energy contour runs along an angle, and is listed as an
        MDC-like profile, because what matters downstream is whether its
        axis is an energy.
        """
        from arpes_viewer.ui.viewers.curves import curve_dataset
        from arpes_viewer.ui.viewers.widgets import _is_energy_label

        kind = "edc" if _is_energy_label(payload["x_label"]) else "mdc"
        word = kind.upper()
        where = f"{payload['position']:.4g}"
        width = payload["half_width"]
        suffix = f"{word} @ {where}" + (f" ±{width:g}" if width > 0 else "")
        label = self.slice_label()
        name = f"{self.filename} [{suffix}]" + (f" {label}" if label else "")
        taken = set(self.existing_names())
        if name in taken:
            n = 2
            while f"{name} ({n})" in taken:
                n += 1
            name = f"{name} ({n})"
        position_label = payload.get("position_label") or "position"
        parameters = {"curve": word, "position": payload["position"],
                      "position_axis": position_label,
                      "half_width": width, "points_summed": payload["n_summed"],
                      "slice": label or ""}
        data = curve_dataset(
            kind, payload["x"], np.asarray(payload["y"], dtype=float)[:, None],
            [word], x_label=payload["x_label"],
            value_label=(f"Intensity (sum of {payload['n_summed']})"
                         if payload["n_summed"] > 1 else "Intensity"),
            name=name, step=f"take_{kind}", parameters=parameters,
            source_info=dict(getattr(self.data.scan, "info", {}) or {}),
            source=self.filename, source_path=getattr(self.data, "path", ""))
        self.datasetCreated.emit(data)
        self.statusBar().showMessage(f"Added “{name}” to the list")
        return data

    def _arm_figure_source(self, window):
        """Let a popped-out panel's figure composer reach the launcher's
        list (for further panels) and this dataset's own metadata (for an
        E_F line taken from the fit)."""
        window.source_info = dict(getattr(self.data.scan, "info", {}) or {})
        entries = getattr(self, "_dataset_entries", None)
        loader = getattr(self, "_dataset_loader", None)
        if callable(entries) and callable(loader):
            window.figure_source = {"entries": entries, "loader": loader}

    def panel_export_names(self):
        """A short name for each :meth:`image_panels` entry, in that order --
        what an export of that panel is called.

        The names already exist as the suffixes of :meth:`exportable_panels`
        ("Cut", "SpatialMap", ...), which are far better filenames than the
        panel's on-screen title; this default reuses them whenever the two
        lists line up, and a window whose lists are in a different order
        (the spatial scan) says so itself.
        """
        panels = self.exportable_panels()
        if panels and len(panels) == len(self.image_panels()):
            return tuple(entry[0] for entry in panels)
        return ()

    def arm_panel_exports(self):
        """Tell each panel what an export of it should be called and what
        metadata goes with it.

        Only plain values are handed over -- no bound method of this window,
        which would make the panel keep the window alive. The slice position
        is read back the other way round, by the panel asking its window at
        export time.
        """
        info = dict(getattr(getattr(self.data, "scan", None), "info", {}) or {})
        names = self.panel_export_names()
        for index, panel in enumerate(self.image_panels()):
            view = getattr(panel, "view", None)
            if view is None:
                continue
            view.export_prefix = self.export_stem()
            view.export_info = info
            view.export_source_path = getattr(self.data, "path", "") or ""
            if index < len(names):
                view.export_title = names[index]

    def _show_degrid(self, dialog):
        """Show a De-grid window made for this viewer, or raise the one it
        already has; its results go to the list."""
        existing = getattr(self, "_degrid_dialog", None)
        if dialog is None:
            return None
        if existing is not None and existing.isVisible():
            dialog.deleteLater()
            existing.raise_()
            return existing
        dialog.datasetsCreated.connect(
            lambda made: [self.datasetCreated.emit(one) for one in made])
        self._degrid_dialog = dialog
        dialog.show()
        return dialog

    def existing_names(self):
        """Names already in the launcher's list, so anything computed here
        can be given one that is free. Empty when no launcher is
        listening."""
        receiver = getattr(self, "_name_source", None)
        return list(receiver()) if callable(receiver) else []

    def export_stem(self) -> str:
        """A filesystem-safe basename for this window's exports.

        The window is titled after the dataset, which for a file holding
        several is "scan.nxs \u00b7 DeflX_0003" -- not something to feed a
        file dialog: the separator is not a legal Windows filename character,
        and splitext would cut at the wrong dot. So the entry, when there is
        one, is appended to the file's stem with an underscore.
        """
        name = self.filename
        entry = None
        if " \u00b7 " in name:
            name, entry = name.split(" \u00b7 ", 1)
        stem = os.path.splitext(name)[0]
        if entry:
            stem = f"{stem}_{entry}"
        return "".join(ch for ch in stem if ch.isalnum() or ch in "._- ") or "export"

    def size_to_data_aspect(self, view, extra_width=60, extra_height=260,
                            min_w=520, max_w=1500, min_h=520, max_h=1000):
        """Shape the window so an equal-aspect image fills it.

        With a 1:1 lock the view has to stretch whichever axis is short for
        the panel's shape, which is what leaves broad empty margins beside a
        tall-narrow contour in a wide window. Nothing inside the plot can fix
        that -- the cure is to open the window at the data's own aspect, so
        the lock has nothing to stretch. ``extra_height`` is everything above
        and below the image (two control rows, title, level bar, options,
        status bar), so it has to grow whenever a row is added. The user is free to resize
        afterwards (margins come back, as geometry demands) or to untick the
        ratio box for a tight fill on both axes.
        """
        extent = view.data_extent()
        if extent is None:
            return
        x0, x1, y0, y1 = extent
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        if dx <= 0 or dy <= 0:
            return
        height = min(max(self.height(), min_h), max_h)
        plot_height = max(height - extra_height, 100)
        width = int(round(plot_height * dx / dy)) + extra_width
        self.resize(int(min(max(width, min_w), max_w)), int(height))

    def showEvent(self, event):
        super().showEvent(event)
        # The first time: where this kind of viewer was last moved to (the
        # system's place -- the screen's centre -- until it has been moved),
        # or ``_default_position`` if its opener set one.
        placement.track(self, getattr(self, "_default_position", None))

    def closeEvent(self, event):
        # Each window owns one reference to its NxsData (and so to the open
        # file), and closing the window gives it back -- once. Qt delivers a
        # close event again to a window that is already closed (close() on a
        # hidden window, or the launcher closing everything at exit), and a
        # second release would take the reference of another window that
        # shares the file: the next read there fails with "identifier is not
        # of specified type".
        if getattr(self, "_released", False):
            super().closeEvent(event)
            return
        self._released = True
        for window in list(getattr(self, "figure_windows", ())):
            window.close()
        # Snapshots hold numpy copies of their own: they stay open, but must
        # not be left hanging off this window once it is gone.
        for window in list(self.popout_windows):
            try:
                if window.isVisible():
                    keep_alive(window)
            except RuntimeError:
                pass
        close_child_windows(self)
        try:
            self.data.close()
        except Exception:
            pass
        self.closed.emit(self)
        super().closeEvent(event)


# --------------------------------------------------------------------------
# Single cut
# --------------------------------------------------------------------------
def path_points(info) -> list:
    """The high-symmetry points a cut computed along a path records (the
    Calculated bands window writes ``calc.path`` as ``"Γ@0.0000
    M@0.5851 ..."``): ``[(distance, label), ...]``, or ``[]``."""
    text = (info or {}).get("calc.path")
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    points = []
    for part in str(text or "").split():
        label, _at, where = part.rpartition("@")
        try:
            points.append((float(where), label))
        except ValueError:
            continue
    return points if all(label for _d, label in points) else []


class CutWindow(ViewerWindow):
    """One E-vs-k spectrum (a scan taken at a single deflector position)."""

    def __init__(self, data, filename, colormap, flip):
        super().__init__(data, filename, colormap, flip)
        scan = data.scan
        self.statusBar().showMessage(
            "Right-click the image for the readout cursor: it reports the "
            "coordinates and value under it and draws the EDC and MDC through "
            "that point.")
        # The Fermi edge fit, the Fermi-surface correction, the k
        # conversion, the MDC and EDC fits, cut arithmetic and de-gridding
        # are buttons of the launcher's tool panel, so they are not repeated
        # here: one way in for each, always in sight.
        # a calculation saved along a path of high-symmetry points: their
        # names over the k axis (the k values stay below)
        self.path_points = path_points(scan.info)
        self.points_box = None
        if self.path_points:
            self.points_box = QCheckBox("High-symmetry points")
            self.points_box.setChecked(True)
            self.points_box.setToolTip(
                "Show the names of the path's high-symmetry points along the "
                "top of the cut, with a dashed line at each "
                + ", ".join(label for _d, label in self.path_points) + ".")
            self.points_box.toggled.connect(lambda *_: self._show_path_points())
        self.build_toolbar([self.points_box] if self.points_box else ())

        self.view = FrameImageView()
        # Titled from the axes themselves: a cut read from a file is an
        # E-vs-angle spectrum, but one computed along a path is energy
        # against distance, and the title should say so.
        title = (f"{scan.labels.get('y', 'E')} vs {scan.labels.get('x', 'k')}"
                 if scan.labels.get("x") else "E vs k (single cut)")
        self.panel = ImagePanel(title, self.view, curves=True, parent=self)
        self.root.addWidget(self.panel, stretch=1)

        self.view.set_axis_labels(scan.labels.get("x"), scan.labels.get("y"))
        self.view.set_frame(data.cut_frame, scan.x, scan.y)
        self._mark_path_corners()
        self._point_lines = []
        self._show_path_points()
        self.set_colormap(colormap, flip)
        self.apply_display_options()

    def _show_path_points(self):
        """The path's high-symmetry points on the top axis, with a dashed
        line at each, or none (the box unticked)."""
        if not self.path_points:
            return
        for line in self._point_lines:
            self.view.view_box.removeItem(line)
        self._point_lines = []
        top = self.view.plot.getAxis("top")
        shown = self.points_box is None or self.points_box.isChecked()
        if shown:
            top.setTicks([[(float(d), str(label)) for d, label in self.path_points], []])
            top.setStyle(showValues=True)
            for d, _label in self.path_points:
                line = pg.InfiniteLine(pos=float(d), angle=90, pen=pg.mkPen(
                    "#ffffff", width=1, style=Qt.DashLine))
                line.setZValue(24)
                self.view.view_box.addItem(line, ignoreBounds=True)
                self._point_lines.append(line)
        else:
            top.setTicks(None)
            top.setStyle(showValues=False)

    def image_panels(self):
        return (self.panel,)

    def exportable_panels(self):
        scan = self.data.scan
        if self.view.last_frame is None:
            return []
        return [("Cut", self.view.last_frame, scan.x, scan.y,
                 scan.labels.get("x", "k"), scan.labels.get("y", "E"))]

    # -- angle -> momentum -------------------------------------------------
    def open_cut_k_conversion(self, bound: bool = False):
        """The conversion dialog, modeless like the map's: the cut stays
        readable -- and its Γ line draggable -- while the angles are being
        settled. ``bound``: this window was opened for the conversion alone
        (the launcher's tool panel), so the two close together."""
        existing = getattr(self, "_cut_k_dialog", None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return existing
        dialog = CutKConversionDialog(self)
        self._cut_k_dialog = dialog

        def on_accepted():
            settings, name = dialog.settings(), dialog.output_name()
            self._cut_k_dialog = None
            self.run_cut_k_conversion(settings, name=name)
            if bound:
                self.close()

        def on_rejected():
            self._cut_k_dialog = None
            if bound:
                self.close()

        dialog.accepted.connect(on_accepted)
        dialog.rejected.connect(on_rejected)
        if bound:
            self.closed.connect(lambda *_: dialog.isVisible() and dialog.reject())
        dialog.show()
        dialog.raise_()
        return dialog

    def open_mdc_edc_fit(self, mode: str = "mdc"):
        """The MDC fit (``"mdc"``) or EDC fit (``"edc"``) panel on this cut.
        Modeless and a window of its own, because a fit is worked at over
        several minutes and the cut behind it is what the seeds are read
        from. One of each can be open."""
        from arpes_viewer.ui.panels.fit import (FitPanel, momentum_cut_reason,
                                   edc_cut_reason, FIT_MODES)

        reason = (momentum_cut_reason if mode == "mdc" else edc_cut_reason)(self.data)
        if reason:
            QMessageBox.information(self, FIT_MODES[mode], reason + ".")
            return None
        attribute = f"_fit_panel_{mode}"
        existing = getattr(self, attribute, None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return existing
        panel = FitPanel(self.data, self.filename, self,
                         self.colormap, self.flip, mode=mode)
        setattr(self, attribute, panel)
        panel.closed.connect(lambda *_: setattr(self, attribute, None))
        panel.datasetsCreated.connect(
            lambda made: [self.datasetCreated.emit(one) for one in made])
        panel.show()
        panel.raise_()
        return panel

    def run_cut_k_conversion(self, settings: dict, name: str = None):
        """Convert and list the result. Separate from the dialog so the
        conversion can be driven without one, which is how it is tested."""
        from arpes_viewer.tools.momentum.cutk import convert_cut, K_LABEL, K_RADIAL_LABEL

        scan = self.data.scan
        self.statusBar().showMessage("Converting the cut to k-space...")
        try:
            k_axis, energy, values, report = jobs.busy_work(
                self, "Converting the cut to k-space", convert_cut,
                scan.x, scan.y, self.data.cut_frame,
                **conversion_arguments(settings))
        except Exception as exc:
            QMessageBox.warning(self, "Cut k conversion", f"Conversion failed:\n{exc}")
            self.statusBar().showMessage("Cut k conversion failed")
            return None
        # The offset was added only to give k its kinetic energies; the
        # result stays on the axis the cut was on, or goes to E - E_F.
        energy, ef_kinetic = output_energy(energy, settings,
                                           subtracted_fermi_level(self.data))

        parameters = dict(settings)
        if parameters.get(OUTPUT_EF_KEY) is None:
            parameters.pop(OUTPUT_EF_KEY, None)
        # The distance from Gamma is the one number the axes cannot carry,
        # and the whole reason this conversion needs a reference: it travels
        # with the result so a cut reopened next week still says where it ran.
        parameters.update({key: report[key] for key in
                           ("k_perp", "k_perp_min", "k_perp_max", "bow",
                            "energy_drift", "k_step", "measured_fraction")})
        source_info = {key: value for key, value in scan.info.items()
                       if not key.startswith("kcut.")}
        energy_label = scan.labels.get("y", "Energy (eV)")
        if ef_kinetic:
            source_info["fitEF.ef_subtracted"] = ef_kinetic
            energy_label = "E - E_F (eV)"
        result = MemoryData(
            "cut", (np.asarray(k_axis, dtype=float), np.asarray(energy, dtype=float)),
            np.asarray(values, dtype=float),
            {"x": K_RADIAL_LABEL if settings.get("radial") else K_LABEL,
             "y": energy_label},
            source_label=name or f"{self.filename} [k]",
            parameters=parameters, prefix="kcut",
            source_path=getattr(self.data, "path", ""),
            source_info=source_info,
            source_motors=dict(scan.fourd_info))
        self.datasetCreated.emit(result)
        self.statusBar().showMessage(
            f"Converted to k: {values.shape[0]}x{values.shape[1]}, "
            f"{report['measured_fraction'] * 100:.0f}% measured, "
            f"k⊥ = {abs(report['k_perp']):.4g} Å⁻¹ "
            f"-- added to the file list")
        return result

    def _mark_path_corners(self):
        """A cut taken along a path of several segments records where one
        segment ends and the next begins; mark them, so a kink in a band is not mistaken for
        physics when it is only a corner in the path."""
        joints = self.data.scan.info.get("arbcut.joints")
        if joints is None:
            return
        for position in np.atleast_1d(joints):
            line = pg.InfiniteLine(pos=float(position), angle=90,
                                   pen=pg.mkPen("#2f7a3f", width=2, style=Qt.DashLine))
            line.setZValue(25)
            self.view.view_box.addItem(line, ignoreBounds=True)

    # -- Fermi-surface correction -----------------------------------------
    def fs_angle_axis(self):
        return self.data.scan.x

    def fs_angle_label(self) -> str:
        return self.data.scan.labels.get("x", "angle")

    # -- the detector grid ----------------------------------------------------
    def open_degrid(self):
        """The De-grid window for this cut (see :mod:`ui.panels.degrid`).
        Not in this window's menu -- it is the tool panel's -- but kept for
        scripts and tests."""
        from arpes_viewer.ui.panels.degrid import open_degrid
        return self._show_degrid(open_degrid(
            self, self.data, self.filename,
            entries=getattr(self, "_dataset_entries", None),
            loader=getattr(self, "_dataset_loader", None),
            existing_names=self.existing_names, colormap=self.colormap,
            flip=self.flip))

    def fs_correction_target(self):
        """The cut itself: (angle, energy), corrected into a new cut."""
        scan = self.data.scan
        return (np.asarray(self.data.cut_frame, dtype=float), scan.x, scan.y,
                0, 1, "cut", lambda new_energy: (np.asarray(scan.x, dtype=float),
                                                 new_energy))


class SpemCutWindow(CutWindow):
    """The spectrum of a spatial scan, in the cut viewer: E vs k at the map's
    cursor (or summed over the map's selection box), with every tool a cut
    window has acting on the spectrum on screen.

    It belongs to its :class:`SpatialScanWindow`: made by it, fed by it, and
    closed with it -- closing either one closes both. It holds no reference
    to the map window (a weak one only), so neither keeps the other alive
    once they are closed.

    A box dragged out on the spectrum (:class:`DragBox`), and its
    right-click entry "Update the map with this box", integrate the spatial
    map over the box's k and E (:attr:`selectionApplied`). Moving this
    window's readout cursor afterwards leaves the integration: the full map
    comes back (:attr:`selectionCleared`). While the map draws a spectrum against position, the two lines of
    the band that spectrum is integrated over are drawn here too
    (:attr:`rangeChanged`).
    """

    selectionApplied = pyqtSignal()
    selectionCleared = pyqtSignal()
    rangeChanged = pyqtSignal()

    def __init__(self, spem: "SpatialScanWindow"):
        import weakref

        source = spem.data
        scan = source.scan
        labels = scan.labels or {}
        is_4d = source.kind == "spem_4d"
        if is_4d:
            x_axis, x_label = scan.k, labels.get("k") or "k"
            frame = source.frame_at(*spem._pixel)
        else:
            x_axis, x_label = scan.y, labels.get("y") or "y"
            frame = source.frame_at_x(len(scan.x) // 2)
        # The spectrum on screen as a cut of its own: the cut window's tools
        # (k conversion, band straightening, saving the slice) read
        # data.cut_frame, which is whatever this window shows now.
        data = MemoryData(
            "cut", (np.asarray(x_axis, dtype=float), np.asarray(scan.z, dtype=float)),
            np.asarray(frame, dtype=float),
            {"x": x_label, "y": labels.get("z") or "E"},
            source_label=f"{spem.filename} [spectrum]",
            source_path=getattr(source, "path", "") or "",
            source_info=dict(getattr(scan, "info", {}) or {}),
            source_motors=dict(getattr(scan, "fourd_info", {}) or {}))
        super().__init__(data, spem.filename, spem.colormap, spem.flip)
        self._spem = weakref.ref(spem)
        self.frame_label = ""
        self.setWindowTitle(f"{spem.filename}  [{source.kind} · spectrum]")
        self.resize(760, 820)
        self.panel.title_label.setText(
            f"{labels.get('z') or 'E'} vs {x_label} at the cursor")
        self.statusBar().showMessage(
            "The spectrum at the map's cursor. Drag on it to draw a box, then "
            "right-click: Update the map with this box.")
        #: None, or "E"/"k": which spectrum against position the map draws
        self.range_mode = None
        self.range_region = None
        self._ranges = {}            # the band last used in each mode
        self.selection_box = None
        if not is_4d:
            return

        self.panel.selection_row_enabled = False
        self.selection_box = DragBox(self.view, "Update the map with this box",
                                     parent=self)
        self.selection_box.applied.connect(self.selectionApplied.emit)
        # removing the box keeps the integrated map; moving the cursor
        # leaves it (owner, 2026-12-08: no menu entry for that)
        self.selection_box.reset.connect(self.selectionCleared.emit)
        self._cursor_indices = None
        self.view.readoutMoved.connect(self._spectrum_cursor_moved)
        self.view.readoutToggled.connect(self._spectrum_cursor_toggled)
        self.selection_box.drawn.connect(lambda: self.statusBar().showMessage(
            "Box drawn: right-click, Update the map with this box."))
        strip = QWidget()
        row = QHBoxLayout(strip)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.range_widget = QWidget()
        band = QHBoxLayout(self.range_widget)
        band.setContentsMargins(0, 0, 0, 0)
        band.setSpacing(4)
        self.range_caption = section_label("Band")
        band.addWidget(self.range_caption)
        self.range_boxes = []
        for text in ("from", "to"):
            band.addWidget(QLabel(text))
            spin = QDoubleSpinBox()
            spin.setDecimals(4)
            spin.setRange(-1e9, 1e9)
            spin.setMaximumWidth(90)
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(self._range_typed)
            band.addWidget(spin)
            self.range_boxes.append(spin)
        row.addWidget(self.range_widget)
        row.addStretch(1)
        self.range_strip = scroll_strip(strip)
        self.root.insertWidget(1, self.range_strip)
        # the row holds only the band: shown with it
        self.range_strip.setVisible(False)

    def slice_label(self) -> str:
        return self.frame_label

    def _spectrum_cursor_toggled(self, on):
        self._cursor_indices = self.view.readout_indices() if on else None

    def _spectrum_cursor_moved(self, ix, iy):
        """The readout cursor moved to another point: a map integrated over
        a box of this spectrum gives way to the full map again. (Switching
        the cursor on is not a move.)"""
        previous, self._cursor_indices = self._cursor_indices, (ix, iy)
        if previous is None or previous == (ix, iy):
            return
        if self.selection_box is not None and self.selection_box.result_shown:
            self.selection_box.clear_result()

    def show_frame(self, frame, label: str = ""):
        """Put a new spectrum on screen (the map's cursor moved, or its box
        was integrated)."""
        frame = np.asarray(frame, dtype=float)
        scan = self.data.scan
        scan.value = frame
        self.view.set_frame(frame, scan.x, scan.y)
        self.panel.sync_curve_source()
        self.panel.sync_level_range()
        self.frame_label = label
        self.panel.title_label.setText(
            f"{scan.labels.get('y')} vs {scan.labels.get('x')}"
            + (f" — {label}" if label else ""))

    # -- the band a spectrum against position is integrated over -------------
    def set_range_mode(self, mode):
        """Draw the two lines of the band (``"E"``: two k values, vertical
        lines; ``"k"``: two energies, horizontal lines), or none (None)."""
        if self.range_region is not None:
            self._ranges[self.range_mode] = self.range_values()
            self.view.view_box.removeItem(self.range_region)
            self.range_region = None
        self.range_mode = mode
        if self.selection_box is None:
            return
        self.range_strip.setVisible(mode is not None)
        if mode is None:
            return
        axis = self._range_axis()
        lo, hi = float(np.nanmin(axis)), float(np.nanmax(axis))
        values = self._ranges.get(mode) or (lo + (hi - lo) / 3, hi - (hi - lo) / 3)
        region = pg.LinearRegionItem(
            values=values, orientation="vertical" if mode == "E" else "horizontal",
            brush=pg.mkBrush(255, 255, 255, 28),
            pen=pg.mkPen("#ffd166", width=2, style=Qt.DashLine),
            hoverBrush=pg.mkBrush(255, 255, 255, 50))
        region.setZValue(30)
        # Only the two lines take the mouse. The shaded band sits above the
        # selection box, so with the band transparent to the mouse a drag
        # there reaches the box underneath (or draws a new one); the band
        # itself moves by its lines or by the typed from/to.
        region.setMovable(False)
        for line in region.lines:
            line.setMovable(True)
        self.view.view_box.addItem(region, ignoreBounds=True)
        self.range_region = region
        region.sigRegionChanged.connect(self._follow_region)
        region.sigRegionChangeFinished.connect(lambda *_: self.rangeChanged.emit())
        name = self.data.scan.labels.get("x" if mode == "E" else "y") or mode
        self.range_caption.setText(f"Band in {name}")
        self.range_widget.setToolTip(
            "What the spectra against position beside the map are integrated "
            "over: drag the two dashed lines, or type their positions.")
        self._follow_region()

    def _range_axis(self):
        scan = self.data.scan
        return np.asarray(scan.x if self.range_mode == "E" else scan.y, dtype=float)

    def range_values(self):
        """The band's two ends, low first, or None with no band shown."""
        if self.range_region is None:
            return None
        lo, hi = self.range_region.getRegion()
        return (min(lo, hi), max(lo, hi))

    def set_range(self, lo: float, hi: float):
        """Move the band's two lines (and so redraw the spectra against
        position)."""
        if self.range_region is None:
            raise RuntimeError("no band shown: tick a spectrum against position first")
        self.range_region.setRegion((float(lo), float(hi)))
        self.rangeChanged.emit()

    def range_slice(self):
        """The band as a slice of indices into its axis -- at least one
        point, the nearest, when the band falls between two."""
        axis = self._range_axis()
        values = self.range_values()
        if values is None:
            return slice(None)
        lo, hi = values
        inside = np.nonzero((axis >= lo) & (axis <= hi))[0]
        if inside.size == 0:
            nearest = int(np.argmin(np.abs(axis - 0.5 * (lo + hi))))
            return slice(nearest, nearest + 1)
        return slice(int(inside.min()), int(inside.max()) + 1)

    def _follow_region(self, *_):
        values = self.range_values()
        if values is None:
            return
        for spin, value in zip(self.range_boxes, values):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)

    def _range_typed(self, *_):
        if self.range_region is not None:
            self.set_range(self.range_boxes[0].value(), self.range_boxes[1].value())

    def closeEvent(self, event):
        first = not getattr(self, "_released", False)
        super().closeEvent(event)
        if first:
            # the spectrum is a copy; let it go with the window
            self.data.scan.value = None
            self.range_region = None


# --------------------------------------------------------------------------
# Real-space scans
# --------------------------------------------------------------------------
#: the two spectra against position the spatial map can show beside and
#: under itself: the spectral axis kept, and the one integrated over
PROFILE_MODES = {"E": "E vs position", "k": "k vs position"}


def _place_image(item, array_rc, x_axis, y_axis):
    """Draw ``array_rc`` -- rows along ``y_axis``, columns along ``x_axis``
    (pyqtgraph is row-major here) -- on its axes, pixel-centred. Descending
    axes are flipped first, so the picture always lands the right way up."""
    array = np.asarray(array_rc, dtype=float)
    x = np.asarray(x_axis, dtype=float)
    y = np.asarray(y_axis, dtype=float)
    if x.size > 1 and x[-1] < x[0]:
        x, array = x[::-1], array[:, ::-1]
    if y.size > 1 and y[-1] < y[0]:
        y, array = y[::-1], array[::-1, :]
    dx = (x[-1] - x[0]) / (x.size - 1) if x.size > 1 else 1.0
    dy = (y[-1] - y[0]) / (y.size - 1) if y.size > 1 else 1.0
    finite = array[np.isfinite(array)]
    levels = ((float(finite.min()), float(finite.max()))
              if finite.size and finite.max() > finite.min() else (0.0, 1.0))
    item.setImage(np.nan_to_num(array), autoLevels=False, levels=levels)
    from PyQt5.QtCore import QRectF
    item.setRect(QRectF(float(x[0] - dx / 2), float(y[0] - dy / 2),
                        float(dx * x.size), float(dy * y.size)))


class SpatialScanWindow(ViewerWindow):
    """The spatial map of a real-space scan. The spectrum at the cursor has
    a window of its own (:class:`SpemCutWindow`, the cut viewer), so each
    can be sized and placed on its own; the two open together and close
    together.

    A box dragged out on the map (:class:`DragBox`) is integrated into the
    spectrum window when its right-click entry "Update the spectrum with
    this box" is chosen. Above the map, two mutually exclusive boxes draw,
    beside and under the map, energy (or k) against position through the
    cursor -- integrated over the band between the two lines drawn on the
    spectrum.
    """

    def __init__(self, data, filename, colormap, flip):
        super().__init__(data, filename, colormap, flip)
        scan = data.scan
        labels = scan.labels
        self.setWindowTitle(f"{filename}  [{data.kind} · spatial map]")
        self.resize(820, 820)
        is_4d = data.kind == "spem_4d"

        self.build_toolbar()
        self.statusBar().showMessage(
            "Drag the readout cursor to move the spectrum's pixel (the spectrum "
            "has its own window). Drag elsewhere to draw a box, then right-click: "
            "Update the spectrum with this box.")

        self.spatial_view = SpatialImageView()
        self.spatial_panel = ImagePanel("Spatial overview", self.spatial_view,
                                        lock_ratio=True, parent=self)

        self.frame_label = ""   # what the spectrum window currently holds
        #: Whether the spatial panel shows the scan's Y axis horizontally.
        #: The file says which stage was scanned first, and that is what this
        #: program calls X -- but a lab whose own convention is the other way
        #: round would see its maps transposed, so the view can be flipped
        #: without touching the data. Only the *display* swaps: the cursor
        #: readout, every export and every saved slice keep the axes the
        #: measurement had.
        self.swap_xy = False
        self._spatial_map = None      # the current map in (y, x) data order
        #: the measured pixel under the red target, (y index, x index)
        self._pixel = (len(scan.y) // 2, len(scan.x) // 2)
        #: None, or which spectrum against position is drawn: "E" or "k"
        self.profile_mode = None
        self.profile_boxes = {}
        self.selection_box = None
        self.right_profile = self.bottom_profile = None
        #: the line spectra beyond the side pictures (see line_cursor)
        self.far_right_curve = self.far_bottom_curve = None
        self._profile_items = ()
        self._profile_arrays = None
        #: "right" / "bottom" -> the line cursor on that side picture
        self.line_cursors = {"right": None, "bottom": None}
        self.line_cursor_actions = {}
        # The side spectra read a line of the cube; while the target is being
        # dragged they wait until it rests a moment, not every pixel crossed.
        self._profile_timer = QTimer(self)
        self._profile_timer.setSingleShot(True)
        self._profile_timer.setInterval(120)
        self._profile_timer.timeout.connect(self.refresh_profiles)

        if is_4d:
            self.spatial_panel.selection_row_enabled = False
            self.selection_box = DragBox(
                self.spatial_view, "Update the spectrum with this box",
                parent=self)
            # "Integrate around the cursor": the spectrum summed over the
            # pixels within these distances of the cursor (0 = its pixel).
            # Hidden boxes holding the half-widths; set by ticking the
            # map's right-click entry and dragging the box's handles.
            self.cursor_half = {}
            for slot, values in (("x", scan.x), ("y", scan.y)):
                values = np.asarray(values, dtype=float)
                step = float(np.median(np.abs(np.diff(values)))) if values.size > 1 else 1.0
                spin = QDoubleSpinBox(self)
                spin.hide()
                spin.setDecimals(4)
                spin.setRange(0.0, float(np.ptp(values)) if values.size > 1 else 0.0)
                spin.setSingleStep(step or 1.0)
                spin.setToolTip(f"Half-width of the window along {slot}, in the "
                                "axis's units; one step is one pixel.")
                spin.valueChanged.connect(self._cursor_window_changed)
                self.cursor_half[slot] = spin
            # Right-click -> Integrate around the cursor: a box around the
            # cursor whose handles are dragged to size it
            self.spatial_view.enable_cursor_integration(True)
            self.spatial_view.readoutWindowDragged.connect(self._cursor_window_dragged)
            strip = QWidget()
            row = QHBoxLayout(strip)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            row.addWidget(section_label("Spectrum vs position"))
            for key, text in PROFILE_MODES.items():
                box = QCheckBox(text)
                box.setToolTip(
                    f"Draw {'energy' if key == 'E' else 'k'} against position "
                    "through the cursor, beside and under the map, integrated "
                    f"over the {'k' if key == 'E' else 'energy'} band between the "
                    "two lines in the spectrum window. One of the two at a time.")
                box.toggled.connect(lambda on, key=key: self._profile_box_toggled(key, on))
                row.addWidget(box)
                self.profile_boxes[key] = box
            row.addStretch(1)
            self.root.addWidget(scroll_strip(strip))
            self._build_profile_views()
        self.root.addWidget(self.spatial_panel, stretch=1)

        if is_4d:
            self._set_spatial_map(data.spatial_overview)
        else:  # spem_1d
            self.spatial_view.set_axis_labels(labels.get("x"), labels.get("y"))
            self.spatial_view.set_data(data.line_kmap.T, scan.x, scan.y)
        # The readout cursor picks the pixel: on from the start.
        self.spatial_view.set_readout_cursor_visible(True)

        # The spectrum, in the cut viewer.
        self.cut_window = SpemCutWindow(self)
        self.cut_window.datasetCreated.connect(self.datasetCreated.emit)
        self.cut_window.closed.connect(self._on_cut_closed)
        self.cut_window.selectionApplied.connect(self._on_frame_selection)
        self.cut_window.selectionCleared.connect(self._restore_overview)
        self.cut_window.rangeChanged.connect(self._schedule_profiles)
        if self.selection_box is not None:
            self.selection_box.applied.connect(self._on_spatial_selection)
            self.selection_box.drawn.connect(self._on_spatial_box_drawn)
            self.selection_box.reset.connect(self._follow_cursor_again)
        if is_4d:
            self._show_frame_at(*self._pixel)
        else:
            self._show_frame_at_x(len(scan.x) // 2)

        self.spatial_view.enable_popout_action(True, "Open this position in a new window")
        self.spatial_view.pixelChanged.connect(self._on_cursor_moved)
        self.spatial_view.popoutRequested.connect(self.open_popout)
        self.spatial_view.view_box.sigStateChanged.connect(self._sync_profile_axes)

        self._apply_default_orientation()
        self.set_colormap(colormap, flip)
        self.apply_display_options()

    def image_panels(self):
        return (self.spatial_panel,)

    def panel_export_names(self):
        return ("SpatialMap",)

    def slice_label(self) -> str:
        return self.frame_label

    # -- the two windows open and close together -----------------------------
    def showEvent(self, event):
        super().showEvent(event)
        cut = self.cut_window
        if cut is None:
            return
        # The launcher's hooks are set after this window is made, so they
        # are handed on when it first goes on screen.
        for name in ("_name_source", "_dataset_opener", "_dataset_entries",
                     "_dataset_loader"):
            setattr(cut, name, getattr(self, name, None))
        if not cut.isVisible():
            # To the right of the map the first time, kept on the screen;
            # after that where the person last put a SPEM spectrum.
            geometry = self.frameGeometry()
            cut._default_position = QPoint(geometry.right() + 8, geometry.top())
            cut.show()

    def _on_cut_closed(self, window):
        """The spectrum window went: the map goes with it."""
        if window is self.cut_window:
            self._detach_cut()
            self.close()

    def _detach_cut(self):
        """Let go of the spectrum window and every connection to it."""
        cut, self.cut_window = self.cut_window, None
        if cut is None:
            return None
        for signal, slot in ((cut.closed, self._on_cut_closed),
                             (cut.datasetCreated, self.datasetCreated.emit),
                             (cut.selectionApplied, self._on_frame_selection),
                             (cut.selectionCleared, self._restore_overview),
                             (cut.rangeChanged, self._schedule_profiles)):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        return cut

    def closeEvent(self, event):
        if not getattr(self, "_released", False):
            self._profile_timer.stop()
            cut = self._detach_cut()
            if cut is not None:
                try:
                    cut.close()
                except RuntimeError:
                    pass
            for item in self._profile_items:
                item.clear()
            self._profile_items = ()
            self._profile_arrays = None
            for plot in (self.far_right_curve, self.far_bottom_curve):
                if plot is not None:
                    plot.getPlotItem().clear()
            self._spatial_map = None
        super().closeEvent(event)

    # -- which way round the spatial map is drawn -------------------------
    def _set_spatial_map(self, map_yx, reset_cursor: bool = True):
        """Draw a spatial map given in the data's own (y, x) order, the way
        round the swap setting asks for."""
        scan = self.data.scan
        labels = scan.labels
        self._spatial_map = np.asarray(map_yx)
        if self.swap_xy:
            self.spatial_view.set_axis_labels(labels.get("y"), labels.get("x"))
            self.spatial_view.set_data(self._spatial_map.T, scan.y, scan.x,
                                       reset_cursor=reset_cursor)
        else:
            self.spatial_view.set_axis_labels(labels.get("x"), labels.get("y"))
            self.spatial_view.set_data(self._spatial_map, scan.x, scan.y,
                                       reset_cursor=reset_cursor)

    def _apply_default_orientation(self):
        """Draw the spatial map the way its beamline does, where the loader
        said how (``Spatial.swap_xy`` / ``Spatial.invert_x`` /
        ``Spatial.invert_y`` in the metadata -- set for ANTARES scans only,
        see ``loader.beamlines.antares.antares_spatial_orientation``). Anything else
        keeps the plotting default. Display only, and only the starting
        state: right-click "swap" and the view bar's "Inv" boxes still
        change it, and the data keeps the order the file has."""
        info = getattr(self.data.scan, "info", {}) or {}

        def flag(key):
            value = info.get(key)
            if value is None:
                return None
            if isinstance(value, (bytes, np.bytes_)):
                value = value.decode("utf-8", "replace")
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "yes")
            return bool(value)

        # Swap first: it carries any inversion with it, and the inversions
        # below are for the screen axes as they end up.
        if flag("Spatial.swap_xy") and self.data.kind == "spem_4d":
            self.set_swap_xy(True)
        for axis, key in ((0, "Spatial.invert_x"), (1, "Spatial.invert_y")):
            value = flag(key)
            if value is not None:
                self.spatial_view.set_axis_inverted(axis, value)

    def set_swap_xy(self, on: bool):
        """Exchange the spatial panel's two axes, keeping the cursor on the
        same measured pixel."""
        on = bool(on)
        if on == self.swap_xy or self._spatial_map is None:
            return
        cursor = self.spatial_view.cursor_position()
        # A reversed axis stays reversed when it moves to the other side:
        # the direction belongs to the measured axis, not to the screen.
        inverted = (self.spatial_view.axis_inverted(0),
                    self.spatial_view.axis_inverted(1))
        self.spatial_view.set_axis_inverted(0, inverted[1])
        self.spatial_view.set_axis_inverted(1, inverted[0])
        self.swap_xy = on
        self._set_spatial_map(self._spatial_map, reset_cursor=False)
        # The pixel the cursor was on has not moved; its coordinates have
        # swapped places, so the cursor follows them -- and so does the
        # selection box, on screen and as remembered.
        if cursor is not None:
            self.spatial_view.set_cursor_position(cursor[1], cursor[0])
        if self.selection_box is not None:
            self.selection_box.transpose()
        self._draw_cursor_window()
        self.spatial_panel.sync_level_range()
        self.set_colormap(self.colormap, self.flip)
        self.spatial_view.fit_to_data()
        view_bar = getattr(self, "view_bar", None)
        if view_bar is not None and view_bar.panels:
            view_bar.sync_from_view()
        self._sync_profile_axes()
        self.refresh_profiles()
        self.statusBar().showMessage(
            "Spatial map drawn with Y horizontal" if on
            else "Spatial map drawn with X horizontal")

    def _axis_names(self):
        """Short names of the scan's two spatial axes for readouts -- the
        stage ("ST", "PIX") where the title carries one, else x/y."""
        labels = self.data.scan.labels or {}
        names = []
        for slot in ("x", "y"):
            title = str(labels.get(slot) or "").split(" (")[0].strip()
            names.append(title if title and title not in ("X", "Y") else slot)
        return tuple(names)

    def _data_pixel(self, row: int, col: int):
        """(y index, x index) for a pixel the *display* reported."""
        return (col, row) if self.swap_xy else (row, col)

    # -- cursor / frames -------------------------------------------------
    def _show_frame_at(self, row, col):
        scan = self.data.scan
        nx, ny = self._axis_names()
        self.frame_label = f"{nx}={scan.x[col]:.4g}, {ny}={scan.y[row]:.4g}"
        if self.cut_window is not None:
            self.cut_window.show_frame(self.data.frame_at(row, col), self.frame_label)
        self.statusBar().showMessage(f"pixel ({self.frame_label})")

    def _show_frame_at_x(self, xi):
        scan = self.data.scan
        self.frame_label = f"{self._axis_names()[0]}={scan.x[xi]:.4g}"
        if self.cut_window is not None:
            self.cut_window.show_frame(self.data.frame_at_x(xi), self.frame_label)
        self.statusBar().showMessage(self.frame_label)

    def _on_cursor_moved(self, row, col):
        if self.data.kind != "spem_4d":
            self._show_frame_at_x(col)
            return
        pixel = self._data_pixel(row, col)
        moved, self._pixel = pixel != self._pixel, pixel
        # A spectrum summed over a box gives way to the cursor as soon as the
        # cursor goes to another pixel (owner, 2026-12-08). Redrawing the map
        # the other way round keeps the pixel: that is not a move.
        if self.selection_box is not None and self.selection_box.result_shown:
            if moved:
                self.selection_box.clear_result()      # shows the cursor's
        else:
            self._show_cursor_spectrum()
        self._schedule_profiles()

    def cursor_window(self):
        """The half-widths ``(x, y)`` the spectrum at the cursor is summed
        over, in the scan's units; (0, 0) = the pixel alone."""
        if not getattr(self, "cursor_half", None):
            return 0.0, 0.0
        return self.cursor_half["x"].value(), self.cursor_half["y"].value()

    def set_cursor_window(self, x_half: float = None, y_half: float = None):
        """Sum the spectrum at the cursor over the pixels within ``x_half``
        and ``y_half`` of it (the scan's units; None keeps one)."""
        changed = False
        for slot, value in (("x", x_half), ("y", y_half)):
            spin = self.cursor_half[slot]
            if value is not None and abs(spin.value() - float(value)) > 1e-12:
                spin.blockSignals(True)
                spin.setValue(float(value))
                spin.blockSignals(False)
                changed = True
        if changed:                       # one spectrum for both widths
            self._cursor_window_changed()
        return self.cursor_window()

    def _cursor_window_dragged(self, x_half, y_half):
        """The box around the cursor resized on the map (or the menu entry
        ticked or unticked): ``(x_half, y_half)`` in the picture's axes,
        the box's -- which reaches half a pixel beyond the centres taken."""
        if not getattr(self, "cursor_half", None):
            return
        if self.swap_xy:
            x_half, y_half = y_half, x_half
        values = []
        for slot, half in (("x", x_half), ("y", y_half)):
            # the pixels whose centres are inside the box, whole ones: the
            # box then snaps to their edges
            step = self.cursor_half[slot].singleStep()
            values.append(float(np.floor(max(float(half), 0.0) / step + 1e-6)) * step)
        self.set_cursor_window(*values)
        self._draw_cursor_window()

    def _cursor_window_changed(self, *_):
        self._draw_cursor_window()
        if self.selection_box is not None and self.selection_box.result_shown:
            self.selection_box.clear_result()          # shows the cursor's
        else:
            self._show_cursor_spectrum()

    def _draw_cursor_window(self):
        """The dashed box around the cursor: over the whole pixels taken,
        half a step beyond the centres each way; none for a single pixel."""
        if not getattr(self, "cursor_half", None):
            return
        hx, hy = self.cursor_window()
        steps = [self.cursor_half[s].singleStep() / 2 for s in ("x", "y")]
        box = (hx + steps[0], hy + steps[1]) if (hx or hy) else (0.0, 0.0)
        self.spatial_view.set_readout_box(*(box[::-1] if self.swap_xy else box))
        self.spatial_view.set_integration_checked(bool(hx or hy))

    def _cursor_ranges(self):
        """The (y, x) index slices the cursor's window covers."""
        scan = self.data.scan
        row, col = self._pixel
        hx, hy = self.cursor_window()
        out = []
        for values, centre, half in ((scan.y, row, hy), (scan.x, col, hx)):
            values = np.asarray(values, dtype=float)
            inside = np.flatnonzero(np.abs(values - values[centre])
                                    <= half + 1e-9 * max(1.0, abs(half)))
            out.append(slice(int(inside.min()), int(inside.max()) + 1))
        return tuple(out)

    def _show_cursor_spectrum(self):
        """The spectrum at the cursor: its pixel's, or summed over the
        cursor's window (Integrate around the cursor)."""
        if self.data.kind != "spem_4d":
            return None
        hx, hy = self.cursor_window()
        if not (hx or hy):
            self._show_frame_at(*self._pixel)
            return None
        rows, cols = self._cursor_ranges()
        scan = self.data.scan
        row, col = self._pixel
        frame = self.data.frame_over_region(rows, cols)
        count = (rows.stop - rows.start) * (cols.stop - cols.start)
        nx, ny = self._axis_names()
        self.frame_label = (f"{nx}={scan.x[col]:.4g}±{hx:g}, "
                            f"{ny}={scan.y[row]:.4g}±{hy:g} ({count} pixels)")
        if self.cut_window is not None:
            self.cut_window.show_frame(frame, self.frame_label)
        self.statusBar().showMessage(f"summed around the cursor: {self.frame_label}")
        return frame

    # -- region integration (from the right-click menu only) ---------------
    def _on_spatial_box_drawn(self):
        self.statusBar().showMessage(
            "Box drawn: right-click, Update the spectrum with this box.")

    def _follow_cursor_again(self):
        """The box's sum let go (the cursor moved): the spectrum follows the
        cursor again."""
        if self.data.kind == "spem_4d":
            self._show_cursor_spectrum()

    def _on_spatial_selection(self):
        """The map's box applied: the spectrum summed over it."""
        if self.data.kind != "spem_4d" or self.cut_window is None:
            return None
        ranges = self.spatial_view.selection_index_ranges()
        if ranges is None:
            return None
        (ia0, ia1), (ib0, ib1) = ranges
        # The ranges come back in display order; swapped, the horizontal one
        # is the scan's Y.
        (ix0, ix1), (iy0, iy1) = (((ib0, ib1), (ia0, ia1)) if self.swap_xy
                                  else ((ia0, ia1), (ib0, ib1)))
        scan = self.data.scan
        frame = jobs.busy_work(self, "Integrating the selection",
                               self.data.frame_over_region,
                               slice(iy0, iy1 + 1), slice(ix0, ix1 + 1))
        nx, ny = self._axis_names()
        self.frame_label = (f"{nx}[{scan.x[ix0]:.4g}..{scan.x[ix1]:.4g}], "
                            f"{ny}[{scan.y[iy0]:.4g}..{scan.y[iy1]:.4g}] integrated")
        self.cut_window.show_frame(frame, self.frame_label)
        self.statusBar().showMessage(
            f"Spectrum integrated over {self.spatial_view.selection_summary()}")
        return frame

    def _on_frame_selection(self):
        """The spectrum's box applied: the map summed over its (k, E)."""
        if self.data.kind != "spem_4d" or self.cut_window is None:
            return None
        ranges = self.cut_window.view.selection_index_ranges()
        if ranges is None:
            return None
        (ik0, ik1), (ie0, ie1) = ranges
        smap = jobs.busy_work(self, "Integrating the selection",
                              self.data.spatial_over_region,
                              slice(ik0, ik1 + 1), slice(ie0, ie1 + 1))
        # The cursor stays put: this changes what the map shows, not which
        # pixel the user was looking at.
        self._set_spatial_map(smap, reset_cursor=False)
        self.spatial_panel.sync_level_range()
        self.set_colormap(self.colormap, self.flip)
        self.statusBar().showMessage(
            f"Spatial map integrated over {self.cut_window.view.selection_summary()}")
        return smap

    def _restore_overview(self):
        """The spectrum's cursor moved after a box integrated the map: the
        full map again."""
        if self.data.kind != "spem_4d":
            return
        self._set_spatial_map(self.data.spatial_overview, reset_cursor=False)
        self.spatial_panel.sync_level_range()
        self.set_colormap(self.colormap, self.flip)
        self.statusBar().showMessage("Spatial map summed over the whole spectrum")

    # -- spectra against position, beside and under the map -----------------
    def _build_profile_views(self):
        """Two pictures in the spatial panel's free cells: on the right the
        spectral axis (horizontal) against the map's vertical axis, under it
        the map's horizontal axis against the spectral axis (vertical),
        each sharing its spatial axis with the map."""
        self.right_profile = pg.PlotWidget()
        self.bottom_profile = pg.PlotWidget()
        self.right_profile.setMinimumWidth(90)
        self.bottom_profile.setMinimumHeight(90)
        self.right_profile.hideAxis("left")
        self.bottom_profile.hideAxis("bottom")
        items = []
        for plot in (self.right_profile, self.bottom_profile):
            strip_stock_menu(plot.getPlotItem())
            plot.getPlotItem().showAxes(True, showValues=(
                plot is self.bottom_profile, False, False, plot is self.right_profile))
            box = plot.getPlotItem().getViewBox()
            box.setDefaultPadding(0.0)
            box.disableAutoRange()
            item = pg.ImageItem()
            plot.addItem(item)
            items.append(item)
        self._profile_items = tuple(items)
        self.right_profile.getPlotItem().setYLink(self.spatial_view.view)
        self.bottom_profile.getPlotItem().setXLink(self.spatial_view.view)

        # The line spectra a line cursor on a side picture reads out: beyond
        # the right picture intensity against the map's vertical axis, below
        # the bottom one intensity against its horizontal axis.
        self.far_right_curve = pg.PlotWidget()
        self.far_bottom_curve = pg.PlotWidget()
        self.far_right_curve.setMinimumWidth(80)
        self.far_bottom_curve.setMinimumHeight(80)
        self.far_right_curve.hideAxis("left")
        self.far_bottom_curve.hideAxis("bottom")
        self.far_right_curve.setLabel("bottom", "Intensity")
        self.far_bottom_curve.setLabel("left", "Intensity")
        for plot in (self.far_right_curve, self.far_bottom_curve):
            strip_stock_menu(plot.getPlotItem())
            plot.showGrid(x=True, y=True, alpha=0.25)
        self.far_right_curve.getPlotItem().setYLink(self.spatial_view.view)
        self.far_bottom_curve.getPlotItem().setXLink(self.spatial_view.view)
        self._line_curves = {
            "right": self.far_right_curve.plot(pen=pg.mkPen(AXIS_COLORS["energy"], width=2)),
            "bottom": self.far_bottom_curve.plot(pen=pg.mkPen(AXIS_COLORS["energy"], width=2))}
        self.spatial_panel.set_side_views(self.right_profile, self.bottom_profile,
                                          self.far_right_curve, self.far_bottom_curve)

        for side, plot, where in (("right", self.right_profile, "on the right"),
                                  ("bottom", self.bottom_profile, "below")):
            menu = plot.getPlotItem().getViewBox().menu
            menu.addSeparator()
            action = _menu_action(menu, f"Line cursor (its spectrum {where})")
            action.setCheckable(True)
            action.setToolTip("A line at one energy (or k) across this picture, "
                              f"and the intensity along it plotted {where}.")
            action.toggled.connect(lambda on, side=side: self.set_line_cursor(side, on))
            self.line_cursor_actions[side] = action

    def _profile_box_toggled(self, key: str, on: bool):
        if on:
            self.set_profile_mode(key)
        elif self.profile_mode == key:
            self.set_profile_mode(None)

    def set_profile_mode(self, mode):
        """Show energy (``"E"``) or k (``"k"``) against position beside and
        under the map, or neither (None). The two are exclusive."""
        if mode not in (None, *PROFILE_MODES):
            raise ValueError(f"profile mode must be None, 'E' or 'k', not {mode!r}")
        if self.data.kind != "spem_4d":
            mode = None
        for key, box in self.profile_boxes.items():
            if box.isChecked() != (key == mode):
                box.blockSignals(True)
                box.setChecked(key == mode)
                box.blockSignals(False)
        changed = mode != self.profile_mode
        self.profile_mode = mode
        if self.right_profile is None:
            return
        if changed:
            # a line cursor sits at an energy or a k: it does not carry over
            self._profile_arrays = None
            middle = self._spectral_middle()
            for line in self.line_cursors.values():
                if line is not None and middle is not None:
                    line.blockSignals(True)
                    line.setValue(middle)
                    line.blockSignals(False)
        self._show_side_views()
        if self.cut_window is not None:
            self.cut_window.set_range_mode(mode)
        if mode is None:
            self._profile_timer.stop()
            for item in self._profile_items:
                item.clear()
            self._profile_arrays = None
            return
        labels = self.data.scan.labels
        spectral = labels.get("z" if mode == "E" else "k") or mode
        self.right_profile.setLabel("bottom", spectral)
        self.bottom_profile.setLabel("left", spectral)
        self._sync_profile_axes()
        self.refresh_profiles()

    def _schedule_profiles(self):
        if self.profile_mode is not None:
            self._profile_timer.start()

    def _show_side_views(self):
        mode = self.profile_mode
        self.spatial_panel.show_side_views(
            mode is not None,
            far_right=self.line_cursors["right"] is not None,
            far_bottom=self.line_cursors["bottom"] is not None)

    def _sync_profile_axes(self, *_):
        """Keep the side pictures' spatial axes reversed when the map's are."""
        if self.right_profile is None:
            return
        view = self.spatial_view
        for plot in (self.bottom_profile, self.far_bottom_curve):
            plot.getPlotItem().getViewBox().invertX(view.axis_inverted(0))
        for plot in (self.right_profile, self.far_right_curve):
            plot.getPlotItem().getViewBox().invertY(view.axis_inverted(1))

    # -- line cursors on the side pictures -------------------------------------
    def set_line_cursor(self, side: str, on: bool = True, value: float = None):
        """Put a line cursor on the ``"right"`` or ``"bottom"`` side picture
        (or take it off): a line at one energy (or k), and the intensity
        along it against position plotted beyond that picture -- further
        right, or further down. ``value`` places it; by default it starts
        in the middle of the spectral axis."""
        if side not in self.line_cursors:
            raise ValueError(f"side must be 'right' or 'bottom', not {side!r}")
        if self.right_profile is None:
            return None
        action = self.line_cursor_actions.get(side)
        if action is not None and action.isChecked() != bool(on):
            action.blockSignals(True)
            action.setChecked(bool(on))
            action.blockSignals(False)
        plot = self.right_profile if side == "right" else self.bottom_profile
        line = self.line_cursors[side]
        if not on:
            if line is not None:
                plot.getPlotItem().removeItem(line)
                self.line_cursors[side] = None
                self._line_curves[side].setData([], [])
            self._show_side_views()
            return None
        if line is None:
            line = pg.InfiniteLine(angle=90 if side == "right" else 0, movable=True,
                                   pen=pg.mkPen(AXIS_COLORS["energy"], width=2),
                                   hoverPen=pg.mkPen("#ffffff", width=3))
            line.setZValue(20)
            plot.getPlotItem().addItem(line, ignoreBounds=True)
            middle = self._spectral_middle()
            line.setValue(0.0 if middle is None else middle)
            line.sigPositionChanged.connect(lambda *_, side=side: self._update_line_curve(side))
            self.line_cursors[side] = line
        if value is not None:
            line.setValue(float(value))
        self._show_side_views()
        self._update_line_curve(side)
        return line

    def _spectral_middle(self):
        spectral = self._spectral_axis()
        return None if spectral is None else float(spectral[len(spectral) // 2])

    def _spectral_axis(self):
        if self.profile_mode is None:
            return None
        scan = self.data.scan
        return np.asarray(scan.z if self.profile_mode == "E" else scan.k, dtype=float)

    def line_curve(self, side: str):
        """``(position_axis, intensity, spectral_value)`` the line cursor
        on ``side`` reads, or None."""
        line = self.line_cursors.get(side)
        arrays = self._profile_arrays
        if line is None or arrays is None:
            return None
        spectral = self._spectral_axis()
        value = float(line.value())
        if not np.isfinite(value):
            return None
        j = int(np.argmin(np.abs(spectral - value)))
        if side == "right":
            values, _x, positions = arrays["right"]
            return np.asarray(positions), np.asarray(values)[:, j], float(spectral[j])
        values, positions, _y = arrays["bottom"]
        return np.asarray(positions), np.asarray(values)[j, :], float(spectral[j])

    def _update_line_curve(self, side: str):
        line = self.line_cursors.get(side)
        if line is None:
            return
        curve = self.line_curve(side)
        item = self._line_curves[side]
        if curve is None:
            item.setData([], [])
            return
        positions, intensity, at = curve
        if side == "right":
            item.setData(intensity, positions)
        else:
            item.setData(positions, intensity)
        name = self.data.scan.labels.get("z" if self.profile_mode == "E" else "k") \
            or self.profile_mode
        self.statusBar().showMessage(f"Line cursor at {name} = {at:.4g}")

    def profile_arrays(self):
        """``{"right": (values, x_axis, y_axis), "bottom": (...)}``, each
        ``values`` rows along ``y_axis`` and columns along ``x_axis``, or
        None with no profile mode on. Read through the cursor's pixel over
        the spectrum window's band."""
        mode = self.profile_mode
        cut = self.cut_window
        if mode is None or cut is None or self.data.kind != "spem_4d":
            return None
        scan = self.data.scan
        band = cut.range_slice()
        kslice, eslice = (band, slice(None)) if mode == "E" else (slice(None), band)
        spectral = np.asarray(scan.z if mode == "E" else scan.k, dtype=float)
        yi, xi = self._pixel
        along_x = self.data.spatial_profile("x", yi, kslice, eslice, mode)
        along_y = self.data.spatial_profile("y", xi, kslice, eslice, mode)
        x_pos, y_pos = np.asarray(scan.x, dtype=float), np.asarray(scan.y, dtype=float)
        if self.swap_xy:
            # across the screen is the scan's Y
            horizontal, h_axis, vertical, v_axis = along_y, y_pos, along_x, x_pos
        else:
            horizontal, h_axis, vertical, v_axis = along_x, x_pos, along_y, y_pos
        return {"bottom": (horizontal.T, h_axis, spectral),
                "right": (vertical, spectral, v_axis)}

    def refresh_profiles(self):
        arrays = self.profile_arrays()
        if arrays is None:
            return None
        self._profile_arrays = arrays
        right, bottom = self._profile_items
        _place_image(bottom, *arrays["bottom"])
        _place_image(right, *arrays["right"])
        spectral = arrays["right"][1]
        lo, hi = float(np.nanmin(spectral)), float(np.nanmax(spectral))
        self.right_profile.getPlotItem().getViewBox().setXRange(lo, hi, padding=0)
        self.bottom_profile.getPlotItem().getViewBox().setYRange(lo, hi, padding=0)
        self._tint_profiles()
        for side in self.line_cursors:
            self._update_line_curve(side)
        return arrays

    def _tint_profiles(self):
        from arpes_viewer.tools.output import colormaps
        try:
            lut = colormaps.get_lut(self.colormap, flip=self.flip)
        except Exception:                                   # noqa: BLE001
            return
        for item in self._profile_items:
            item.setLookupTable(lut)

    def set_colormap(self, name: str, flip: bool):
        super().set_colormap(name, flip)
        if self._profile_items:
            self._tint_profiles()

    # -- comparison snapshots --------------------------------------------
    def open_popout(self):
        cut = self.cut_window
        frame = None if cut is None else cut.view.last_frame
        if frame is None:
            return None
        scan = cut.data.scan
        window = FrameWindow(f"{self.filename}  @ {self.frame_label or 'current view'}",
                             frame, scan.x, scan.y,
                             x_label=cut.view.x_label,
                             y_label=cut.view.y_label,
                             colormap=self.colormap, flip=self.flip,
                             **cut._display_levels(frame))
        self._arm_figure_source(window)
        window.closed.connect(lambda w: self.popout_windows.remove(w)
                              if w in self.popout_windows else None)
        self.popout_windows.append(window)
        window.show()
        self.statusBar().showMessage(f"Opened snapshot ({len(self.popout_windows)} open)")
        return window

    def exportable_panels(self):
        scan = self.data.scan
        labels = scan.labels
        if self._spatial_map is not None:
            # Always the measurement's own orientation, whichever way the
            # panel happens to be drawn: an exported map should not depend on
            # how it was being looked at.
            return [("SpatialMap", np.asarray(self._spatial_map).T, scan.x, scan.y,
                     labels.get("x", "x"), labels.get("y", "y"))]
        if self.spatial_view._image2d is not None:
            return [("SpatialMap", self.spatial_view._image2d.T, scan.x, scan.y,
                     labels.get("x", "x"), labels.get("y", "y"))]
        return []


class ContourWindow(ViewerWindow):
    """The constant-energy contour of a deflector map -- what a map file
    opens on by default, since that is the view you navigate the cube from.

    The two buttons open the orthogonal cuts, each in its own window, so a
    contour and one or both cuts can sit side by side rather than competing
    for space in one layout. Re-clicking a button raises the window that is
    already open instead of making a duplicate.

    "Map k conversion" turns the measurement into a momentum-space map (see
    ``tools.momentum.kspace``); the result is emitted on :attr:`kMapCreated` for the
    launcher to list, rather than replacing what this window shows.
    """

    #: a converted k-space map, for the launcher to add to its list
    kMapCreated = pyqtSignal(object)

    def __init__(self, data, filename, colormap, flip):
        super().__init__(data, filename, colormap, flip)
        self.angle_defl, self.angle_slit, self.E, cube = data.angle_cube
        # Read from the file once browsing starts, not once per slice: a
        # constant-energy plane touches every page of the file, so each
        # tick of the energy slider would otherwise cost a whole-file read
        # (loader.cubecache).
        self.cube = CubeCache(cube)
        labels = data.scan.labels
        self.defl_label = labels.get("x", "angle (deflector)")
        self.slit_label = labels.get("k", "angle (along slit)")
        self.energy_label = labels.get("z", "Energy (eV)")
        self.cut_windows = {}

        # Kept on the window itself: the two cuts are how a map is navigated.
        # "Scan-axis", not "deflector": the map's first axis is whatever was
        # scanned -- a deflector angle, a manipulator rotation, or a photon
        # energy in a kz map -- and the tooltip names the one this map has.
        self.defl_cut_button = QPushButton("Scan-axis cut")
        self.defl_cut_button.setToolTip(
            f"Open the cut along the scanned axis ({self.defl_label}) against "
            f"energy, integrated over the slit-angle window.")
        self.slit_cut_button = QPushButton("Slit cut")
        self.slit_cut_button.setToolTip(
            "Open the slit-vs-energy cut, integrated over the deflector-angle window.")
        self.defl_cut_button.clicked.connect(lambda: self.open_cut("deflector"))
        self.slit_cut_button.clicked.connect(lambda: self.open_cut("slit"))
        # The Brillouin zone once overlaid on this dataset (tool panel:
        # Brillouin zone...), kept with it: shown or hidden here.
        self.bz_check = QCheckBox("Brillouin zone")
        self.bz_check.setToolTip(
            "Show the Brillouin zone overlaid on this dataset before. To draw "
            "another, use Brillouin zone... in the tool panel.")
        self.bz_check.toggled.connect(self._show_saved_zone)
        self.bz_check.setVisible(self.saved_zone() is not None)

        # Everything else is in the Functions menu.
        self.arbcut_action = self.add_function(
            "Arbitrary cut...", self.open_arbitrary_cut,
            "Cut along a path of up to six points picked on this contour, "
            "instead of along one of the two axes.")
        # The k and kz conversions, aligning a kz map's Fermi levels,
        # de-gridding, overlaying a Brillouin zone and the slice series
        # figure are the launcher tool panel's; a zone overlaid before is
        # shown with the tick box above.
        self.build_toolbar((self.defl_cut_button, self.slit_cut_button,
                            self.bz_check))
        self.figure_windows = []

        self.e_control = _SliceControl("Energy (eV)", "eV", 0.05, self)
        self.root.addWidget(self.e_control)

        self.view = FrameImageView()
        self.panel = ImagePanel(
            f"Constant-E contour: {self.defl_label} vs {self.slit_label}",
            self.view, equal_ratio_option=True, lock_ratio=True, parent=self)
        self.root.addWidget(self.panel, stretch=1)

        self.view.set_axis_labels(self.defl_label, self.slit_label)
        self.e_control.configure(len(self.E), self.E)
        self.e_control.changed.connect(self.refresh_contour)
        self.refresh_contour()
        self.set_colormap(colormap, flip)
        self.apply_display_options()
        # Open at the contour's own aspect so the 1:1 lock has nothing to
        # stretch; without this a tall-narrow map leaves wide empty margins.
        self.size_to_data_aspect(self.view)
        self.view.fit_to_data()

        # One cursor for this contour and its cut windows (ui.viewers.cursorlink):
        # red for the deflector axis, green for the slit, blue for energy.
        self.panel.set_axis_colors(AXIS_COLORS["defl"], AXIS_COLORS["slit"])
        self.cursor_link = CursorLink(self)
        self.cursor_link.add(self, self.panel, x_axis="defl", y_axis="slit",
                             control=self.e_control, control_axis="energy")

    def image_panels(self):
        return (self.panel,)

    @staticmethod
    def index_window(axis, centre_idx, half_width):
        centre_idx = int(np.clip(centre_idx, 0, len(axis) - 1))
        if half_width <= 0:
            return np.array([centre_idx])
        centre = axis[centre_idx]
        idxs = np.nonzero((axis >= centre - half_width) & (axis <= centre + half_width))[0]
        return idxs if idxs.size else np.array([centre_idx])

    def slab(self, key):
        """``self.cube[key]``, with a wait cursor while the one read of the
        whole cube happens (see :class:`loader.cubecache.CubeCache`)."""
        if not self.cube.load_pending():
            return self.cube[key]
        self.statusBar().showMessage("Reading the map into memory...")
        try:
            jobs.busy_work(self, "Reading the map into memory", self.cube.load)
        finally:
            self.statusBar().clearMessage()
        return self.cube[key]

    def full_cube(self):
        """The whole cube as a real numpy array.

        ``self.cube`` wraps a :class:`loader.scan.LazyCube` reading
        from the file as it is sliced, which is what makes opening a map
        instant and lets a browsed-but-unused map cost nothing; once the map
        is being browsed it is held in memory, and this is a copy of that
        rather than another read of the file. An algorithm
        that needs every point -- a k conversion, an arbitrary cut, a page
        of slices -- has to have it read, and says so here rather than
        relying on a lazy array quacking like an ndarray in every last
        respect (it forwards indexing and ``np.asarray``, not ndarray's own
        methods).
        """
        return np.asarray(self.cube)

    def refresh_contour(self):
        ei = self.e_control.index
        idxs = self.index_window(self.E, ei, self.e_control.half_width)
        self.e_control.show_value(self.E[ei], idxs, self.E)
        self.view.set_frame(self.e_control.combine(self.slab((slice(None), slice(None), idxs)), 2),
                            self.angle_defl, self.angle_slit)
        self.panel.sync_level_range()
        self.set_colormap(self.colormap, self.flip)

    def open_kz_conversion(self):
        """Angle and photon energy to k_par and k_z, with the inner
        potential chosen against the lattice's own periodicity.

        Modeless, like the other cube tools: the preview and the two-point
        period measurement happen inside the dialog, but the contour behind
        it stays usable for comparison.
        """
        from arpes_viewer.ui.panels.kzconv import KzConversionDialog

        existing = getattr(self, "_kzconv_dialog", None)
        if existing is not None:
            existing.raise_()
            existing.activateWindow()
            return existing
        dialog = KzConversionDialog(self)
        dialog.datasetsCreated.connect(
            lambda made: [self.datasetCreated.emit(one) for one in made])
        self._kzconv_dialog = dialog
        dialog.finished.connect(lambda *_: setattr(self, "_kzconv_dialog", None))
        dialog.show()
        return dialog

    def open_kz_processing(self):
        """Calibrate a photon-energy scan against its own Fermi edges.

        Modeless, and for a reason that is not the usual one: the box it
        works from is dragged on the *slit cut* window, which this opens
        alongside. A modal dialog would make that impossible.
        """
        from arpes_viewer.ui.panels.kzmap import KzMapProcessDialog

        existing = getattr(self, "_kz_dialog", None)
        if existing is not None:
            existing.raise_()
            existing.activateWindow()
            return existing
        dialog = KzMapProcessDialog(self)
        dialog.datasetsCreated.connect(
            lambda made: [self.datasetCreated.emit(one) for one in made])
        self._kz_dialog = dialog
        dialog.finished.connect(lambda *_: setattr(self, "_kz_dialog", None))
        dialog.show()
        return dialog

    def open_degrid(self):
        """De-grid the whole map (see :mod:`ui.panels.degrid`). Not in this
        window's menu -- it is the tool panel's -- but kept for scripts and
        tests."""
        from arpes_viewer.ui.panels.degrid import open_degrid
        return self._show_degrid(open_degrid(
            self, self.data, self.filename, existing_names=self.existing_names,
            colormap=self.colormap, flip=self.flip))

    def _cut_closed(self, which: str):
        """A cut window went. A contour that was never put on screen -- made
        only so that a cut could be opened from the main list -- has nothing
        left to do once its last cut is gone, so it closes too (releasing
        the file)."""
        self.cut_windows.pop(which, None)
        if (not self.cut_windows and not self.isVisible()
                and not getattr(self, "_closing", False)
                and not getattr(self, "_released", False)):
            self.close()

    def show_map(self):
        """Put the contour on screen (for a cut opened from the list)."""
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        self._closing = True
        # The cut windows are views into this map -- they follow its cursor
        # and hand their De-grid button to it -- so they close with it.
        # Leaving them open would also leave them reachable only through
        # this closed window, which the cycle collector then reclaims while
        # they are still on screen (a hard crash in pyqtgraph).
        for window in list(self.cut_windows.values()):
            try:
                window.close()
            except RuntimeError:
                pass
        self.cut_windows.clear()
        super().closeEvent(event)

    def open_cut(self, which: str):
        window = self.cut_windows.get(which)
        if window is not None:
            window.raise_()
            window.activateWindow()
            return window
        window = MapCutWindow(self, which)
        self.adopt_child(window)
        window.closed.connect(lambda w, key=which: self._cut_closed(key))
        self.cut_windows[which] = window
        window.set_colormap(self.colormap, self.flip)
        # Its cursor is this contour's, seen from the side: the slit cut's
        # horizontal axis is the slit angle and its slider the deflector
        # angle; the deflector cut the other way round.
        along, across = (("slit", "defl") if which == "slit" else ("defl", "slit"))
        self.cursor_link.add(window, window.panel, x_axis=along, y_axis="energy",
                             control=window.control, control_axis=across)
        window.show()
        return window

    def exportable_panels(self):
        if self.view.last_frame is None:
            return []
        return [("ConstE_contour", self.view.last_frame, self.angle_defl, self.angle_slit,
                 self.defl_label, self.slit_label)]

    def slice_label(self) -> str:
        idx = self.e_control.index
        return f"{self.E[idx]:.4g} eV (ind {idx + 1})"

    # -- arbitrary-direction cut -------------------------------------------
    # -- a page of slices, as one figure ----------------------------------
    def slice_axes(self):
        """``(axes, labels)`` of the cube in the order it is stored, which
        is what the slicing dialog and :func:`slice_panels` work in."""
        labels = (self.defl_label, self.slit_label, self.energy_label)
        return (self.angle_defl, self.angle_slit, self.E), labels

    def open_slice_figure(self):
        """Ask for the slices (the dialog), then make the figure
        (:meth:`slice_figure`)."""
        from arpes_viewer.ui.panels.figure import SliceSeriesDialog

        axes, labels = self.slice_axes()
        dialog = SliceSeriesDialog(self, axes, labels, kind=self.data.kind,
                                   colormap=self.colormap, flip=self.flip,
                                   zone=self.saved_zone())
        if dialog.exec_() != QDialog.Accepted:
            return None
        return self.slice_figure(**dialog.settings())

    def slice_figure(self, *, values, axis: int = 2, half_width: float = 0.0,
                     cols: int = 3, titles: bool = True,
                     nominal_titles: bool = True, shared: bool = True,
                     colormap: str = None, flip: bool = None,
                     percentiles=(0.0, 100.0), gamma: float = 1.0,
                     zone: bool = True, zone_style: str = "solid",
                     show: bool = True, high_factor: float = 1.0,
                     zone_color: str = None, zone_width: float = 0.6,
                     zone_labels: bool = True):
        """The slice-series figure without the dialog: what scripts and
        agents call, since the dialog is modal and would block them.

        ``values`` are the positions along ``axis`` (0, 1, 2: the cube's
        first, second, third axis; 2 is energy for a map); each panel sums
        the planes within ``half_width`` of its value and is titled with the
        value asked for (``nominal_titles``). ``colormap``/``flip`` default
        to the window's; ``percentiles`` and ``gamma`` set each panel's
        colour scale; ``zone`` draws the map's saved Brillouin zone on
        constant-energy panels. Returns the FigureWindow, or None.
        """
        from arpes_viewer.ui.panels.figure import FigureWindow, slice_panels

        axes, labels = self.slice_axes()
        try:
            cube = jobs.busy_work(self, "Reading the map", self.full_cube)
        except Exception as exc:
            QMessageBox.warning(self, "Slice figure", f"Could not read it:\n{exc}")
            return None
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            panels = slice_panels(
                cube, axes, labels, axis=int(axis), values=list(values),
                half_width=float(half_width), titles=titles,
                nominal_titles=nominal_titles,
                colormap=colormap or self.colormap,
                flip=self.flip if flip is None else bool(flip),
                percentiles=percentiles, gamma=gamma,
                zone=self.saved_zone() if zone else None,
                zone_style=zone_style, high_factor=high_factor,
                zone_color=zone_color, zone_width=zone_width,
                zone_labels=zone_labels)
        except Exception as exc:
            QMessageBox.warning(self, "Slice figure", f"Could not slice it:\n{exc}")
            return None
        finally:
            QApplication.restoreOverrideCursor()
        if not panels:
            return None

        window = FigureWindow(panels, f"Slice series — {self.filename}",
                              parent=None, dataset_source=self._figure_source())
        window.figure.fit_grid(int(cols))
        window.figure.letter_panels()
        window.figure.style.shared_levels = bool(shared)
        # Both axes of a constant-energy slice are angles or momenta, so an
        # equal scale is the honest default there and nowhere else.
        window.figure.style.equal_aspect = int(axis) == 2
        window.refresh()
        window.closed.connect(lambda w: self.figure_windows.remove(w)
                              if w in self.figure_windows else None)
        self.figure_windows.append(window)
        if show:
            window.show()
        self.statusBar().showMessage(
            f"{len(panels)} slices laid out as a figure")
        return window

    def _figure_source(self):
        entries = getattr(self, "_dataset_entries", None)
        loader = getattr(self, "_dataset_loader", None)
        if callable(entries) and callable(loader):
            return {"entries": entries, "loader": loader}
        return None

    def open_arbitrary_cut(self):
        """Collect the path, then cut along it. Modeless, like the other
        picking dialogs: the points are picked on the contour behind it."""
        existing = getattr(self, "_arbcut_dialog", None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return None

        dialog = ArbitraryCutDialog(self)
        self._arbcut_dialog = dialog
        self.statusBar().showMessage(
            "Click the contour to place the path's points, then press Plot cut.")

        def on_accepted():
            points, name = dialog.points(), dialog.name_box.text().strip()
            separate = dialog.separate_cb.isChecked()
            self._arbcut_dialog = None
            self.run_arbitrary_cut(points, name=name, separate=separate)

        dialog.accepted.connect(on_accepted)
        dialog.rejected.connect(lambda: setattr(self, "_arbcut_dialog", None))
        dialog.show()
        dialog.raise_()
        return dialog

    def run_arbitrary_cut(self, points, name: str = None, separate: bool = False,
                          open_window: bool = True):
        """Sample the cube along ``points`` and list the result.

        Split from the dialog so it can be driven directly (which is how the
        tests exercise it). Returns the datasets it created.
        """
        name = name or f"{self.filename} [arb cut]"
        unit = _unit_of(self.defl_label)
        distance_label = f"Distance along path ({unit})" if unit else "Distance along path"
        try:
            full_cube = self.full_cube
            distance, energy, values, joints = jobs.busy_work(
                self, "Cutting the map along the path",
                lambda: arbitrary_cut(self.angle_defl, self.angle_slit, self.E,
                                      full_cube(), points))
        except Exception as exc:
            QMessageBox.warning(self, "Arbitrary cut", f"The cut failed:\n{exc}")
            return []

        source_info = {k: v for k, v in self.data.scan.info.items()
                       if not k.startswith("arbcut.")}
        created = []
        if separate:
            # One dataset per segment, each starting from distance 0.
            edges = list(joints) + [float(distance[-1])]
            start = 0.0
            for i, end in enumerate(edges):
                mask = (distance >= start - 1e-9) & (distance <= end + 1e-9)
                seg_points = [points[i], points[i + 1]]
                created.append(self._make_cut_dataset(
                    f"{name} {i + 1}", distance[mask] - distance[mask][0], energy,
                    values[mask], distance_label,
                    {"points": seg_points, "segment": i + 1}, source_info))
                start = end
        else:
            created.append(self._make_cut_dataset(
                name, distance, energy, values, distance_label,
                {"points": list(points), "joints": list(map(float, joints))},
                source_info))

        for data in created:
            self.datasetCreated.emit(data)
        self.statusBar().showMessage(
            f"Arbitrary cut: {len(points)} points, {values.shape[0]} samples "
            f"-- added {len(created)} dataset(s) to the file list")
        if open_window and created:
            self.open_computed(created[0])
        return created

    def _make_cut_dataset(self, name, distance, energy, values, distance_label,
                          parameters, source_info):
        return MemoryData(
            "cut", (np.asarray(distance, dtype=float), np.asarray(energy, dtype=float)),
            np.asarray(values, dtype=float),
            {"x": distance_label, "y": self.energy_label},
            source_label=name, parameters=parameters, prefix="arbcut",
            source_path=getattr(self.data, "path", ""),
            source_info=source_info,
            source_motors=dict(self.data.scan.fourd_info))

    # -- angle -> momentum ------------------------------------------------
    def readout_position(self):
        """The readout cursor's (deflector angle, slit angle), or None if it
        is not switched on. This is what the conversion dialog reads to place
        the k-space origin."""
        cursor = getattr(self.view, "readout_cursor", None)
        if cursor is None:
            return None
        x, y = cursor.pos()
        return float(x), float(y)

    def open_k_conversion(self, bound: bool = False):
        """Ask for the conversion settings, then convert this map to k-space.

        ``bound``: this window was opened for the conversion alone (the
        launcher's tool panel does that), so it closes with the dialog --
        once the conversion it started has finished -- and the dialog
        closes with it.

        The dialog is deliberately **modeless**: its whole premise is that
        the user drags the readout cursor on the contour behind it to choose
        the origin, and a modal dialog would swallow those clicks -- the
        contour could only be touched by closing the dialog first. So it is
        shown rather than exec'd, and the conversion runs from its
        ``accepted`` signal.

        The readout cursor is switched on first if it is not already, since
        an empty pair of offset boxes would be a poor way to ask for a point.
        """
        existing = getattr(self, "_kconv_dialog", None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return None

        if getattr(self.view, "readout_cursor", None) is None:
            self.view.set_readout_cursor_visible(True)
        self.statusBar().showMessage(
            "Drag the readout cursor to the point that should become "
            "k = (0, 0), then press Convert.")

        dialog = KConversionDialog(self)
        dialog.setModal(False)
        self._kconv_dialog = dialog
        if dialog.restored:
            # Show where the remembered Γ is on this map.
            dialog.place_cursor()
        else:
            dialog.follow_cursor()
        self._close_after_conversion = bound

        # Keep the boxes on the cursor while the user drags it around. This
        # holds for a dialog that opened with remembered settings too.
        follow = lambda *_: dialog.follow_cursor()
        self.view.readoutMoved.connect(follow)

        def cleanup(clear_cursor: bool = False):
            try:
                self.view.readoutMoved.disconnect(follow)
            except TypeError:
                pass
            self._kconv_dialog = None
            # The picking overlays and the cursor exist to set up *this*
            # conversion; once it has run they are leftovers on the contour,
            # so the picture goes back to what it was.
            self.view.stop_point_picking()
            self.view.clear_overlays()
            if clear_cursor:
                self.view.set_readout_cursor_visible(False)
                action = getattr(self.view, "action_readout", None)
                if action is not None and action.isChecked():
                    action.blockSignals(True)
                    action.setChecked(False)
                    action.blockSignals(False)

        def on_accepted():
            settings = dialog.settings()
            name = dialog.output_name()
            cleanup(clear_cursor=True)
            self.run_k_conversion(settings, name=name)

        def on_rejected():
            cleanup()
            self.statusBar().showMessage("k conversion cancelled")
            if bound:
                self.close()

        dialog.accepted.connect(on_accepted)
        dialog.rejected.connect(on_rejected)
        if bound:
            self.closed.connect(lambda *_: dialog.isVisible() and dialog.reject())
        dialog.show()
        dialog.raise_()
        return dialog

    def _conversion_over(self):
        """A conversion this window was opened for has ended: close it."""
        if getattr(self, "_close_after_conversion", False):
            self._close_after_conversion = False
            self.close()

    def first_axis_is_an_angle(self) -> bool:
        """Whether this map's first axis is an emission angle.

        The same acquisition records a photon-energy, temperature or
        gate-voltage series, and the loader asks which it is. Converting any
        of the others to momentum would produce a picture that looks
        entirely plausible and means nothing, so the k conversion checks.
        """
        from arpes_viewer.loader import registry
        return registry.role_is_angle(self.data.scan)

    def run_k_conversion(self, settings: dict, name: str = None,
                         background: bool = True):
        """Do the conversion and hand the result to whoever is listening.

        Split from :meth:`open_k_conversion` so the conversion can be driven
        without a dialog (which is how the tests exercise it, with
        ``background=False`` so the answer is back when the call returns).

        The conversion itself is the longest thing this program does on a
        map -- it interpolates the whole cube onto a new grid -- so it goes
        to a worker thread. The cube is read *before* the thread starts: the
        GUI keeps slicing the same file to repaint, and HDF5 here is not
        built for two threads at once.
        """
        from arpes_viewer.ui.common import jobs
        from arpes_viewer.tools.momentum.kspace import convert_map

        from arpes_viewer.loader import registry
        problem = registry.k_conversion_problem(self.data.scan)
        if problem and self.first_axis_is_an_angle():
            QMessageBox.information(
                self, "k conversion",
                f"This map cannot be converted to momentum: {problem}.")
            self._conversion_over()
            return None
        if not self.first_axis_is_an_angle():
            role = self.data.scan.info.get("axis0.role", "not an angle")
            QMessageBox.information(
                self, "k conversion",
                f"This map's first axis was loaded as “{role}”, not an "
                f"emission angle, so converting it to momentum would not "
                f"mean anything.\n\nIf that is wrong, re-open the file from "
                f"the loader and set the first axis to an angle.")
            self._conversion_over()
            return None

        defl, slit, energy_axis = self.angle_defl, self.angle_slit, self.E
        full_cube = self.full_cube

        def work(report):
            # the read of the whole cube is the slow part of a big map: in
            # the job too, so the progress window shows it
            report(None, "Reading the cube...")
            cube = full_cube()
            report(None, "Converting to k-space...")
            return convert_map(defl, slit, energy_axis, cube,
                               **conversion_arguments(settings))

        if background:
            started = jobs.run_job(
                self, "k conversion", work,
                on_done=lambda result: (self._finish_k_conversion(result, settings, name),
                                        self._conversion_over()),
                on_error=lambda exc: (self._failed_k_conversion(exc),
                                      self._conversion_over()),
                on_cancel=lambda: (self.statusBar().showMessage("k conversion cancelled"),
                                   self._conversion_over()))
            if started:
                self.statusBar().showMessage("Converting to k-space...")
                return None
            self.statusBar().showMessage("Another operation is running.")
            self._conversion_over()
            return None

        try:
            result = work(lambda *a, **k: None)
        except Exception as exc:
            self._failed_k_conversion(exc)
            self._conversion_over()
            return None
        finished = self._finish_k_conversion(result, settings, name)
        self._conversion_over()
        return finished

    def _failed_k_conversion(self, exc):
        QMessageBox.warning(self, "k conversion", f"Conversion failed:\n{exc}")
        self.statusBar().showMessage("k conversion failed")

    def _finish_k_conversion(self, result, settings: dict, name: str = None):
        """Wrap the converted cube up as a dataset and announce it. Runs on
        the GUI thread, whether the conversion ran here or on a worker."""
        kx, ky, energy, cube = result
        shifted = subtracted_fermi_level(self.data)
        # The offset was added only to give k its kinetic energies; the
        # result stays on the axis the map was on, or goes to E - E_F.
        energy, ef_kinetic = output_energy(energy, settings, shifted)

        source_info = {k: v for k, v in self.data.scan.info.items()
                       if not k.startswith("kconv.")}
        if ef_kinetic:
            source_info["fitEF.ef_subtracted"] = ef_kinetic
        parameters = dict(settings)
        if parameters.get(OUTPUT_EF_KEY) is None:
            parameters.pop(OUTPUT_EF_KEY, None)
        kdata = KMapData(kx, ky, energy, cube,
                         source_label=name or f"{self.filename} [k]",
                         parameters=parameters,
                         source_path=getattr(self.data, "path", ""),
                         source_info=source_info,
                         source_motors=dict(self.data.scan.fourd_info))
        if shifted:
            kdata.scan.labels["z"] = self.energy_label
        elif ef_kinetic:
            kdata.scan.labels["z"] = "E - E_F (eV)"
        self.kMapCreated.emit(kdata)
        finite = float(np.isfinite(cube).mean() * 100.0)
        stored = np.dtype(cube.dtype).name
        if settings.get("precision") == "float16" and stored != "float16":
            stored += " (values out of float16's range)"
        self.statusBar().showMessage(
            f"Converted to k-space: {cube.shape[0]}x{cube.shape[1]}x{cube.shape[2]} "
            f"{stored}, {finite:.0f}% inside the light cone -- added to the file list")
        return kdata

    # -- Brillouin-zone overlay ---------------------------------------------
    #: where the drawn zone is kept in the dataset's info, as JSON
    BZ_KEY = "bz.overlay"

    def saved_zone(self):
        """The zone overlaid on this dataset before, or None."""
        import json
        text = (self.data.scan.info or {}).get(self.BZ_KEY)
        if not text:
            return None
        try:
            return json.loads(text) if isinstance(text, str) else None
        except ValueError:
            return None

    def _show_saved_zone(self, on: bool):
        self.view.show_bz_overlay(self.saved_zone() if on else None)

    def bz_recorded(self, state, settings=None):
        """The Brillouin-zone dialog drew ``state`` (None: cleared): keep it
        with the dataset -- here, and on its row in the launcher's list, so
        it outlives this window and the dataset being re-read -- and offer
        it in the tick box."""
        import json
        text = json.dumps(state, separators=(",", ":")) if state else None
        info = self.data.scan.info
        if text:
            info[self.BZ_KEY] = text
        else:
            info.pop(self.BZ_KEY, None)
        properties = dict(settings or {})
        properties[self.BZ_KEY] = text
        keep = getattr(self, "_set_row_properties", None)
        if callable(keep):
            keep(properties)
        self.bz_check.blockSignals(True)
        self.bz_check.setChecked(bool(text))
        self.bz_check.blockSignals(False)
        self.bz_check.setVisible(bool(text) and not getattr(self, "_picture_only", False))

    def open_brillouin_zone(self, bound: bool = False):
        """Open the Brillouin-zone dialog, or raise it if already open.

        Modeless and left running, like ``open_arbitrary_cut``'s dialog:
        there is no result to collect on close, since every change already
        redraws the contour directly.
        """
        existing = getattr(self, "_bz_dialog", None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            return existing

        dialog = BrillouinZoneDialog(self)
        self._bz_dialog = dialog
        dialog.finished.connect(lambda *_: setattr(self, "_bz_dialog", None))
        if bound:
            # Opened for the zone alone (the tool panel): the two close
            # together. The zone stays with the dataset.
            dialog.finished.connect(lambda *_: self.close())
            self.closed.connect(lambda *_: dialog.isVisible() and dialog.close())
            saved = self.saved_zone()
            if saved:
                self.view.show_bz_overlay(saved)
        dialog.show()
        dialog.raise_()
        return dialog


class MapCutWindow(ViewerWindow):
    """One orthogonal cut through a deflector map, opened from the contour
    window's buttons. ``which`` is "deflector" (angle-deflector vs E,
    integrated over slit angle) or "slit" (angle-slit vs E, integrated over
    deflector angle)."""

    def __init__(self, contour: ContourWindow, which: str):
        # Take a reference of its own: the cut window and the contour share
        # one dataset and either may be closed first. Only file-backed data
        # is reference counted -- a converted k-map holds no file, so there
        # is nothing to keep alive.
        if hasattr(contour.data, "_refs"):
            contour.data._refs += 1
        super().__init__(contour.data, contour.filename, contour.colormap, contour.flip)
        self.contour = contour
        self.which = which

        if which == "deflector":
            self.x_axis, self.x_label = contour.angle_defl, contour.defl_label
            self.sum_axis, sum_label = contour.angle_slit, contour.slit_label
            title = f"{contour.defl_label} vs {contour.energy_label}"
        else:
            self.x_axis, self.x_label = contour.angle_slit, contour.slit_label
            self.sum_axis, sum_label = contour.angle_defl, contour.defl_label
            title = f"{contour.slit_label} vs {contour.energy_label}"
        self.setWindowTitle(f"{contour.filename}  [{title}]")
        self.resize(900, 760)

        # The Fermi-surface correction is the tool panel's (Basic); it is
        # fitted on the slit cut, the direction the analyser's curvature
        # lives in, and the same shift is applied to the whole cube.
        # A cut can be opened straight from the main list, with its contour
        # kept off screen; this brings the contour up.
        self.show_map_action = self.add_function(
            "Show the map (constant-E contour)", lambda: self.contour.show_map(),
            "Bring up the constant-energy contour this cut is taken from; "
            "its cursor and this cut's are one.", section="Visualization")
        self.build_toolbar()
        self.control = _SliceControl(f"Integrate over {sum_label}",
                                     _unit_of(sum_label) or "deg", 0.1, self)
        self.root.addWidget(self.control)

        self.view = FrameImageView()
        # No 1:1 default, even for a cut of a converted k-map: this panel is
        # momentum against *energy*, and an equal scale between A^-1 and eV
        # is not a shape, it is a coincidence of the numbers. (The contour
        # it was cut from is kx against ky and does open at 1:1, which is
        # where that default belongs.)
        self.panel = ImagePanel(title, self.view, curves=True, parent=self)
        self.root.addWidget(self.panel, stretch=1)

        self.view.set_axis_labels(self.x_label, contour.energy_label)
        self.panel.set_axis_colors(AXIS_COLORS["slit" if which == "slit" else "defl"],
                                   AXIS_COLORS["energy"])
        self.control.configure(len(self.sum_axis), self.sum_axis)
        self.control.changed.connect(self.refresh_cut)
        self.refresh_cut()
        self.apply_display_options()

    def image_panels(self):
        return (self.panel,)

    def refresh_cut(self):
        idx = self.control.index
        idxs = ContourWindow.index_window(self.sum_axis, idx, self.control.half_width)
        self.control.show_value(self.sum_axis[idx], idxs, self.sum_axis)
        slab = self.contour.slab
        # cube is (deflector, slit, E): collapse whichever angle axis this
        # cut integrates over.
        frame = (self.control.combine(slab((slice(None), idxs, slice(None))), 1)
                 if self.which == "deflector"
                 else self.control.combine(slab((idxs, slice(None), slice(None))), 0))
        self.view.set_frame(frame, self.x_axis, self.contour.E)
        self.panel.sync_curve_source()
        self.panel.sync_level_range()
        self.set_colormap(self.colormap, self.flip)

    def slice_label(self) -> str:
        idx = self.control.index
        return f"{self.sum_axis[idx]:.4g} (ind {idx + 1})"

    # -- Fermi-edge fitting ----------------------------------------------------
    def show_picture_only(self):
        """Keep only the picture and how it is displayed: no Functions menu,
        no plot tools, no cut buttons. For a window opened to serve one tool
        (a k conversion picks Γ on it), where anything else on offer would
        be a way to wander off from the job."""
        self._picture_only = True
        for widget in getattr(self, "_toolbar_tools", ()):
            widget.setVisible(False)
        return self

    def fermi_frame(self):
        """The cut on screen, at the slider's position and width."""
        frame = self.view.last_frame
        if frame is None:
            self.refresh_cut()
            frame = self.view.last_frame
        return (np.asarray(self.x_axis, dtype=float),
                np.asarray(self.contour.E, dtype=float),
                np.asarray(frame, dtype=float), self.x_label,
                self.contour.energy_label)

    def cut_position(self):
        """``(position, indices)``: where along the map's first axis the cut
        on screen is, and the slices it sums."""
        idx = self.control.index
        idxs = ContourWindow.index_window(self.sum_axis, idx, self.control.half_width)
        return float(self.sum_axis[idx]), idxs

    # -- Fermi-surface correction -----------------------------------------
    def fs_angle_axis(self):
        return self.x_axis

    def fs_angle_label(self) -> str:
        return self.x_label

    def fs_correction_target(self):
        """The whole cube, corrected along the slit axis.

        The fit is made on this window's slit-vs-E image (integrated over the
        deflector), and the resulting shift is applied to every deflector
        position -- which is the point: one fit straightens the entire map.
        """
        if self.which != "slit":
            return None
        contour = self.contour
        scan = contour.data.scan
        return (np.asarray(contour.full_cube(), dtype=float), contour.angle_slit, contour.E,
                1, 2, contour.data.kind,
                lambda new_energy: (np.asarray(contour.angle_defl, dtype=float),
                                    np.asarray(contour.angle_slit, dtype=float),
                                    new_energy))

    def exportable_panels(self):
        if self.view.last_frame is None:
            return []
        suffix = "Deflector_vs_E" if self.which == "deflector" else "Slit_vs_E"
        return [(suffix, self.view.last_frame, self.x_axis, self.contour.E,
                 self.x_label, self.contour.energy_label)]


class ArbitraryCutDialog(_PickerDialog):
    """Up to six points defining a path across the constant-energy contour;
    the cut follows that path, segment by segment.

    Six numbered point rows, each with its own enable box, a "plot" that
    joins the segments end to end, and the choice of keeping the result as
    one dataset or one per segment. The contour stays live: click it to fill the next free row, then drag the numbers if the
    click was off.
    """

    MAX_POINTS = 6

    def __init__(self, contour):
        super().__init__(contour, contour.view, "Arbitrary cut")
        self.contour = contour

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Click the contour to place up to six points; the cut runs "
            "through them in order. Values can be typed or corrected here.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        unit = _unit_of(contour.defl_label) or "axis units"
        grid = QFormLayout()
        self.rows = []
        for i in range(self.MAX_POINTS):
            row = QWidget()
            box = QHBoxLayout(row)
            box.setContentsMargins(0, 0, 0, 0)
            enable = QCheckBox()
            enable.setToolTip("Include this point in the path.")
            x_box, y_box = QDoubleSpinBox(), QDoubleSpinBox()
            for spin, axis in ((x_box, contour.angle_defl), (y_box, contour.angle_slit)):
                spin.setDecimals(4)
                spin.setRange(float(np.min(axis)), float(np.max(axis)))
                spin.setKeyboardTracking(False)
                spin.setButtonSymbols(QDoubleSpinBox.NoButtons)
                spin.setMaximumWidth(92)
                spin.valueChanged.connect(self._refresh_overlay)
            enable.toggled.connect(self._refresh_overlay)
            box.addWidget(enable)
            box.addWidget(QLabel("x"))
            box.addWidget(x_box)
            box.addWidget(QLabel("y"))
            box.addWidget(y_box)
            box.addStretch(1)
            grid.addRow(f"P{i + 1}", row)
            self.rows.append((enable, x_box, y_box))
        layout.addLayout(grid)
        layout.addWidget(QLabel(f"Coordinates are in {unit}."))

        buttons_row = QHBoxLayout()
        self.clear_button = QPushButton("Clear points")
        self.clear_button.clicked.connect(self.clear_points)
        buttons_row.addWidget(self.clear_button)
        buttons_row.addStretch(1)
        layout.addLayout(buttons_row)

        form = QFormLayout()
        self.name_box = QLineEdit(self._default_name())
        form.addRow("Name", self.name_box)
        layout.addLayout(form)

        self.separate_cb = QCheckBox("One dataset per segment")
        self.separate_cb.setToolTip(
            "Off: the segments are laid end to end as a single cut, with the "
            "corners recorded so the viewer can mark them. On: each segment "
            "is listed on its own, starting from distance 0.")
        layout.addWidget(self.separate_cb)

        self.note = QLabel("")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Plot cut")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._begin_picking()
        self._refresh_overlay()

    # -- points ----------------------------------------------------------
    def _default_name(self) -> str:
        base = f"{self.contour.filename} [arb cut]"
        taken = set(self.contour.existing_names())
        if base not in taken:
            return base
        n = 2
        while f"{base} {n}" in taken:
            n += 1
        return f"{base} {n}"

    def add_point(self, x: float, y: float):
        """A click on the contour fills the first row that is still free; a
        seventh click is ignored rather than silently overwriting one."""
        for enable, x_box, y_box in self.rows:
            if not enable.isChecked():
                for box, value in ((x_box, x), (y_box, y)):
                    box.blockSignals(True)
                    box.setValue(value)
                    box.blockSignals(False)
                enable.setChecked(True)      # triggers the overlay refresh
                return
        self.note.setText("All six points are in use -- clear one to add another.")

    def points(self):
        return [(x_box.value(), y_box.value())
                for enable, x_box, y_box in self.rows if enable.isChecked()]

    def clear_points(self):
        for enable, _, _ in self.rows:
            enable.blockSignals(True)
            enable.setChecked(False)
            enable.blockSignals(False)
        self.note.setText("")
        self._refresh_overlay()

    def _refresh_overlay(self, *_):
        pts = self.points()
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        self.view.show_picked_points(xs, ys)
        self.view.show_overlay_path(xs if len(pts) > 1 else None,
                                    ys if len(pts) > 1 else None)
        if len(pts) < 2:
            self.note.setText("At least two points are needed.")
        else:
            length = float(np.sum(np.hypot(np.diff(xs), np.diff(ys))))
            self.note.setText(f"{len(pts)} points, {len(pts) - 1} segment(s), "
                              f"{length:.4g} {_unit_of(self.contour.defl_label)} long.")

    def _on_accept(self):
        if len(self.points()) < 2:
            QMessageBox.warning(self, "Arbitrary cut",
                                "Place at least two points on the contour first.")
            return
        self.accept()


#: The ``scan.info`` key (and row property) a dataset's Fermi edge fits are
#: kept under, as JSON: ``{"edge": {"ef", "ef_err", "resolution",
#: "temperature", "window"}, "channels": {"angle": [...], "ef": [...]}}``.
#: Written by the Fermi edge fit; read by the Fermi-surface correction,
#: whose references are the rows that carry it.
FERMI_FIT_KEY = "fermifit.json"


# --------------------------------------------------------------------------
def open_viewer(data, filename: str, colormap: str, flip: bool):
    """Build the right viewer for a loaded file, or return None for kinds
    that have nothing to show."""
    if data.kind in ("spem_4d", "spem_1d"):
        return SpatialScanWindow(data, filename, colormap, flip)
    if data.kind == "cut":
        return CutWindow(data, filename, colormap, flip)
    if data.kind in CUBE_KINDS:
        # A converted k-map is displayed exactly like the map it came from --
        # same contour, same two cuts -- with the axes labelled in A^-1.
        return ContourWindow(data, filename, colormap, flip)
    if data.kind in CURVE_KINDS:
        from arpes_viewer.ui.viewers.curves import CurveWindow
        return CurveWindow(data, filename, colormap, flip)
    return None
