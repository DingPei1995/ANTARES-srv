"""Last step of the Rotate sample tab: put the sample back on the analyzer focus by the optic position (ZPS / CPS).

At large |SRz| the copper braid can pull the sample stage (seen 2026-11-29: ~0.1 mm, mostly along the beam), so the
SN reading no longer tells whether the sample is on the analyzer focus. The optic does: its working distance is fixed,
so the optic position at which the sample is in focus tells where along the beam the sample is. The stage then moves
by that distance against the beam (ST and SN together, SZ unchanged): a relative move that does not rely on the
motor readings (rotation.pull_back_to_focus; the same idea as the Quick sample rotation tab, which locates the sample
by the optic focus).

The step is folded away by default, so the steps above look as before; `braid_warning` is the reminder shown by the
rotation tabs for |SRz| > BRAID_SRZ.
"""

from __future__ import annotations

from ._qt import QtCore, QtWidgets
from .stage_panel import MOTOR_SPECS, MotorForm, equal_row, out_of_range, spin
from ..alignment.rotation import pull_back_to_focus
from ..core.motors import BRAID_FOCUS_HINT, BRAID_SRZ

Qt = QtCore.Qt

BOX_STYLE = "font-size: 13px; padding: 6px; background: #f6f6f6; border: 1px solid #ddd;"
COLLISION_STYLE = "<br><span style='color:#b00'><b>Collision: the plate would touch {}.</b></span>"
TITLE = "5. Large SRz: sample off the analyzer focus? Pull it back by the {} position"


def braid_warning(srz: float, optic: str, how: str) -> str:
    """Reminder (HTML) for a rotation beyond ±BRAID_SRZ; empty otherwise. `how`: what to do in that tab."""
    if abs(srz) <= BRAID_SRZ:
        return ""
    return (f"<br><span style='color:#b05a00'><b>SRz beyond ±{BRAID_SRZ:g}°: the copper braid can pull the sample "
            "stage</b> (seen as a ~0.1 mm displacement, mostly along the beam), so the SN reading no longer tells "
            f"whether the sample is on the analyzer focus. Once the sample is found there, judge by the {optic} "
            f"position: {how}</span>")


