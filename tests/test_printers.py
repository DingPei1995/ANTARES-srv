"""tools/printer_check.py (the double-click tools/test_printers.sh, 2026-12-16): host names and addresses of the
printers masked (public report). python -m pytest tests"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, os.path.join(REPO, "tools", "archive"))             # once the test is done and archived

import printer_check                                                     # noqa: E402


def test_addresses_masked():
    line = "device for HP_B1: ipp://printsrv.synchrotron-soleil.fr:631/printers/HP_B1 socket://10.2.3.4:9100"
    out = printer_check.mask(line)
    assert "printsrv" not in out and "10.2.3.4" not in out and "pr***" in out and "HP_B1" in out
    assert printer_check.mask("ipp://localhost:631/printers/x") == "ipp://localhost:631/printers/x"


def test_printer_chosen_without_a_usable_default():
    names = ["antares-printer1"]
    assert printer_check.choose_printer(None, "", names)[0] == "antares-printer1"           # srv12 2026-12-16
    assert printer_check.choose_printer(None, "antares-printer1-helium", names)[0] == "antares-printer1"
    assert printer_check.choose_printer("antares-printer1", "", names) == ("antares-printer1", "asked")
    assert printer_check.choose_printer("x", "", names)[0] is None
    assert printer_check.choose_printer(None, "", ["a", "b"])[0] is None
