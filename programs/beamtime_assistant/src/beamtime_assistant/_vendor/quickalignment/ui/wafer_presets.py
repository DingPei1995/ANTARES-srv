"""Silicon wafer thickness presets for the sample height H.

Many users mount a piece of a standard Si wafer without knowing its thickness: the presets give the usual
thicknesses by wafer diameter (SEMI M1, polished prime wafers, tolerance about ±20-25 µm) plus the 500 µm 100 mm
wafer often sold for SiO2/Si device chips. Picking one fills the height box; any other value can still be typed.
"""

from __future__ import annotations

from ._qt import QtWidgets

CUSTOM = "Custom"

# (label, thickness in mm)
WAFER_PRESETS: tuple[tuple[str, float], ...] = (
    ('Si 2" (50.8 mm)', 0.279),
    ('Si 3" (76.2 mm)', 0.381),
    ('Si 100 mm (4") thin', 0.500),
    ('Si 100 mm (4")', 0.525),
    ('Si 125 mm (5")', 0.625),
    ('Si 150 mm (6")', 0.675),
    ('Si 200 mm (8")', 0.725),
    ('Si 300 mm (12")', 0.775),
)

TOOLTIP = (
    "Usual Si wafer thicknesses (SEMI M1, ±20-25 µm); 'thin' 100 mm: 500 µm, common for SiO2/Si device chips.\n"
    "Picking one sets H; any other value can be typed in the box. The oxide layer is negligible, but glue,\n"
    "carbon tape or a spacer under the sample adds to H. If the thickness is not known for sure, leave\n"
    "\"H is exact\" off: \"Fine tunings by ZPS/CPS\" then corrects H from the focus."
)


def preset_text(label: str, thickness: float) -> str:
    return f"{label}: {thickness * 1000:.0f} µm"


class WaferPresetCombo(QtWidgets.QComboBox):
    """Drop-down of wafer thicknesses tied to a height spin box (mm): picking a preset sets the box, and the
    combo shows the preset matching the box value, or "Custom"."""

    def __init__(self, box: QtWidgets.QDoubleSpinBox, parent=None):
        super().__init__(parent)
        self.box = box
        self.addItem(CUSTOM, None)
        for label, thickness in WAFER_PRESETS:
            self.addItem(preset_text(label, thickness), thickness)
        self.setToolTip(TOOLTIP)
        self.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.activated.connect(self._on_activated)
        box.valueChanged.connect(self._sync)
        self._sync(box.value())

    def _on_activated(self, index: int) -> None:
        thickness = self.itemData(index)
        if thickness is not None:
            self.box.setValue(float(thickness))
        self._sync(self.box.value())

    def _sync(self, value: float) -> None:
        index = 0
        for i in range(1, self.count()):
            if abs(float(self.itemData(i)) - value) < 5e-4:
                index = i
                break
        self.blockSignals(True)
        self.setCurrentIndex(index)
        self.blockSignals(False)
