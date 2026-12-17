"""BrillouinZoneDialog and CutPlanePreviewDialog extracted from ui.viewers.windows."""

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





class _OrbitViewBox(pg.ViewBox):
    """A ViewBox whose left-drag turns a 3-D scene around instead of panning
    the 2-D picture it is really showing.

    The Brillouin-zone preview is a hand-projected wireframe rather than a
    real 3-D scene graph (see :class:`CutPlanePreviewDialog` for why), so
    "rotate the view" has to mean "change the two angles the projection is
    computed from and redraw" -- this is where the drag gets turned into
    those two numbers. Right-drag is left alone, so the inherited zoom still
    works.
    """

    orbited = pyqtSignal(float, float)      # delta azimuth, delta elevation

    def mouseDragEvent(self, ev, axis=None):
        if ev.button() != Qt.LeftButton:
            super().mouseDragEvent(ev, axis)
            return
        ev.accept()
        delta = ev.screenPos() - ev.lastScreenPos()
        self.orbited.emit(-0.4 * delta.x(), 0.4 * delta.y())


class CutPlanePreviewDialog(QDialog):
    """A turnable 3-D view of the Brillouin zone with the cutting plane in
    it, so that "(h k l) = (1 0 1), offset 0.2" can be *seen* rather than
    imagined.

    Drawn by projecting the zone's own face loops onto the screen by hand --
    an orthographic camera in a dozen lines -- rather than through
    ``pyqtgraph.opengl``, which would add PyOpenGL to a program that
    currently installs with pip and no compiler, for one preview window. The
    faces pointing away from the camera are drawn faint and dashed and those
    facing it solid, which gives the shape enough depth to read without any
    hidden-surface machinery.

    What is drawn: the zone (or the irreducible wedge, whichever the dialog
    is set to), the plane as a dashed square, the polygon where the plane
    actually cuts the zone -- filled, and it is this polygon that becomes
    the overlay on the contour -- the plane's normal as an arrow from Gamma,
    and the three reciprocal-lattice vectors for orientation. And the
    named high-symmetry points (:mod:`tools.crystal.highsym`): every copy in the
    zone as a faint dot, one of each labelled, and those the plane passes
    through ringed in the plane's colour, so it can be seen which offset
    puts the cut through Z, L, M ...
    """

    def __init__(self, parent: "BrillouinZoneDialog"):
        super().__init__(parent)
        self.bz_dialog = parent
        self.setModal(False)
        self.setWindowTitle("Cut plane in 3D")
        self.resize(560, 620)
        self._azimuth, self._elevation = 35.0, 22.0

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Drag to turn the zone; right-drag to zoom. The filled polygon is "
            "the cut that goes onto the contour. Yellow: high-symmetry points "
            "(one of each named); ringed in pink: the ones this plane holds.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.view_box = _OrbitViewBox(lockAspect=True, enableMenu=False)
        self.view_box.orbited.connect(self._orbit)
        self.plot = pg.PlotWidget(viewBox=self.view_box)
        self.plot.hideAxis("left")
        self.plot.hideAxis("bottom")
        layout.addWidget(self.plot, stretch=1)

        controls = QHBoxLayout()
        self.azimuth_box = self._angle_box(self._azimuth, -360.0, 360.0)
        self.elevation_box = self._angle_box(self._elevation, -89.0, 89.0)
        for label, box in (("Azimuth", self.azimuth_box),
                           ("Elevation", self.elevation_box)):
            controls.addWidget(QLabel(label))
            controls.addWidget(box)
            box.valueChanged.connect(self._angles_typed)
        reset = QPushButton("Reset view")
        reset.clicked.connect(self._reset_view)
        controls.addWidget(reset)
        controls.addStretch(1)
        layout.addLayout(controls)

        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(34)
        layout.addWidget(self.note)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)

        self._frame_the_cut()
        for box, value in ((self.azimuth_box, self._azimuth),
                           (self.elevation_box, self._elevation)):
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        self.refresh()

    @staticmethod
    def _angle_box(value, low, high):
        box = QDoubleSpinBox()
        box.setDecimals(1)
        box.setRange(low, high)
        box.setSingleStep(5.0)
        box.setValue(value)
        box.setKeyboardTracking(False)
        return box

    def _orbit(self, d_azimuth: float, d_elevation: float):
        self._azimuth = (self._azimuth + d_azimuth) % 360.0
        self._elevation = float(np.clip(self._elevation + d_elevation, -89.0, 89.0))
        for box, value in ((self.azimuth_box, self._azimuth),
                           (self.elevation_box, self._elevation)):
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        self.refresh()

    def _angles_typed(self, *_):
        self._azimuth = self.azimuth_box.value()
        self._elevation = self.elevation_box.value()
        self.refresh()

    def _reset_view(self):
        self._frame_the_cut()
        for box, value in ((self.azimuth_box, self._azimuth),
                           (self.elevation_box, self._elevation)):
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        self.plot.enableAutoRange()
        self.refresh()

    def _frame_the_cut(self):
        """Point the camera about 55 degrees away from the cut plane's own
        normal.

        A fixed starting view is fine until the plane's normal happens to
        point at the camera -- a (1 1 1) cut of a cubic crystal very nearly
        does -- and then the cut is seen face-on or edge-on, which is the
        one thing this window exists to avoid. Tilting off the normal by a
        fixed angle keeps every orientation legible without the user having
        to drag the view around first.
        """
        try:
            *_, normal, _point, _u, _v = self.bz_dialog.cut_geometry()
        except Exception:
            self._azimuth, self._elevation = 35.0, 22.0
            return
        normal_azimuth = float(np.degrees(np.arctan2(normal[1], normal[0])))
        normal_elevation = float(np.degrees(np.arcsin(np.clip(normal[2], -1.0, 1.0))))
        tilt = -55.0 if normal_elevation >= 0.0 else 55.0
        self._azimuth = (normal_azimuth + 25.0) % 360.0
        self._elevation = float(np.clip(normal_elevation + tilt, -89.0, 89.0))

    # -- projection --------------------------------------------------------
    def _camera(self):
        azimuth = np.radians(self._azimuth)
        elevation = np.radians(self._elevation)
        eye = np.array([np.cos(elevation) * np.cos(azimuth),
                        np.cos(elevation) * np.sin(azimuth),
                        np.sin(elevation)])
        up_reference = np.array([0.0, 0.0, 1.0])
        right = np.cross(up_reference, eye)
        if np.linalg.norm(right) < 1e-9:       # looking straight down z
            right = np.array([1.0, 0.0, 0.0])
        right = right / np.linalg.norm(right)
        return eye, right, np.cross(eye, right)

    def _project(self, points, camera=None):
        eye, right, up = camera or self._camera()
        points = np.atleast_2d(np.asarray(points, dtype=float))
        return points @ right, points @ up

    # -- drawing -----------------------------------------------------------
    def refresh(self):
        """Rebuild the picture from the dialog's current settings."""
        self.plot.clear()
        try:
            scene = self.bz_dialog.cut_geometry()
        except Exception as exc:
            self.note.setText(f"Nothing to show: {exc}")
            return

        zone, _b, b_conventional, normal, point, u, v = scene

        # A viewpoint chosen for one cut plane is not necessarily a useful
        # one for the next: swinging the normal round to (1 1 1) can leave
        # the old camera staring straight down it, which shows nothing. So
        # the view re-frames itself when the *normal* changes, and otherwise
        # leaves alone whatever the user has dragged it to.
        previous = getattr(self, "_framed_normal", None)
        if previous is None or not np.allclose(previous, normal, atol=1e-9):
            self._framed_normal = np.array(normal, dtype=float)
            self._frame_the_cut()
            for box, value in ((self.azimuth_box, self._azimuth),
                               (self.elevation_box, self._elevation)):
                box.blockSignals(True)
                box.setValue(value)
                box.blockSignals(False)
            self.plot.enableAutoRange()

        camera = self._camera()
        extent = float(np.max(np.linalg.norm(zone.vertices, axis=1))) or 1.0

        # the zone itself, front faces solid and back faces faint
        eye = camera[0]
        for loop in zone.faces:
            centre = loop[:-1].mean(axis=0)
            facing = float(np.dot(centre, eye)) >= 0.0
            xs, ys = self._project(loop, camera)
            pen = pg.mkPen("#7fd4ff" if facing else "#2f5a70",
                           width=1.6 if facing else 1.0,
                           style=Qt.SolidLine if facing else Qt.DashLine)
            self.plot.addItem(pg.PlotDataItem(xs, ys, pen=pen))

        # the plane, as a dashed square a little larger than the zone
        from arpes_viewer.tools.crystal.bz3d import plane_basis, cut_points_3d
        u_axis, v_axis = plane_basis(normal)
        half = 1.05 * extent
        corners = np.array([point + su * half * u_axis + sv * half * v_axis
                            for su, sv in ((1, 1), (-1, 1), (-1, -1), (1, -1), (1, 1))])
        xs, ys = self._project(corners, camera)
        self.plot.addItem(pg.PlotDataItem(
            xs, ys, pen=pg.mkPen("#ff3ce0", width=1.0, style=Qt.DashLine)))

        # where it actually cuts, filled: this polygon is the overlay
        if u is not None:
            cut = cut_points_3d(u, v, normal, point)
            xs, ys = self._project(cut, camera)
            path = QPainterPath()
            path.moveTo(float(xs[0]), float(ys[0]))
            for x, y in zip(xs[1:], ys[1:]):
                path.lineTo(float(x), float(y))
            path.closeSubpath()
            patch = QGraphicsPathItem(path)
            patch.setBrush(pg.mkBrush(255, 60, 224, 70))
            patch.setPen(pg.mkPen("#ff3ce0", width=2.0))
            self.plot.addItem(patch)

        # the normal from Gamma to the plane, and the reciprocal axes
        tip = point + normal * 0.55 * extent
        xs, ys = self._project(np.array([np.zeros(3), point, tip]), camera)
        self.plot.addItem(pg.PlotDataItem(
            xs, ys, pen=pg.mkPen("#ffd166", width=2.0)))
        self.plot.addItem(pg.PlotDataItem(
            [xs[-1]], [ys[-1]], symbol="o", symbolSize=7,
            symbolBrush="#ffd166", pen=None))
        # the *conventional* reciprocal axes, because those are the ones the
        # (h k l) boxes are read against (see BrillouinZoneDialog._zone_3d)
        for vector, name, colour in zip(b_conventional, ("a*", "b*", "c*"),
                                        ("#ff6b6b", "#7bd88f", "#8fa2ff")):
            scaled = vector / np.linalg.norm(vector) * 0.5 * extent
            xs, ys = self._project(np.array([np.zeros(3), scaled]), camera)
            self.plot.addItem(pg.PlotDataItem(xs, ys, pen=pg.mkPen(colour, width=1.4)))
            label = pg.TextItem(name, color=colour, anchor=(0.5, 0.5))
            label.setPos(float(xs[-1]), float(ys[-1]))
            self.plot.addItem(label)
        gamma = pg.TextItem("Γ", color="#dddddd", anchor=(1.2, 1.2))
        gamma.setPos(*[float(c[0]) for c in self._project(np.zeros(3), camera)])
        self.plot.addItem(gamma)

        in_plane = self._draw_high_symmetry(camera)

        text = self.bz_dialog.cut_description()
        if in_plane:
            text += f"\nIn this plane: {', '.join(in_plane)}."
        self.note.setText(text)

    def _draw_high_symmetry(self, camera):
        """The named points: every copy in the zone as a small dot, one of
        each labelled, and the ones the plane passes through ringed and
        labelled in the plane's colour -- which is what tells you the offset
        has landed where you meant. Returns the names in the plane."""
        try:
            representatives, copies = self.bz_dialog.high_symmetry()
            on_plane = self.bz_dialog.points_in_plane()
        except Exception:                                  # noqa: BLE001
            return []
        if copies:
            xs, ys = self._project(np.array([p.k for p in copies]), camera)
            self.plot.addItem(pg.ScatterPlotItem(
                xs, ys, size=4, pen=None, brush=pg.mkBrush(255, 209, 102, 110)))
        shown = set()
        for point in representatives:
            if point.label == "Γ":
                continue
            x, y = (float(c[0]) for c in self._project(point.k, camera))
            self.plot.addItem(pg.ScatterPlotItem(
                [x], [y], size=7, pen=pg.mkPen("#111111"),
                brush=pg.mkBrush("#ffd166")))
            label = pg.TextItem(point.label, color="#ffd166", anchor=(-0.2, 1.0))
            label.setPos(x, y)
            self.plot.addItem(label)
            shown.add(tuple(np.round(point.k, 6)))
        names = []
        if on_plane:
            xs, ys = self._project(np.array([k for _label, k in on_plane]), camera)
            self.plot.addItem(pg.ScatterPlotItem(
                xs, ys, size=11, pen=pg.mkPen("#ff3ce0", width=2.0),
                brush=pg.mkBrush(0, 0, 0, 0)))
            for (label, k), x, y in zip(on_plane, xs, ys):
                if label not in names:
                    names.append(label)
                if tuple(np.round(k, 6)) in shown or label == "Γ":
                    continue
                item = pg.TextItem(label, color="#ff8cf0", anchor=(-0.2, 0.0))
                item.setPos(float(x), float(y))
                self.plot.addItem(item)
        return names

    def closeEvent(self, event):
        self.bz_dialog.preview_closed()
        super().closeEvent(event)


