import json

from beamtime_assistant import settings


def test_defaults_and_file_use_the_standard_number_format(tmp_path):
    p = tmp_path / "s.json"
    settings.save_defaults(p)
    text = p.read_text(encoding="utf-8")
    assert "0.35" in text and "0,35" not in text
    st = settings.load(p, {"data_folder": str(tmp_path)})
    assert st["criteria"]["min_match_score"] == 0.35


def test_shipped_settings_load():
    st = settings.load()
    assert st["backend"] in ("twin", "tango", "manual") and st["autonomy"] in ("L0", "L1", "L2")
    assert st["tango"]["read_only"] is True and st["tango"]["agent_control_enabled"] is False


def test_bad_values_refused(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        settings.load(overrides={"autonomy": "L9"})


def test_qt_uses_the_c_locale():
    from beamtime_assistant.ui._qt import QtCore
    assert QtCore.QLocale().decimalPoint() == "."
    assert QtCore.QLocale().toString(1234.5) == "1234.5"


def test_json_results_never_use_a_comma(twin_l2):
    out = json.dumps(twin_l2.status(), default=str)
    assert "," not in "".join(c for c in out.split('"') if c.replace(".", "").replace("-", "").isdigit())


def test_dialogs_put_yes_on_the_left():
    """On Linux desktops (GNOME / KDE) Qt puts No first: every window of the assistant puts Yes on the left."""
    from beamtime_assistant.ui._qt import QtWidgets, application

    class Gnome(QtWidgets.QProxyStyle):
        def styleHint(self, hint, option=None, widget=None, data=None):
            if hint == QtWidgets.QStyle.SH_DialogButtonLayout:
                return QtWidgets.QDialogButtonBox.GnomeLayout
            return super().styleHint(hint, option, widget, data)

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    old = app.style().objectName()
    try:
        app.setStyle(Gnome())
        assert application() is app
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, "t", "x",
                                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        box.setDefaultButton(QtWidgets.QMessageBox.No)
        box.show()
        app.processEvents()
        yes, no = box.button(QtWidgets.QMessageBox.Yes), box.button(QtWidgets.QMessageBox.No)
        assert yes.x() < no.x() and box.defaultButton() is no
        box.close()
    finally:
        app.setStyle(old or "fusion")
