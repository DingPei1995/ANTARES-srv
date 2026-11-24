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
