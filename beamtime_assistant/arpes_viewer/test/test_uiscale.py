"""The magnification for a remote display (tkviewer/uiscale.py, the same file as python_version's)."""
import os

import pytest

from tkviewer import uiscale

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_two_copies_are_the_same():
    with open(os.path.join(ROOT, "tkviewer", "uiscale.py"), encoding="utf-8") as a, \
            open(os.path.join(ROOT, "..", "..", "python_version", "widgets", "uiscale.py"), encoding="utf-8") as b:
        assert a.read() == b.read()


@pytest.mark.parametrize("text, expected", [("1.5", 1.5), ("150", 1.5), ("150%", 1.5), ("1,25", 1.25),
                                            ("", 1.0), ("big", 1.0), ("9", 4.0), ("0.1", 0.5)])
def test_the_factor(monkeypatch, text, expected):
    monkeypatch.setitem(uiscale._state, "factor", None)
    monkeypatch.setenv("ANTARES_UI_SCALE", text)
    monkeypatch.setattr(uiscale, "FILE", "/nonexistent")
    assert uiscale.factor() == pytest.approx(expected)


def test_sizes_are_magnified(monkeypatch):
    monkeypatch.setitem(uiscale._state, "factor", 1.5)
    assert uiscale._scaled_geometry("960x760") == "1440x1140"
    assert uiscale._scaled_geometry("600x400+10+20") == "900x600+10+20"
    assert uiscale._scaled_geometry("+10+20") == "+10+20"
    assert uiscale.dpi(90) == pytest.approx(135)