class FocusPullBox(QtWidgets.QWidget):
    def __init__(self, stage_panel, layout_getter, new_position, send, parent=None):
        """`stage_panel`: model, optics calibration, optic name, Stage tab values, anti-collision check;
        `layout_getter()`: the samples (only to compare with the motor readings); `new_position()`: (motors, optic)
        of steps 3 / 4, or None; `send(new, optic)`: puts the result in the Stage tab."""
        super().__init__(parent)
        self.stage = stage_panel
        self._layout_getter, self._new_position, self._send = layout_getter, new_position, send
        self.result = None

        self.header = QtWidgets.QToolButton()
        self.header.setCheckable(True)
        self.header.setArrowType(Qt.RightArrow)
        self.header.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.header.setStyleSheet("QToolButton { border: none; font-weight: bold; }")
        # a long title must not widen the column of the steps above
        self.header.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
        self.header.toggled.connect(self.expand)
        self.body = QtWidgets.QGroupBox()
        intro = QtWidgets.QLabel(
            "At large SRz the copper braid can pull the sample stage, so the SN reading may not tell whether the "
            "sample is on the analyzer focus. The optic does: enter the position where the sample is <b>on the beam "
            "and in focus</b>, and the optic position there. ST and SN then move it along the beam onto the analyzer "
            "focus (SZ, SRn, SRz, PIX, PIY unchanged). This is a relative move from the optic position: it does not "
            "rely on the motor readings, only on the optics reference of the configuration.")
        intro.setWordWrap(True)
        intro.setTextFormat(Qt.RichText)
        self.found = MotorForm()
        self.optic_label = QtWidgets.QLabel()
        self.optic = spin(0.0, -10000, 10000, 4, 0.01)
        self.optic.setToolTip("Optic position at which the sample is in focus at that position.")
        form = QtWidgets.QFormLayout()
        form.addRow(self.optic_label, self.optic)
        from_stage = QtWidgets.QPushButton("From Stage tab")
        from_stage.setToolTip("Take the positions and the optic position of the Stage && Optics tab.")
        from_stage.clicked.connect(self.copy_from_stage)
        from_new = QtWidgets.QPushButton("From steps 3 / 4")
        from_new.setToolTip("Take the new position of step 3 (or step 4 if computed); then enter the optic position "
                            "at which the sample is really in focus there.")
        from_new.clicked.connect(self.copy_from_new)
        compute = QtWidgets.QPushButton("Put it on the analyzer focus: correct ST / SN and the optic")
        compute.clicked.connect(self.compute)
        self.label = QtWidgets.QLabel()
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.label.setStyleSheet(BOX_STYLE)
        self.label.hide()
        self.send_button = QtWidgets.QPushButton("Send to Stage && Optics tab")
        self.send_button.clicked.connect(self.send)
        self.send_button.hide()
        bb = QtWidgets.QVBoxLayout(self.body)
        bb.addWidget(intro)
        bb.addWidget(self.found)
        bb.addLayout(form)
        bb.addLayout(equal_row(from_stage, from_new))
        bb.addWidget(compute)
        bb.addWidget(self.label)
        bb.addWidget(self.send_button)
        self.body.hide()
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.header)
        box.addWidget(self.body)
        self.update_optic()

    def optic_name(self) -> str:
        return self.stage.record.optic_name

    def update_optic(self) -> None:
        name = self.optic_name()
        self.header.setText(TITLE.format(name))
        self.optic_label.setText(f"{name[0].upper()}{name[1:]} position (in focus there)")

    def apply_limits(self) -> None:
        self.found.apply_limits()

    def expand(self, on: bool = True) -> None:
        if self.header.isChecked() != on:
            self.header.setChecked(on)  # comes back here through `toggled`
            return
        self.header.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.body.setVisible(on)

    def copy_from_stage(self) -> None:
        self.found.set_value(self.stage.motors.value())
        self.optic.setValue(self.stage.optic_pos.value())

    def copy_from_new(self) -> None:
        got = self._new_position()
        if got is None:
            self.label.setText("<b>Compute the new position (step 3) first.</b>")
            self.label.show()
            return
        m, optic = got
        self.found.set_value(m)
        if optic is not None:
            self.optic.setValue(optic)

    def compute(self) -> None:
        name = self.optic_name()
        m, optic = self.found.value(), self.optic.value()
        p = self.result = pull_back_to_focus(self.stage.model(), m, self.stage.calibration(), optic,
                                             self._layout_getter())
        y = p.beam_offset
        if abs(y) < 0.5e-3:
            text = f"By the {name} position the sample is already on the analyzer focus: nothing to move."
        else:
            side = "downstream" if y > 0 else "upstream"
            rows = []
            for key in ("st", "sn", "sz"):
                label, *_, suffix = MOTOR_SPECS[key]
                a, b = getattr(p.found, key), getattr(p.new, key)
                rows.append((label, f"{a:.4f}", f"<b>{b:.4f}</b>", f"{b - a:+.4f}", suffix.strip()))
            rows.append((name, f"{p.optic_found:.4f}", f"<b>{p.optic_new:.4f}</b>",
                         f"{p.optic_new - p.optic_found:+.4f}", ""))
            body = "".join(f"<tr><td>{a}</td><td align=right>{b}</td><td align=right>{c}</td>"
                           f"<td align=right>{d}</td><td>{u}</td></tr>" for a, b, c, d, u in rows)
            text = (f"By the {name} position the sample is <b>{abs(y) * 1000:.0f} µm {side}</b> of the analyzer "
                    f"focus. At SRn = {m.srn:.3f}°, SRz = {m.srz:.3f}°, PIX = {m.pix:g}, PIY = {m.piy:g} µm "
                    "(unchanged), it slides along the beam onto the analyzer focus with:"
                    f"<table cellspacing=0 cellpadding=3><tr><th></th><th>found</th><th>new</th><th>Δ</th><th></th>"
                    f"</tr>{body}</table>"
                    f"Check there that the sample is in focus at {name} {p.optic_new:.4f}.")
        if p.model_offset is not None:
            diff = y - p.model_offset
            note = (f"The motor readings and the height of {p.target} put it {p.model_offset * 1000:+.0f} µm along "
                    f"the beam; the {name} says {diff * 1000:+.0f} µm more.")
            if abs(diff) > BRAID_FOCUS_HINT:
                note = (f"<span style='color:#b05a00'><b>{note}</b> More than {BRAID_FOCUS_HINT * 1000:.0f} µm: the "
                        "stage may be displaced (copper braid at large SRz) or the sample height is off. The "
                        f"correction above follows the {name}.</span>")
            text += "<br>" + note
        bad = out_of_range(p.new)
        if bad:
            text += f"<br><span style='color:#b00'><b>Out of range: {', '.join(bad)}</b></span>"
        hits = self.stage.move_collisions(p.new, p.optic_new, p.optic_found)
        if hits:
            text += COLLISION_STYLE.format(hits)
        self.label.setText(text)
        self.label.show()
        self.send_button.setVisible(abs(y) >= 0.5e-3)

    def send(self) -> None:
        p = self.result
        if p is None:
            return
        bad = out_of_range(p.new)
        if bad:
            QtWidgets.QMessageBox.warning(self, "Out of range", "Not reachable:\n" + "\n".join(bad))
            return
        hits = self.stage.move_collisions(p.new, p.optic_new, p.optic_found)
        if hits:
            QtWidgets.QMessageBox.warning(self, "Collision", f"Not reachable: the plate would touch {hits}.")
            return
        self._send(p.new, p.optic_new)