@fits_screen
class BrillouinZoneDialog(QDialog):
    """Overlay a Brillouin zone -- one crystal, or two twisted/mismatched
    layers' moire zone -- on a k-space constant-energy contour.

    Modeless, like the other contour tools that read points off the picture
    (:class:`KConversionDialog`, :class:`ArbitraryCutDialog`): the "Pick
    direction from contour..." button needs the contour to stay live behind
    it. Nothing is drawn until **Plot** is pressed, though: the settings
    here describe a crystal, and a half-typed lattice constant is not one,
    so redrawing on every keystroke would spend its time showing zones
    nobody asked for. What does update as you type is the reference text --
    which Bravais lattice the space group implies, how far along its normal
    the cut plane has been slid -- and the 3-D preview window, if it is
    open, since looking at the cut is the whole reason it exists.

    The drawn zone is deliberately left in place when this dialog is closed
    (see :meth:`_InteractiveImageBase.set_bz_layer`); "Clear overlay" is the
    explicit way to take it off again.

    Only ever opened on a k-space map (the tool panel's button takes only
    k-maps and converted kz maps): a Brillouin zone is a statement about
    the crystal's momentum-space periodicity, so it only means something
    once the contour's axes are actually momenta. Each Plot keeps the zone
    with the dataset (:meth:`ContourWindow.bz_recorded`).

    On a converted photon-energy scan (``kz_map_k``) the contour is the
    plane holding the surface normal and the slit, ``(k_z, k_par)``, so
    there the (h k l) is the *surface normal* and a k_par direction is asked
    for too; the zone is cut by that plane (:func:`tools.crystal.bz3d.kz_zone_cuts`)
    for any surface, not only (001) -- see :meth:`_adapt_to_kz_map`.

    Two modes and two kinds of zone
    -------------------------------
    **3D crystal** starts from the space-group number, and the space group
    then decides which of the six cell parameters are the user's to choose:
    a cubic group offers one length and no angles, a hexagonal group two
    lengths and no angles, P1 all six. The rest are disabled and follow
    along, so a cell that contradicts its own space group cannot be typed in
    the first place (which is a better answer than the warning this used to
    print underneath it). A rhombohedral group is offered in hexagonal axes
    only -- see :func:`tools.crystal.lattice.free_parameters`.

    **2D layer** is three numbers for a surface lattice with no third axis,
    and is also where the moire mode lives: a moire pattern is two stacked
    *layers*, so asking for it from a 3-D crystal would mean guessing which
    2-D sublattice the chosen cut plane exposes, which is a different (and
    unrequested) calculation.

    Either mode draws the **conventional** zone -- the first Brillouin zone,
    i.e. the Wigner-Seitz cell of the reciprocal lattice -- or the
    **irreducible** one, the wedge of it that the crystal's own symmetry
    repeats into the whole zone (:func:`tools.crystal.bz3d.irreducible_wedge`,
    :func:`tools.crystal.bz2d.irreducible_cell_2d`). In 3-D the symmetry comes from
    the space group's point group plus inversion (the Laue class, since time
    reversal gives ``E(k) = E(-k)`` even in a non-centrosymmetric crystal);
    in 2-D there is no space group to ask, so the plane lattice's own
    holohedry is used and the dialog says so, because a layer whose basis is
    less symmetric than its lattice has a larger wedge than the one drawn.

    Only the first zone is ever drawn, repeated by translation across the
    field of view if asked -- never a second- or higher-order zone.
    """

    #: Where the last settings used anywhere are kept, so the dialog opened
    #: on the next dataset -- or after a restart -- starts from the crystal
    #: of the last one: an experiment is usually one crystal, and typing its
    #: space group and cell again for every map is the chore this saves.
    #: A dataset's own saved ``bz.*`` settings still win over it. Beside
    #: the program's config.json; ``ARPES_VIEWER_CONFIG_DIR`` moves it
    #: (the tests point it at a temporary folder).
    LAST_USED_NAME = "brillouin_zone.json"

    @classmethod
    def last_used_path(cls) -> str:
        folder = os.environ.get("ARPES_VIEWER_CONFIG_DIR") or os.path.join(
            os.path.expanduser("~"), ".arpes_viewer")
        return os.path.join(folder, cls.LAST_USED_NAME)

    #: Settings that belong to one dataset rather than to the crystal, and
    #: so are not carried over: the offset follows the photon energy (k_z)
    #: of the map it was set on.
    _NOT_CARRIED = ("offset",)

    #: flat "bz.<key>" keys in scan.info, matching the app's own
    #: "kconv.*"/"arbcut.*" convention -- save_dataset only ever writes
    #: scalars (see loader.native.save_dataset), so settings are flattened
    #: rather than kept as one nested dict.
    _PREFIX = "bz."
    #: The settings that choose the plane rather than the crystal: kept by
    #: Plot only, never by closing the dialog.
    _PLANE_KEYS = ("h", "k", "l", "kpar_h", "kpar_k", "kpar_l", "offset",
                   "azimuth_deg")

    def __init__(self, contour: "ContourWindow"):
        super().__init__(contour)
        self.contour = contour
        self.setModal(False)
        self.setWindowTitle("Brillouin zone")
        # A converted photon-energy scan: its contour is (k_z, k_par), a
        # plane holding the surface normal, not one perpendicular to it.
        self._kz_map = getattr(contour.data, "kind", None) == "kz_map_k"
        self._direction_points = []
        self._zone_cache = None
        self._preview = None

        layout = QVBoxLayout(self)

        # -- mode ---------------------------------------------------------
        mode_row = QWidget()
        mode_box = QHBoxLayout(mode_row)
        mode_box.setContentsMargins(0, 0, 0, 0)
        self.mode_3d = QRadioButton("3D crystal (space group)")
        self.mode_2d = QRadioButton("2D layer (surface lattice)")
        self.mode_3d.setChecked(True)
        mode_box.addWidget(self.mode_3d)
        mode_box.addWidget(self.mode_2d)
        mode_box.addStretch(1)
        layout.addWidget(mode_row)

        # -- 3D crystal: the space group first, then what it leaves free ---
        self.group_3d = QGroupBox("Crystal")
        form3d = QFormLayout(self.group_3d)
        self.spacegroup_box = QSpinBox()
        self.spacegroup_box.setRange(1, 230)
        self.spacegroup_box.setValue(1)
        self.spacegroup_box.setKeyboardTracking(False)
        self.spacegroup_box.setToolTip(
            "International Tables (1-230) space-group number. Choose this "
            "first: it fixes which cell parameters below are yours to set.")
        form3d.addRow("Space group no.", self.spacegroup_box)
        self.spacegroup_label = QLabel("")
        self.spacegroup_label.setWordWrap(True)
        # Three lines: name and Bravais lattice, point group, constraints. A
        # wrapped label in a form layout is not given the height it wraps to,
        # so with room for two the constraints line was cut in half.
        self.spacegroup_label.setMinimumHeight(
            3 * self.spacegroup_label.fontMetrics().lineSpacing() + 6)
        form3d.addRow("", self.spacegroup_label)

        self.a_box = self._length_box(3.0)
        self.b_box = self._length_box(3.0)
        self.c_box = self._length_box(3.0)
        self.alpha_box = self._angle_box_180(90.0)
        self.beta_box = self._angle_box_180(90.0)
        self.gamma_box = self._angle_box_180(90.0)
        for text, box in (("a (Å)", self.a_box), ("b (Å)", self.b_box),
                          ("c (Å)", self.c_box),
                          ("alpha (deg)", self.alpha_box),
                          ("beta (deg)", self.beta_box),
                          ("gamma (deg)", self.gamma_box)):
            box.setToolTip("Greyed out means the space group fixes this one.")
            form3d.addRow(text, box)
        layout.addWidget(self.group_3d)

        # -- 3D crystal: the cut plane -------------------------------------
        self.group_cut = QGroupBox("Cut plane")
        form_cut = QFormLayout(self.group_cut)
        normal_row = QWidget()
        normal_box = QHBoxLayout(normal_row)
        normal_box.setContentsMargins(0, 0, 0, 0)
        self.h_box = self._miller_box(0)
        self.k_box = self._miller_box(0)
        self.l_box = self._miller_box(1)
        for text, box in (("h", self.h_box), ("k", self.k_box), ("l", self.l_box)):
            normal_box.addWidget(QLabel(text))
            normal_box.addWidget(box)
        normal_box.addStretch(1)
        normal_row.setToolTip(
            "The plane's normal as Miller indices, read against the "
            "conventional reciprocal axes: h*a* + k*b* + l*c* (for a "
            "rhombohedral group, the hexagonal axes' a*, b*, c*). (0, 0, 1) "
            "is the usual surface-normal cut.")
        form_cut.addRow("Normal (hkl)", normal_row)
        self._normal_row = normal_row

        # Only for a k_z map: which way the slit ran in the surface.
        kpar_row = QWidget()
        kpar_box = QHBoxLayout(kpar_row)
        kpar_box.setContentsMargins(0, 0, 0, 0)
        self.kpar_h_box = self._miller_box(0)
        self.kpar_k_box = self._miller_box(0)
        self.kpar_l_box = self._miller_box(0)
        for text, box in (("h", self.kpar_h_box), ("k", self.kpar_k_box),
                          ("l", self.kpar_l_box)):
            kpar_box.addWidget(QLabel(text))
            kpar_box.addWidget(box)
        kpar_box.addStretch(1)
        kpar_row.setToolTip(
            "The reciprocal-lattice direction the analyser slit ran along; "
            "only its part perpendicular to the surface normal is used. "
            "(0 0 0) picks the first of a*, b*, c* not along the normal.")
        form_cut.addRow("k_par along (hkl)", kpar_row)
        self._kpar_row = kpar_row

        self.offset_box = QDoubleSpinBox()
        self.offset_box.setDecimals(4)
        self.offset_box.setRange(-20.0, 20.0)
        self.offset_box.setSingleStep(0.01)
        self.offset_box.setKeyboardTracking(False)
        self.offset_box.setToolTip(
            "How far to slide the plane along its own normal, from Gamma. "
            "0 cuts through Gamma. This is a geometric offset in A^-1: "
            "turning a photon energy into a kz that belongs here needs an "
            "inner potential, which is the separate kz feature's job.")
        form_cut.addRow("Offset along normal (Å⁻¹)", self.offset_box)
        self._form_cut = form_cut
        #: The offset a preset below put in the box, unrounded. The box
        #: shows four decimals, and a plane rounded a hair past the face it
        #: was meant to lie in (the top of the zone, at Z) misses the zone.
        self._exact_offset = None
        self.offset_points_combo = QComboBox()
        self.offset_points_combo.setToolTip(
            "Offsets along this normal at which the plane passes through a "
            "high-symmetry point of the first zone. Choosing one sets the "
            "offset above; the points the plane then holds are marked in the "
            "3-D view and labelled on the contour.")
        self.offset_points_combo.activated.connect(self._offset_point_chosen)
        form_cut.addRow("Through point", self.offset_points_combo)
        self._offset_presets_key = None
        self.offset_label = QLabel("")
        self.offset_label.setWordWrap(True)
        self.offset_label.setMinimumHeight(34)
        form_cut.addRow("", self.offset_label)

        self.preview_button = QPushButton("Show cut plane in 3D...")
        self.preview_button.setToolTip(
            "Open a turnable 3-D view of the zone with this plane in it.")
        self.preview_button.clicked.connect(self.open_preview)
        form_cut.addRow("", self.preview_button)
        layout.addWidget(self.group_cut)

        # -- 2D layer -------------------------------------------------------
        self.group_2d = QGroupBox("Layer lattice")
        form2d = QFormLayout(self.group_2d)
        self.a2_box = self._length_box(3.0)
        self.b2_box = self._length_box(3.0)
        self.gamma2_box = self._angle_box_180(120.0)
        form2d.addRow("a (Å)", self.a2_box)
        form2d.addRow("b (Å)", self.b2_box)
        form2d.addRow("gamma (deg)", self.gamma2_box)
        layout.addWidget(self.group_2d)

        # -- which zone ------------------------------------------------------
        zone_group = QGroupBox("Zone")
        zone_form = QFormLayout(zone_group)
        zone_row = QWidget()
        zone_box = QHBoxLayout(zone_row)
        zone_box.setContentsMargins(0, 0, 0, 0)
        self.zone_conventional = QRadioButton("Conventional")
        self.zone_irreducible = QRadioButton("Irreducible")
        self.zone_conventional.setChecked(True)
        self.zone_conventional.setToolTip(
            "The first Brillouin zone: the Wigner-Seitz cell of the "
            "reciprocal lattice.")
        self.zone_irreducible.setToolTip(
            "The wedge of the zone that the crystal's symmetry repeats into "
            "the whole of it.")
        zone_box.addWidget(self.zone_conventional)
        zone_box.addWidget(self.zone_irreducible)
        zone_box.addStretch(1)
        zone_form.addRow("", zone_row)
        self.zone_label = QLabel("")
        self.zone_label.setWordWrap(True)
        self.zone_label.setMinimumHeight(34)
        zone_form.addRow("", self.zone_label)
        layout.addWidget(zone_group)

        # -- orientation ----------------------------------------------------
        orient_group = QGroupBox("Orientation")
        orient_form = QFormLayout(orient_group)
        self.azimuth_box = QDoubleSpinBox()
        self.azimuth_box.setDecimals(3)
        self.azimuth_box.setRange(-360.0, 360.0)
        self.azimuth_box.setSingleStep(1.0)
        self.azimuth_box.setKeyboardTracking(False)
        self.azimuth_box.setToolTip(
            "Rotates the drawn zone (counter-clockwise) about k = (0, 0) to "
            "line it up with the data -- the zone's own axes have no fixed "
            "relation to kx/ky until this is set.")
        orient_form.addRow("Azimuth (deg)", self.azimuth_box)
        self._orient_form = orient_form
        self.direction_button = QPushButton("Pick direction from contour...")
        self.direction_button.setCheckable(True)
        self.direction_button.setToolTip(
            "Click one or two points on the contour along a direction whose "
            "crystallographic azimuth you already know. The angle shown is "
            "only reported, not applied -- set Azimuth above by hand to "
            "whatever value should put that direction there.")
        self.direction_button.toggled.connect(self._toggle_direction_picking)
        orient_form.addRow("", self.direction_button)
        self.direction_note = QLabel("")
        self.direction_note.setWordWrap(True)
        self.direction_note.setMinimumHeight(34)
        orient_form.addRow("", self.direction_note)
        self.tile_cb = QCheckBox("Repeat across the field of view")
        self.tile_cb.setChecked(True)
        self.tile_cb.setToolTip(
            "Draw every copy of the same zone that overlaps the visible k "
            "range, not only the one at the origin -- never a higher-order "
            "zone, only repeats of this one.")
        orient_form.addRow("", self.tile_cb)
        self.labels_cb = QCheckBox("Label high-symmetry points")
        self.labels_cb.setChecked(True)
        self.labels_cb.setToolTip(
            "Write the names of the high-symmetry points the plane holds "
            "(Γ, M, K, Z, ...) on the contour, so the azimuth can be set by "
            "eye. 3-D crystal only.")
        orient_form.addRow("", self.labels_cb)
        layout.addWidget(orient_group)

        # -- moire (2D layers only) -------------------------------------------
        self.moire_cb = QCheckBox("Moire (two twisted/mismatched layers)")
        self.moire_cb.setToolTip(
            "Uses the layer lattice above as the top layer and asks for a "
            "bottom layer below. Layers only: a moire pattern is two stacked "
            "2-D lattices, so this is not offered for a 3-D crystal.")
        layout.addWidget(self.moire_cb)
        self.moire_group = QGroupBox("Second (bottom) layer")
        moire_form = QFormLayout(self.moire_group)
        self.moire_same_cb = QCheckBox("Same lattice, twisted")
        self.moire_same_cb.setChecked(True)
        self.moire_same_cb.setToolTip(
            "On: the bottom layer is the same a/b/gamma as the top, just "
            "rotated by Twist -- the common case (e.g. twisted bilayer "
            "graphene). Off: give the bottom layer its own a/b/gamma below.")
        moire_form.addRow("", self.moire_same_cb)
        self.a2b_box = self._length_box(3.0)
        self.b2b_box = self._length_box(3.0)
        self.gamma2b_box = self._angle_box_180(120.0)
        moire_form.addRow("bottom a (Å)", self.a2b_box)
        moire_form.addRow("bottom b (Å)", self.b2b_box)
        moire_form.addRow("bottom gamma (deg)", self.gamma2b_box)
        self.twist_box = QDoubleSpinBox()
        self.twist_box.setDecimals(3)
        self.twist_box.setRange(-180.0, 180.0)
        self.twist_box.setSingleStep(0.1)
        self.twist_box.setKeyboardTracking(False)
        self.twist_box.setToolTip("Bottom layer's rotation relative to the top.")
        moire_form.addRow("Twist (deg)", self.twist_box)
        self.show_top_cb = QCheckBox("Show top-layer zone")
        self.show_top_cb.setChecked(True)
        self.show_bottom_cb = QCheckBox("Show bottom-layer zone")
        self.show_bottom_cb.setChecked(True)
        self.show_moire_cb = QCheckBox("Show moire zone")
        self.show_moire_cb.setChecked(True)
        for box in (self.show_top_cb, self.show_bottom_cb, self.show_moire_cb):
            moire_form.addRow("", box)
        layout.addWidget(self.moire_group)

        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(34)
        layout.addWidget(self.note)

        buttons_row = QHBoxLayout()
        self.plot_button = QPushButton("Plot")
        self.plot_button.setDefault(True)
        self.plot_button.setToolTip(
            "Work out the zone from these settings and draw it on the "
            "contour. Nothing is drawn until this is pressed.")
        self.plot_button.clicked.connect(self.plot)
        # Enter in any of its fields redraws -- never anything else
        self.enter_redraws = self.plot
        self.clear_button = QPushButton("Clear overlay")
        self.clear_button.setToolTip("Remove the drawn zone(s) from the contour.")
        self.clear_button.clicked.connect(self._clear_overlay)
        buttons_row.addWidget(self.plot_button)
        buttons_row.addWidget(self.clear_button)
        buttons_row.addStretch(1)
        layout.addLayout(buttons_row)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)

        # -- wiring ------------------------------------------------------------
        # Note what is *not* wired here: nothing recomputes the overlay. These
        # only keep the dialog's own reference text (and the 3-D preview, if
        # it is open) honest while the user types.
        self.spacegroup_box.valueChanged.connect(self._space_group_changed)
        self.a_box.valueChanged.connect(self._sync_mirrored_lengths)
        self.mode_3d.toggled.connect(self._toggle_mode)
        self.moire_cb.toggled.connect(self._toggle_moire)
        self.moire_same_cb.toggled.connect(self._toggle_moire_same)
        for box in (self.a2_box, self.b2_box, self.gamma2_box):
            box.valueChanged.connect(self._sync_moire_bottom)
        for box in (self.a_box, self.b_box, self.c_box, self.alpha_box,
                    self.beta_box, self.gamma_box, self.h_box, self.k_box,
                    self.l_box, self.offset_box, self.kpar_h_box,
                    self.kpar_k_box, self.kpar_l_box, self.azimuth_box):
            box.valueChanged.connect(self._refresh_info)
        for box in (self.zone_conventional, self.zone_irreducible):
            box.toggled.connect(self._refresh_info)

        if self._kz_map:
            self._adapt_to_kz_map()
        self._load_saved_settings()
        if self._kz_map:
            self.mode_3d.setChecked(True)
            self.moire_cb.setChecked(False)
        self._apply_constraints()
        self._toggle_mode()
        self._toggle_moire()
        self._toggle_moire_same()
        self._refresh_info()

    def _adapt_to_kz_map(self):
        """Re-read the controls for a (k_z, k_par) contour.

        Same crystal, different plane: a constant-energy map is the plane
        *perpendicular* to the surface normal, a k_z map the plane that
        *holds* it, together with the slit direction. So the normal becomes
        the k_z axis, a k_par direction is asked for, the azimuth turns
        k_par about the normal instead of turning the picture, and the
        offset moves the plane out of the slit direction. A 2-D layer has
        no k_z to draw and a moire is two layers, so both are hidden.
        """
        self.mode_2d.setVisible(False)
        self.mode_3d.setText("3D crystal (space group) -- k_z map")
        self._form_cut.labelForField(self._normal_row).setText(
            "Surface normal = k_z (hkl)")
        self._form_cut.labelForField(self.offset_box).setText(
            "Offset out of the slit plane (Å⁻¹)")
        self.offset_points_combo.setToolTip(
            "Offsets out of the slit plane at which the measured plane "
            "passes through a high-symmetry point of the first zone.")
        self.offset_box.setToolTip(
            "How far the measured plane sits from Gamma along the third "
            "axis, perpendicular to both k_z and k_par -- 0 for a scan "
            "through normal emission.")
        self._orient_form.labelForField(self.azimuth_box).setText(
            "Rotate k_par about k_z (deg)")
        self.azimuth_box.setToolTip(
            "Turns the k_par direction about the surface normal, for a slit "
            "that is not along a named direction.")
        self.direction_button.setVisible(False)
        self.direction_note.setVisible(False)
        self.group_cut.setTitle("Measured plane (k_z, k_par)")

    # -- small widget factories --------------------------------------------
    @staticmethod
    def _length_box(value):
        box = QDoubleSpinBox()
        box.setDecimals(5)
        box.setRange(0.01, 1000.0)
        box.setSingleStep(0.01)
        box.setValue(value)
        box.setKeyboardTracking(False)
        return box

    @staticmethod
    def _angle_box_180(value):
        box = QDoubleSpinBox()
        box.setDecimals(3)
        box.setRange(1.0, 179.0)
        box.setSingleStep(0.5)
        box.setValue(value)
        box.setKeyboardTracking(False)
        return box

    @staticmethod
    def _miller_box(value):
        box = QSpinBox()
        box.setRange(-20, 20)
        box.setValue(value)
        box.setKeyboardTracking(False)
        return box

    # -- what the space group leaves free -----------------------------------
    def _length_boxes(self):
        return {"a": self.a_box, "b": self.b_box, "c": self.c_box}

    def _angle_boxes(self):
        return {"alpha": self.alpha_box, "beta": self.beta_box,
                "gamma": self.gamma_box}

    def _apply_constraints(self):
        """Disable and drive the cell parameters the space group fixes.

        The alternative -- letting anything be typed and printing a warning
        afterwards -- puts the user in the position of having to know the
        constraint anyway, so the boxes that are not theirs to set are
        switched off and follow the ones that are.
        """
        from arpes_viewer.tools.crystal.lattice import free_parameters
        constraints = free_parameters(int(self.spacegroup_box.value()))
        self._mirrors = dict(constraints.mirrors)

        lengths = self._length_boxes()
        for name, box in lengths.items():
            source = constraints.mirrors.get(name)
            box.setEnabled(source is None)
        for name, box in self._angle_boxes().items():
            fixed = constraints.fixed_angles.get(name)
            box.setEnabled(fixed is None)
            if fixed is not None:
                box.blockSignals(True)
                box.setValue(float(fixed))
                box.blockSignals(False)
        self._sync_mirrored_lengths()

    def _sync_mirrored_lengths(self, *_):
        lengths = self._length_boxes()
        for target, source in getattr(self, "_mirrors", {}).items():
            box = lengths[target]
            box.blockSignals(True)
            box.setValue(lengths[source].value())
            box.blockSignals(False)

    def _space_group_changed(self, *_):
        self._apply_constraints()
        self._refresh_info()

    # -- mode/section visibility ---------------------------------------------
    def _toggle_mode(self, *_):
        is_3d = self.mode_3d.isChecked()
        self.group_3d.setVisible(is_3d)
        self.group_cut.setVisible(is_3d)
        # Qt 5's QFormLayout has no setRowVisible: hide the field and its
        # label separately.
        self._kpar_row.setVisible(self._kz_map)
        self._form_cut.labelForField(self._kpar_row).setVisible(self._kz_map)
        self.group_2d.setVisible(not is_3d)
        # A moire pattern is two stacked layers, so it belongs to the 2-D
        # mode only; hiding rather than disabling keeps the 3-D panel from
        # implying there is a 3-D moire calculation being withheld.
        self.moire_cb.setVisible(not is_3d)
        self.moire_group.setVisible(not is_3d and self.moire_cb.isChecked())
        if is_3d is False and self._preview is not None:
            self._preview.close()
        self._refresh_info()

    def _toggle_moire(self, *_):
        self.moire_group.setVisible(self.moire_cb.isChecked()
                                    and not self.mode_3d.isChecked())

    def _toggle_moire_same(self, *_):
        same = self.moire_same_cb.isChecked()
        for box in (self.a2b_box, self.b2b_box, self.gamma2b_box):
            box.setEnabled(not same)
        self._sync_moire_bottom()

    def _sync_moire_bottom(self, *_):
        """With "same lattice" on, the greyed bottom-layer boxes show the
        top layer's a/b/gamma -- the lattice actually used -- rather than
        whatever they held, which read as a second lattice that was not.
        Unticking it then starts the bottom layer from the top one."""
        if not self.moire_same_cb.isChecked():
            return
        for target, source in ((self.a2b_box, self.a2_box), (self.b2b_box, self.b2_box),
                               (self.gamma2b_box, self.gamma2_box)):
            target.blockSignals(True)
            target.setValue(source.value())
            target.blockSignals(False)

    def zone_kind(self) -> str:
        return "irreducible" if self.zone_irreducible.isChecked() else "conventional"

    # -- reference text, and the 3-D preview ---------------------------------
    def _refresh_info(self, *_):
        """Keep the labels (and the preview window) current. Draws nothing on
        the contour -- that only happens on Plot."""
        from arpes_viewer.tools.crystal.spacegroups import spacegroup_info
        from arpes_viewer.tools.crystal.lattice import free_parameters

        if self.mode_3d.isChecked():
            try:
                number = int(self.spacegroup_box.value())
                info = spacegroup_info(number)
                self.spacegroup_label.setText(
                    f"{info.symbol} (#{info.number}) — {info.crystal_system}, "
                    f"Bravais {info.bravais_symbol}, point group "
                    f"{info.point_group}\n{free_parameters(number).note}")
            except Exception as exc:
                self.spacegroup_label.setText(str(exc))
            self._refresh_offset_presets()
            self.offset_label.setText(self.cut_description())
        else:
            self.spacegroup_label.setText("")
            self.offset_label.setText("")

        self.zone_label.setText(self._zone_description())
        if self._preview is not None and self._preview.isVisible():
            self._preview.refresh()

    def _zone_description(self) -> str:
        if self.zone_kind() == "conventional":
            return ("The first Brillouin zone: the Wigner-Seitz cell of the "
                    "reciprocal lattice.")
        if self.mode_3d.isChecked():
            try:
                from arpes_viewer.tools.crystal.lattice import point_group_operations
                order = len(point_group_operations(self.lattice_params()))
            except Exception as exc:
                return f"Irreducible zone unavailable: {exc}"
            return (f"1/{order} of the zone: the wedge the Laue class repeats "
                    "into the whole of it (the point group plus inversion, "
                    "since time reversal makes E(k) = E(-k)).")
        return ("The wedge of the zone repeated by the plane lattice's own "
                "symmetry. With no space group for a layer, the lattice's "
                "holohedry is assumed -- a layer whose basis is less "
                "symmetric than its lattice has a larger wedge than this.")

    def open_preview(self):
        """The 3-D view of the cut plane, in its own window."""
        if self._preview is not None and self._preview.isVisible():
            self._preview.raise_()
            self._preview.activateWindow()
            return self._preview
        self._preview = CutPlanePreviewDialog(self)
        self._preview.show()
        self._preview.raise_()
        return self._preview

    def preview_closed(self):
        self._preview = None

    # -- geometry ------------------------------------------------------------
    @staticmethod
    def _rotate_xy(x, y, deg):
        r = np.radians(deg)
        c, s = np.cos(r), np.sin(r)
        x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
        return x * c - y * s, x * s + y * c

    def _view_window(self):
        """A square half-extent ``(-half, half)`` for both axes, ``half``
        being the farthest any point of the contour's actual (kx, ky) range
        can be from the origin.

        Used as the tiling window in the zone's own (pre-azimuth-rotation)
        frame: a square of half-width R centred on the origin contains every
        point within distance R of the origin regardless of how that square
        is itself rotated (a disk of radius R fits inside any square of
        half-width R around the same centre) -- so tiling against this
        square, then rotating the result by the azimuth, is guaranteed to
        cover the true (kx, ky) viewport, whatever the azimuth turns out to
        be. It can only over-cover (a few extra tiles get computed and
        clipped away by the plot itself), never under-cover.
        """
        kx = np.asarray(self.contour.angle_defl, dtype=float)
        ky = np.asarray(self.contour.angle_slit, dtype=float)
        half = float(np.hypot(np.max(np.abs(kx)), np.max(np.abs(ky))))
        return (-max(half, 1e-6), max(half, 1e-6)), (-max(half, 1e-6), max(half, 1e-6))

    def lattice_params(self):
        from arpes_viewer.tools.crystal.lattice import LatticeParams
        return LatticeParams(
            self.a_box.value(), self.b_box.value(), self.c_box.value(),
            self.alpha_box.value(), self.beta_box.value(), self.gamma_box.value(),
            space_group=int(self.spacegroup_box.value()))

    def _zone_3d(self):
        """``(zone, b_primitive, b_conventional)`` for the current crystal
        and zone kind, cached.

        Two reciprocal bases, because they answer two different questions
        and confusing them is a real trap for a centred lattice:

        * ``b_primitive`` is the reciprocal of the *primitive* cell. It is
          the lattice the Brillouin zone is the Wigner-Seitz cell of, and
          the one whose translations tile copies of that zone across the
          field of view.
        * ``b_conventional`` is the reciprocal of the *conventional* cell,
          and it is what Miller indices mean. ``(0 0 1)`` on an FCC crystal
          is the cubic face everyone calls (001); read against the primitive
          basis the same three numbers would instead point along a <111>,
          which is not what anyone typing them intends.

        Cached because three different things ask for it while the user
        works -- the offset readout, the 3-D preview, and Plot itself -- and
        building a Wigner-Seitz cell (and then carving a wedge out of it) is
        the one genuinely non-trivial computation here.
        """
        from arpes_viewer.tools.crystal.lattice import (primitive_vectors,
                                           conventional_vectors,
                                           reciprocal_vectors,
                                           point_group_operations)
        from arpes_viewer.tools.crystal.bz3d import wigner_seitz_cell, irreducible_wedge

        params = self.lattice_params()
        kind = self.zone_kind()
        key = (params.a, params.b, params.c, params.alpha, params.beta,
               params.gamma, params.space_group, kind)
        if self._zone_cache is not None and self._zone_cache[0] == key:
            return self._zone_cache[1], self._zone_cache[2], self._zone_cache[3]

        b = reciprocal_vectors(primitive_vectors(params))
        b_conventional = reciprocal_vectors(conventional_vectors(params))
        zone = wigner_seitz_cell(b)
        if kind == "irreducible":
            zone = irreducible_wedge(zone, point_group_operations(params))
        self._zone_cache = (key, zone, b, b_conventional)
        return zone, b, b_conventional

    def cut_geometry(self):
        """``(zone, b, b_conventional, normal, point, u, v)`` for the
        current 3-D settings: the zone, the primitive reciprocal vectors
        that tile it, the conventional ones the Miller indices are read
        against, the cut plane's unit normal and a point on it, and the cut
        polygon in the plane's own coordinates (``None`` if the plane misses
        the zone).

        Shared by Plot and the 3-D preview so that what the preview shows is
        by construction the polygon that gets drawn on the contour, rather
        than a second calculation that could drift from it.
        """
        from arpes_viewer.tools.crystal.bz3d import plane_cut
        if not self.mode_3d.isChecked():
            raise ValueError("there is no cut plane in 2D-layer mode")
        zone, b, b_conventional = self._zone_3d()
        if self._kz_map:
            _kz, _kpar, across = self.kz_frame()
            point = across * self.offset_value()
            u, v = plane_cut(zone.faces, across, point)
            return zone, b, b_conventional, across, point, u, v
        normal = (self.h_box.value() * b_conventional[0]
                  + self.k_box.value() * b_conventional[1]
                  + self.l_box.value() * b_conventional[2])
        length = float(np.linalg.norm(normal))
        if length < 1e-9:
            raise ValueError("the cut plane normal (h, k, l) cannot be (0, 0, 0)")
        normal = normal / length
        point = normal * self.offset_value()
        u, v = plane_cut(zone.faces, normal, point)
        return zone, b, b_conventional, normal, point, u, v

    def offset_value(self) -> float:
        """The offset along the normal: the box's value, or the unrounded
        one a preset put there if the box still shows it."""
        shown = float(self.offset_box.value())
        exact = self._exact_offset
        step = 10.0 ** -self.offset_box.decimals()
        if exact is not None and abs(exact - shown) <= 0.51 * step:
            return float(exact)
        return shown

    def high_symmetry(self):
        """``(representatives, copies)`` of the named points for the current
        crystal (see :mod:`tools.crystal.highsym`): one of each, and every copy in
        the first zone. Cached with the zone, since both follow the cell."""
        from arpes_viewer.tools.crystal.highsym import (high_symmetry_points,
                                           equivalent_points)
        from arpes_viewer.tools.crystal.lattice import reciprocal_vectors, primitive_vectors
        from arpes_viewer.tools.crystal.bz3d import wigner_seitz_cell
        params = self.lattice_params()
        key = (params.a, params.b, params.c, params.alpha, params.beta,
               params.gamma, params.space_group)
        cached = getattr(self, "_highsym_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1], cached[2]
        representatives = high_symmetry_points(params)
        # the full zone's copies whichever zone is drawn: an irreducible
        # wedge is a part of the same zone, and its corners are among them
        full = wigner_seitz_cell(reciprocal_vectors(primitive_vectors(params)))
        copies = equivalent_points(params, representatives, full)
        self._highsym_cache = (key, representatives, copies)
        return representatives, copies

    def _plane_normal(self):
        """The unit vector the offset is measured along: the cut normal, or
        for a k_z map the axis out of the measured plane."""
        if self._kz_map:
            return self.kz_frame()[2]
        normal = np.array([self.h_box.value(), self.k_box.value(),
                           self.l_box.value()], dtype=float) @ self._zone_3d()[2]
        length = float(np.linalg.norm(normal))
        if length < 1e-9:
            raise ValueError("the cut plane normal (h, k, l) cannot be (0, 0, 0)")
        return normal / length

    #: the most offsets offered at once; a low-symmetry normal passes
    #: through a different point every few hundredths of an Å⁻¹
    _MAX_PRESETS = 24

    def _refresh_offset_presets(self):
        """Fill the "Through point" list for the current crystal and normal."""
        from arpes_viewer.tools.crystal.highsym import plane_offsets
        combo = self.offset_points_combo
        try:
            normal = self._plane_normal()
            key = (tuple(np.round(normal, 9)), self.lattice_params())
            if key == self._offset_presets_key:
                return
            _representatives, copies = self.high_symmetry()
            presets = plane_offsets(copies, normal)
        except Exception as exc:                          # noqa: BLE001
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(f"(unavailable: {exc})", None)
            combo.blockSignals(False)
            self._offset_presets_key = None
            return
        self._offset_presets_key = key
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("Choose a high-symmetry point...", None)
        for offset, labels in presets[:self._MAX_PRESETS]:
            combo.addItem(f"{', '.join(labels)}   ({offset:.4f} Å⁻¹)", offset)
        if len(presets) > self._MAX_PRESETS:
            combo.addItem(f"... {len(presets) - self._MAX_PRESETS} more, "
                          "further out", None)
        combo.setCurrentIndex(0)
        combo.blockSignals(False)

    def _offset_point_chosen(self, index: int):
        offset = self.offset_points_combo.itemData(index)
        if offset is None:
            return
        self._exact_offset = float(offset)
        # setValue emits valueChanged, which refreshes the text and preview
        self.offset_box.setValue(float(offset))
        if abs(self.offset_box.value() - float(offset)) < 1e-12:
            self._refresh_info()

    def points_in_plane(self):
        """The copies of the named points lying in the current plane, with
        their position: ``[(label, k), ...]`` (Cartesian)."""
        from arpes_viewer.tools.crystal.highsym import points_on_plane
        _representatives, copies = self.high_symmetry()
        normal = self._plane_normal()
        return [(p.label, p.k) for p in
                points_on_plane(copies, normal, self.offset_value(), tol=1e-4)]

    def _contour_labels(self, tiled: bool):
        """``[(label, x, y), ...]`` to write on the contour: the named points
        the plane holds, in the contour's own coordinates (after the azimuth
        for a constant-energy map; (k_z, k_par) for a k_z map)."""
        from arpes_viewer.tools.crystal.highsym import points_in_frame
        from arpes_viewer.tools.crystal.bz3d import plane_basis
        _zone, b, _b_conv = self._zone_3d()
        _representatives, copies = self.high_symmetry()
        if self._kz_map:
            along_kz, along_kpar, across = self.kz_frame()
            kz = np.asarray(self.contour.angle_defl, dtype=float)
            kpar = np.asarray(self.contour.angle_slit, dtype=float)
            x_range = (float(np.nanmin(kz)), float(np.nanmax(kz)))
            y_range = (float(np.nanmin(kpar)), float(np.nanmax(kpar)))
            found = points_in_frame(copies, b, across * self.offset_value(),
                                    along_kz, along_kpar, x_range, y_range,
                                    tol=1e-4)
            return found
        normal = self._plane_normal()
        point = normal * self.offset_value()
        u_axis, v_axis = plane_basis(normal)
        if tiled:
            u_range, v_range = self._view_window()
            found = points_in_frame(copies, b, point, u_axis, v_axis,
                                    u_range, v_range, tol=1e-4)
        else:
            found = [(label, float(np.dot(k - point, u_axis)),
                      float(np.dot(k - point, v_axis)))
                     for label, k in self.points_in_plane()]
        azimuth = self.azimuth_box.value()
        out = []
        for label, x, y in found:
            rx, ry = self._rotate_xy(x, y, azimuth)
            out.append((label, float(rx), float(ry)))
        return out

    def kz_frame(self):
        """``(along_kz, along_kpar, across)`` for a k_z map, as unit
        vectors (see :func:`tools.crystal.bz3d.kz_frame`)."""
        from arpes_viewer.tools.crystal.bz3d import kz_frame
        return kz_frame(self.lattice_params(),
                        (self.h_box.value(), self.k_box.value(),
                         self.l_box.value()),
                        (self.kpar_h_box.value(), self.kpar_k_box.value(),
                         self.kpar_l_box.value()),
                        float(self.azimuth_box.value()))

    @staticmethod
    def _distance_to_boundary(zone, normal) -> float:
        """How far the plane can slide along ``normal`` before it leaves the
        zone -- the number that makes an offset in A^-1 mean something."""
        from arpes_viewer.tools.crystal.bz3d import face_planes
        normals, offsets = face_planes(zone.faces)
        along = normals @ normal
        ahead = along > 1e-12
        if not np.any(ahead):
            return float("inf")
        return float(np.min(offsets[ahead] / along[ahead]))

    def cut_description(self) -> str:
        """One line about where the cut plane currently sits, for the dialog
        and for the preview window's own caption."""
        try:
            zone, _b, _b_conv, normal, _point, u, _v = self.cut_geometry()
        except Exception as exc:
            return str(exc)
        offset = self.offset_value()
        if self._kz_map:
            along_kz, along_kpar, _across = self.kz_frame()
            text = (f"k_z along ({self.h_box.value()} {self.k_box.value()} "
                    f"{self.l_box.value()}), k_par along "
                    f"{np.round(along_kpar, 3).tolist()} (Cartesian, "
                    f"a along x), offset {offset:.4g} Å⁻¹ out of that plane")
            if u is None:
                text += " — the plane misses the zone at Γ."
            return text
        reach = self._distance_to_boundary(zone, normal)
        extent = float(np.max(np.linalg.norm(zone.vertices, axis=1)))
        text = (f"({self.h_box.value()} {self.k_box.value()} {self.l_box.value()}) "
                f"normal, offset {offset:.4g} Å⁻¹")
        if not np.isfinite(reach) or reach <= 1e-9 * max(extent, 1.0):
            # A wedge has its apex at Gamma, so along a normal that points
            # straight out of one of its own faces there is no room at all
            # to slide the plane -- worth saying, rather than printing a
            # fraction of something that is numerically zero.
            text += (" — this zone does not extend from Γ along that "
                     "normal at all (an irreducible wedge has its apex "
                     "there), so only offset 0 meets it")
        else:
            text += (f" = {offset / reach:.3f} of the {reach:.4g} "
                     f"Å⁻¹ from Γ to the zone edge along it")
        if u is None:
            top = float(np.max(zone.vertices @ normal))
            if abs(offset - top) < 1e-4:
                text += (" — the plane only touches this zone at a corner or "
                         "an edge; with Repeat on, the copies beside it are "
                         "cut there.")
            else:
                text += " — the plane misses the zone entirely."
        else:
            text += f"; the cut is a {len(u) - 1}-sided polygon."
        return text

    def _zone_2d(self, a, b_length, gamma_deg):
        """``(polygons, g1, g2)`` for a plane lattice: the zone (or its
        irreducible wedge), tiled and rotated ready to draw."""
        from arpes_viewer.tools.crystal.bz2d import (reciprocal_vectors_2d,
                                        wigner_seitz_cell_2d, tile_2d,
                                        lattice_point_group_2d,
                                        irreducible_cell_2d)
        a1 = np.array([a, 0.0])
        a2 = np.array([b_length * np.cos(np.radians(gamma_deg)),
                       b_length * np.sin(np.radians(gamma_deg))])
        g1, g2 = reciprocal_vectors_2d(a1, a2)
        polygon = wigner_seitz_cell_2d(g1, g2)
        if self.zone_kind() == "irreducible":
            polygon = irreducible_cell_2d(polygon, lattice_point_group_2d(g1, g2))
        if self.tile_cb.isChecked():
            x_range, y_range = self._view_window()
            tiles = tile_2d(polygon, g1, g2, x_range, y_range)
        else:
            tiles = [polygon]
        azimuth = self.azimuth_box.value()
        return ([self._rotate_xy(t[:, 0], t[:, 1], azimuth) for t in tiles],
                g1, g2)

    # -- picking a direction off the contour ----------------------------------
    def _toggle_direction_picking(self, on: bool):
        if on:
            self._direction_points = []
            self.contour.view.clear_overlays()
            self.contour.view.start_point_picking(self._add_direction_point)
            self.direction_note.setText(
                "Click one or two points on the contour along the direction "
                "you want the angle of.")
        else:
            self.contour.view.stop_point_picking()
            self.contour.view.clear_overlays()

    @staticmethod
    def _angle_of(p0, p1) -> float:
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        if abs(dx) < 1e-12 and abs(dy) < 1e-12:
            raise ValueError("the two points coincide")
        return float(np.degrees(np.arctan2(dy, dx)))

    @staticmethod
    def _upright_of(p0, p1) -> float:
        """The smallest turn that stands the picked line along ky.

        Reported beside the raw direction because it is the number that gets
        typed into a rotation: the raw angle depends on which point was
        clicked first and which side of the origin they sit on, and a line
        has neither. Same definition as the k-conversion dialog's, from the
        same function, so the two cannot drift apart.
        """
        from arpes_viewer.tools.momentum.kspace import points_to_azimuth

        return points_to_azimuth([p0, p1])

    def _add_direction_point(self, x: float, y: float):
        self._direction_points.append((x, y))
        if len(self._direction_points) > 2:
            self._direction_points = self._direction_points[-1:]
        xs = [p[0] for p in self._direction_points]
        ys = [p[1] for p in self._direction_points]
        self.contour.view.show_picked_points(xs, ys)
        if len(self._direction_points) == 1:
            pair = [(0.0, 0.0), (xs[0], ys[0])]
        else:
            pair = list(self._direction_points)
        try:
            angle = self._angle_of(pair[0], pair[1])
            upright = self._upright_of(pair[0], pair[1])
        except ValueError as exc:
            self.direction_note.setText(str(exc))
            return
        if len(self._direction_points) == 1:
            self.contour.view.show_overlay_path([0.0, xs[0]], [0.0, ys[0]])
            self.direction_note.setText(
                f"One point: the line from k = (0, 0) to it sits at "
                f"{angle:.3f}° (counter-clockwise from kx); the smallest "
                f"rotation standing it upright is {upright:.3f}°. Click a "
                "second point to use the line between the two instead.")
        else:
            self.contour.view.show_overlay_path(xs, ys)
            self.direction_note.setText(
                f"Two points: {angle:.3f}° counter-clockwise from kx, which "
                f"depends on the order you clicked them; the smallest "
                f"rotation standing that line upright is {upright:.3f}°, "
                f"which does not.")

    # -- drawing, on request only ----------------------------------------------
    def plot(self):
        """Work out the zone and draw it. The only thing here that touches
        the contour."""
        try:
            if self.moire_cb.isChecked() and not self.mode_3d.isChecked():
                message = self._plot_moire()
            else:
                message = self._plot_single()
        except Exception as exc:
            # The old drawing is taken away rather than left behind: an
            # overlay that no longer matches the settings beside it is worse
            # than no overlay.
            self.contour.view.clear_bz_overlay()
            self.note.setText(f"Could not plot: {exc}")
            return None
        self.note.setText(message)
        self.contour.statusBar().showMessage(message)
        self._save_settings()
        return message

    def _plot_single(self) -> str:
        if self.mode_3d.isChecked():
            from arpes_viewer.tools.crystal.bz3d import tile_and_cut, kz_zone_cuts
            zone, b, _b_conv, normal, point, u, v = self.cut_geometry()
            if self._kz_map:
                # Already in the contour's own (k_z, k_par) axes: the
                # azimuth turned k_par about the normal inside kz_frame, so
                # there is no picture rotation left to apply.
                kz = np.asarray(self.contour.angle_defl, dtype=float)
                kpar = np.asarray(self.contour.angle_slit, dtype=float)
                polygons = kz_zone_cuts(
                    zone, b, self.kz_frame(),
                    (float(np.nanmin(kz)), float(np.nanmax(kz))),
                    (float(np.nanmin(kpar)), float(np.nanmax(kpar))),
                    offset=self.offset_value(),
                    tile=self.tile_cb.isChecked())
                if not polygons:
                    raise ValueError(
                        "no copy of the zone meets this k_z map's plane -- "
                        "reduce the offset, or check the (h k l) normal")
            else:
                if self.tile_cb.isChecked():
                    u_range, v_range = self._view_window()
                    cuts = tile_and_cut(zone, b, normal, point, u_range, v_range)
                else:
                    cuts = [] if u is None else [(u, v)]
                if not cuts:
                    raise ValueError(
                        "the cut plane does not meet the zone -- reduce the "
                        "offset, or check the (h k l) normal")
                azimuth = self.azimuth_box.value()
                polygons = [self._rotate_xy(cu, cv, azimuth) for cu, cv in cuts]
        else:
            polygons, _g1, _g2 = self._zone_2d(
                self.a2_box.value(), self.b2_box.value(), self.gamma2_box.value())

        for name in ("bz_top", "bz_bottom", "bz_moire"):
            self.contour.view.set_bz_layer(name, [])
        self.contour.view.set_bz_layer("bz_main", polygons, color="#39c2ff")
        labels = []
        if self.mode_3d.isChecked() and self.labels_cb.isChecked():
            try:
                labels = self._contour_labels(self.tile_cb.isChecked())
            except Exception:                              # noqa: BLE001
                labels = []     # the zone is the point; names are a help
        self.contour.view.set_bz_labels(labels)
        text = (f"{self.zone_kind()} zone: {len(polygons)} polygon(s) drawn "
                f"on the contour.")
        if labels:
            names = sorted({label for label, _x, _y in labels})
            text += f" Points labelled: {', '.join(names)}."
        return text

    def _plot_moire(self) -> str:
        from arpes_viewer.tools.crystal.bz2d import (reciprocal_vectors_2d,
                                        wigner_seitz_cell_2d, tile_2d,
                                        lattice_point_group_2d,
                                        irreducible_cell_2d)
        from arpes_viewer.tools.crystal.moire import hex_moire_lattice_fast, moire_bz

        a_top, b_top, gamma_top = (self.a2_box.value(), self.b2_box.value(),
                                   self.gamma2_box.value())
        if self.moire_same_cb.isChecked():
            a_bot, b_bot, gamma_bot = a_top, b_top, gamma_top
        else:
            a_bot, b_bot, gamma_bot = (self.a2b_box.value(), self.b2b_box.value(),
                                       self.gamma2b_box.value())
        twist = self.twist_box.value()
        azimuth = self.azimuth_box.value()
        irreducible = self.zone_kind() == "irreducible"

        top_polygons, g1_top, g2_top = self._zone_2d(a_top, b_top, gamma_top)

        # The bottom layer is built rotated by the twist: that is the
        # *relative* angle between the layers, while the dialog's azimuth
        # turns the finished picture as a whole, so the two must not be
        # rolled into one rotation.
        a1_bot = np.array([a_bot, 0.0])
        a2_bot = np.array([b_bot * np.cos(np.radians(gamma_bot)),
                           b_bot * np.sin(np.radians(gamma_bot))])
        radians = np.radians(twist)
        rotation = np.array([[np.cos(radians), -np.sin(radians)],
                             [np.sin(radians), np.cos(radians)]])
        a1_bot, a2_bot = rotation @ a1_bot, rotation @ a2_bot
        g1_bot, g2_bot = reciprocal_vectors_2d(a1_bot, a2_bot)

        def drawn(polygon, g1, g2):
            if irreducible:
                polygon = irreducible_cell_2d(polygon, lattice_point_group_2d(g1, g2))
            if self.tile_cb.isChecked():
                x_range, y_range = self._view_window()
                tiles = tile_2d(polygon, g1, g2, x_range, y_range)
            else:
                tiles = [polygon]
            return [self._rotate_xy(t[:, 0], t[:, 1], azimuth) for t in tiles]

        bottom_polygons = drawn(wigner_seitz_cell_2d(g1_bot, g2_bot), g1_bot, g2_bot)
        gm1, gm2, moire_polygon = moire_bz(g1_top, g2_top, g1_bot, g2_bot)
        moire_polygons = drawn(moire_polygon, gm1, gm2)

        am1, _am2 = reciprocal_vectors_2d(gm1, gm2)
        moire_period = float(np.linalg.norm(am1))

        self.contour.view.set_bz_layer(
            "bz_top", top_polygons if self.show_top_cb.isChecked() else [],
            color="#39c2ff")
        self.contour.view.set_bz_layer(
            "bz_bottom", bottom_polygons if self.show_bottom_cb.isChecked() else [],
            color="#ff9c39")
        self.contour.view.set_bz_layer(
            "bz_moire", moire_polygons if self.show_moire_cb.isChecked() else [],
            color="#ff3ce0")
        self.contour.view.set_bz_layer("bz_main", [])
        self.contour.view.set_bz_labels([])

        message = (f"moire real-space period ≈ {moire_period:.4g} Å "
                   f"({len(top_polygons)} top, {len(bottom_polygons)} bottom, "
                   f"{len(moire_polygons)} moire polygon(s))")
        hexagonal = (lambda length, other, angle:
                     abs(length - other) < 1e-6 * max(length, 1e-9)
                     and abs(angle - 120.0) < 0.5)
        if (hexagonal(a_top, b_top, gamma_top)
                and hexagonal(a_bot, b_bot, gamma_bot)):
            try:
                fast, _rotation = hex_moire_lattice_fast(a_top, a_bot, twist)
                message += f"; closed-form (hexagonal) fast path: {fast:.4g} Å"
                if abs(twist) > 30.0 and np.isclose(a_top, a_bot):
                    message += (" (only exact for |twist| <= 30 deg; the general "
                                "method used for the drawing folds correctly "
                                "beyond that, see tools/crystal/moire.py)")
            except Exception:
                pass
        return message

    def _clear_overlay(self):
        self.contour.view.clear_bz_overlay()
        # Cleared on purpose: the dataset forgets it too.
        self.contour.bz_recorded(None)
        self.note.setText("Overlay cleared.")

    # -- persistence: data.scan.info["bz.*"], flat scalars like kconv/arbcut -
    def _settings_widgets(self):
        return (self.mode_3d, self.mode_2d, self.a_box, self.b_box, self.c_box,
                self.alpha_box, self.beta_box, self.gamma_box,
                self.spacegroup_box, self.h_box, self.k_box, self.l_box,
                self.kpar_h_box, self.kpar_k_box, self.kpar_l_box,
                self.offset_box, self.a2_box, self.b2_box, self.gamma2_box,
                self.azimuth_box, self.tile_cb, self.labels_cb, self.moire_cb,
                self.moire_same_cb, self.a2b_box, self.b2b_box,
                self.gamma2b_box, self.twist_box, self.show_top_cb,
                self.show_bottom_cb, self.show_moire_cb,
                self.zone_conventional, self.zone_irreducible)

    def _load_saved_settings(self):
        widgets = self._settings_widgets()
        for widget in widgets:
            widget.blockSignals(True)
        try:
            info = self.contour.data.scan.info
            last = self._last_used()

            # The azimuth turns the picture on a constant-energy map and
            # k_par about the normal on a k_z map: not the same number, so
            # it only carries over between two maps of the same kind.
            skipped = set(self._NOT_CARRIED)
            if int(last.get("kz_map", 0)) != int(self._kz_map):
                skipped.add("azimuth_deg")

            def saved(key, default):
                if key not in skipped:
                    default = last.get(key, default)
                return info.get(self._PREFIX + key, default)

            # Not setChecked(False) on whichever radio is currently checked:
            # for an exclusive pair, Qt refuses to leave both unchecked, so
            # unchecking the sole checked one is a silent no-op -- checking
            # the *other* one is what actually switches the pair.
            if saved("mode", "3d") == "2d":
                self.mode_2d.setChecked(True)
            else:
                self.mode_3d.setChecked(True)
            if saved("zone", "conventional") == "irreducible":
                self.zone_irreducible.setChecked(True)
            else:
                self.zone_conventional.setChecked(True)
            self.spacegroup_box.setValue(int(saved("space_group", 1)))
            self.a_box.setValue(float(saved("a", 3.0)))
            self.b_box.setValue(float(saved("b", 3.0)))
            self.c_box.setValue(float(saved("c", 3.0)))
            self.alpha_box.setValue(float(saved("alpha", 90.0)))
            self.beta_box.setValue(float(saved("beta", 90.0)))
            self.gamma_box.setValue(float(saved("gamma", 90.0)))
            self.h_box.setValue(int(saved("h", 0)))
            self.k_box.setValue(int(saved("k", 0)))
            self.l_box.setValue(int(saved("l", 1)))
            self.kpar_h_box.setValue(int(saved("kpar_h", 0)))
            self.kpar_k_box.setValue(int(saved("kpar_k", 0)))
            self.kpar_l_box.setValue(int(saved("kpar_l", 0)))
            self.offset_box.setValue(float(saved("offset", 0.0)))
            self.a2_box.setValue(float(saved("a2", 3.0)))
            self.b2_box.setValue(float(saved("b2", 3.0)))
            self.gamma2_box.setValue(float(saved("gamma2", 120.0)))
            self.azimuth_box.setValue(float(saved("azimuth_deg", 0.0)))
            self.tile_cb.setChecked(bool(int(saved("tile", 1))))
            self.labels_cb.setChecked(bool(int(saved("labels", 1))))
            self.moire_cb.setChecked(bool(int(saved("moire", 0))))
            self.moire_same_cb.setChecked(bool(int(saved("moire_same", 1))))
            self.a2b_box.setValue(float(saved("a2b", 3.0)))
            self.b2b_box.setValue(float(saved("b2b", 3.0)))
            self.gamma2b_box.setValue(float(saved("gamma2b", 120.0)))
            self.twist_box.setValue(float(saved("twist_deg", 0.0)))
            self.show_top_cb.setChecked(bool(int(saved("show_top", 1))))
            self.show_bottom_cb.setChecked(bool(int(saved("show_bottom", 1))))
            self.show_moire_cb.setChecked(bool(int(saved("show_moire", 1))))
        except Exception:
            pass    # a first-ever use of the tool has nothing to load yet
        finally:
            for widget in widgets:
                widget.blockSignals(False)

    @classmethod
    def _last_used(cls) -> dict:
        from arpes_viewer.tools.runtime.system import load_config
        try:
            return load_config(cls.last_used_path(), {})
        except Exception:                                  # noqa: BLE001
            return {}

    @classmethod
    def _remember(cls, values: dict):
        from arpes_viewer.tools.runtime.system import dump_config
        try:
            dump_config(cls.last_used_path(),
                        {key: value for key, value in values.items()
                         if key not in cls._NOT_CARRIED})
        except Exception:                                  # noqa: BLE001
            pass    # a convenience: an unwritable home must not stop Plot

    def _save_settings(self):
        """Keep the settings with the dataset, and as the last used -- and
        the zone as drawn, which makes it a property of the dataset: its
        viewers can show it again, and its exports draw it, without this
        dialog working it out anew."""
        values = self._current_settings()
        info = self.contour.data.scan.info
        for key, value in values.items():
            info[self._PREFIX + key] = value
        self._remember(values)
        self.contour.bz_recorded(self.contour.view.bz_overlay_state(),
                                 {self._PREFIX + k: v for k, v in values.items()})

    def _current_settings(self) -> dict:
        return {
            "mode": "3d" if self.mode_3d.isChecked() else "2d",
            "zone": self.zone_kind(),
            "space_group": int(self.spacegroup_box.value()),
            "a": self.a_box.value(), "b": self.b_box.value(), "c": self.c_box.value(),
            "alpha": self.alpha_box.value(), "beta": self.beta_box.value(),
            "gamma": self.gamma_box.value(),
            "h": int(self.h_box.value()), "k": int(self.k_box.value()),
            "l": int(self.l_box.value()),
            "kpar_h": int(self.kpar_h_box.value()),
            "kpar_k": int(self.kpar_k_box.value()),
            "kpar_l": int(self.kpar_l_box.value()),
            "offset": self.offset_value(),
            "a2": self.a2_box.value(), "b2": self.b2_box.value(),
            "gamma2": self.gamma2_box.value(),
            "azimuth_deg": self.azimuth_box.value(),
            "tile": int(self.tile_cb.isChecked()),
            "labels": int(self.labels_cb.isChecked()),
            "moire": int(self.moire_cb.isChecked()),
            "moire_same": int(self.moire_same_cb.isChecked()),
            "a2b": self.a2b_box.value(), "b2b": self.b2b_box.value(),
            "gamma2b": self.gamma2b_box.value(),
            "twist_deg": self.twist_box.value(),
            "show_top": int(self.show_top_cb.isChecked()),
            "show_bottom": int(self.show_bottom_cb.isChecked()),
            "show_moire": int(self.show_moire_cb.isChecked()),
            "kz_map": int(self._kz_map),
        }

    def closeEvent(self, event):
        # The crystal is remembered on close too, not only on Plot: typing it
        # in and closing again is setting it up for the next map. The plane
        # (normal, in-plane direction, height, azimuth) is not: turning it to
        # look at the zone from another side, then closing, must not change
        # what the next Plot -- or the next dataset -- uses. Only Plot keeps
        # a plane.
        settings = self._current_settings()
        last = self._last_used()
        for key in self._PLANE_KEYS:
            if key in last:
                settings[key] = last[key]
            else:
                settings.pop(key, None)
        self._remember(settings)
        # Same rule as the other picking dialogs: picking must not outlive
        # the dialog. The drawn zone itself is untouched -- it is meant to
        # stay on the contour after this closes.
        if self.direction_button.isChecked():
            self.direction_button.setChecked(False)
        else:
            self.contour.view.stop_point_picking()
            self.contour.view.clear_overlays()
        if self._preview is not None:
            self._preview.close()
        super().closeEvent(event)
