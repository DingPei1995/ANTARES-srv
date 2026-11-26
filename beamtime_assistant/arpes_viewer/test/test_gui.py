"""Every viewer and every tool this version keeps, driven end to end on
synthetic ANTARES files: open each kind, choose each Functions entry, run
the conversions. Needs tkinter and a display (skipped otherwise; on a
headless machine run under ``xvfb-run``)."""
import time

import numpy as np
import pytest

tk = pytest.importorskip("tkinter")

from test.fakes import write_deflector, write_spem, write_phd   # noqa: E402


@pytest.fixture()
def root():
    try:
        r = tk.Tk()
    except tk.TclError as exc:
        pytest.skip("no display: %s" % exc)
    r.withdraw()
    yield r
    try:
        r.destroy()
    except tk.TclError:
        pass


@pytest.fixture()
def app(root, monkeypatch):
    import ARPES_viewer
    from tkviewer import tkbase as T
    messages = []
    for name in ("info", "warning", "error"):
        monkeypatch.setattr(T, name, lambda parent, title, text, _n=name:
                            messages.append((_n, title, text)))
    monkeypatch.setattr(T, "ask_yes_no", lambda *a, **k: True)
    a = ARPES_viewer.App(root)
    a.messages = messages
    yield a
    assert not [m for m in messages if m[0] != "info"], messages
    for window in list(a.viewers):
        try:
            window.close()
        except Exception:                                   # noqa: BLE001
            pass


def pump(root, until=None, timeout=60.0):
    """Run the Tk loop until ``until()`` is true (or no job is running)."""
    from tkviewer import tkbase as T
    end = time.time() + timeout
    while time.time() < end:
        root.update()
        if (until() if until is not None else not T.busy()):
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting for the GUI")


def open_row(app, path, entry=None):
    app.add_files([path], background=False)
    key = next(k for k in app.order if k[0].endswith(path.split("/")[-1])
               and (entry is None or k[1] == entry))
    app.tree.selection_set(app.items[key]["iid"])
    app.root.update()
    return app.open_selected()


def function_labels(window):
    menu = window.functions_menu
    end = menu.index("end")
    return [menu.entrycget(i, "label") for i in range(end + 1)
            if menu.type(i) == "command"]


def test_the_tools_column_is_the_beamtime_assistants_without_the_four_left_out(app, tmp_path):
    import ARPES_viewer
    texts = [b.cget("text") for b in app.tool_buttons.values()]
    assert texts == ["Fermi edge fit...", "Fermi surface correction...", "k conversion (cut)...",
                     "Core-level check...", "k conversion (map)...", "Align Fermi levels (kz)...",
                     "kz conversion..."]
    for gone in ("BZ overlap...", "Remove detector grid...", "MDC fit (k-cut only)...", "EDC fit..."):
        assert gone not in texts
    assert set(ARPES_viewer.TOOLS) == set(app.tool_buttons)
    assert "srv12" in app.root.title()
    # nothing selected: every tool grey; a cut lights the cut tools, a map the map tools
    assert all(b.instate(["disabled"]) for b in app.tool_buttons.values())
    app.add_files([write_deflector(tmp_path / "cut.nxs", n_defl=1)], background=False)
    app.add_files([write_deflector(tmp_path / "map.nxs")], background=False)
    cut_key, map_key = app.order[-2], app.order[-1]
    lit = {}
    for key in (cut_key, map_key):
        app.tree.selection_set(app.items[key]["iid"])
        app.root.update()
        lit[key] = sorted(n for n, b in app.tool_buttons.items() if not b.instate(["disabled"]))
    assert lit[cut_key] == ["corelevel", "fermi", "fscorr", "kcut"]
    assert lit[map_key] == ["fermi", "fscorr", "kmap"]
    window = app.run_action("kmap")
    assert window is not None and window.winfo_exists()
    app.tree.selection_set(app.items[cut_key]["iid"])
    app.root.update()
    check = app.run_action("corelevel")
    check.elements_var.set("NbSCl")
    check.vars["ef"].set("0")
    check.scale_var.set("E - E_F (negative below E_F)")
    report = check.analyse()
    assert report is not None and "NbSCl" not in report.text()
    check.destroy()
    fit = app.run_action("fermi")
    assert fit is not None
    fit.close()
    assert app.memory_label.cget("text").startswith("Viewers open")


def test_a_cut(app, tmp_path):
    window = open_row(app, write_deflector(tmp_path / "cut.nxs", n_defl=1))
    labels = function_labels(window)
    assert "Fermi edge fit..." in labels
    assert "Convert to momentum (k)..." in labels
    for gone in ("MDC / EDC fit", "Stack plot", "Cut arithmetic", "De-grid",
                 "Process", "curvature"):
        assert not any(gone in label for label in labels)
    fit = window.open_fermi_fit()
    fit.run_fit()
    pump(app.root)
    fit.offset_energy_axis()
    shifted = app.items[app.order[-1]]["memory"]
    assert shifted.scan.labels["y"].startswith("E - E_F")
    # the shifted cut converts: the conversion adds E_F back by itself
    window2 = app.open_data(shifted)
    dialog = window2.open_cut_k_conversion()
    assert dialog.form.value("eoff") > 50
    result = dialog.convert()
    assert result is not None, app.messages
    assert result.scan.y.max() < 1.0            # still on E - E_F
    fs = window.open_fs_correction()
    fs.close()


def test_a_map_and_its_conversion(app, tmp_path):
    window = open_row(app, write_deflector(tmp_path / "map.nxs"))
    labels = function_labels(window)
    assert "Convert to momentum (k)..." in labels
    assert "Arbitrary cut..." in labels
    for gone in ("3D view", "Process the cube", "Slice series", "De-grid",
                 "Brillouin"):
        assert not any(gone in label for label in labels)
    slit = window.open_cut("slit")
    deflector = window.open_cut("deflector")
    assert any("Fermi edge fit" in label for label in function_labels(slit))
    slit.control.set_position(2.0)
    window.e_control.set_position(float(window.E[5]))
    dialog = window.open_k_conversion()
    assert dialog.form.value("nkx") == len(window.defl)
    assert dialog.form.value("nky") == len(window.slit)
    dialog.convert()
    pump(app.root)
    kmap = app.items[app.order[-1]]["memory"]
    assert kmap.kind == "k_map"
    kwin = app.open_data(kmap)
    assert "Convert to momentum (k)..." not in function_labels(kwin)
    window.panel.vmin_var.set("1")
    window.panel.vmax_var.set("50")
    frozen = window.pop_out_slice()
    assert frozen.panel.vmax_var.get() == "50"
    deflector.close()


def test_a_kz_map(app, tmp_path):
    window = open_row(app, write_phd(tmp_path / "phd.nxs",
                                     [60.0, 62.0, 64.0, 66.0, 68.0, 70.0]), "Phd_*")
    assert window.data.kind == "kz_map"
    labels = function_labels(window)
    assert "Align Fermi levels (kz map)..." in labels
    assert any(label.startswith("Convert to momentum (kz") for label in labels)
    align = window.open_kz_processing()
    align.run()
    pump(app.root)
    assert align.result is not None
    conv = window.open_kz_conversion()
    assert conv.lattice().gamma == 120.0          # #194 is hexagonal
    assert not conv.complaints, conv.complaints
    conv.form.set("sg", 225)
    conv.lattice_changed()
    assert conv.lattice().c == conv.lattice().a   # cubic
    assert not conv.complaints, conv.complaints
    conv.convert()
    pump(app.root)
    converted = app.items[app.order[-1]]["memory"]
    assert converted.kind == "kz_map_k"


def test_a_spatial_scan(app, tmp_path):
    window = open_row(app, write_spem(tmp_path / "spem.nxs"))
    assert window.swap_var.get()
    window.spatial.set_box((-0.1, 0.1, 0.0, 0.2))
    window.integrate_spatial_box()
    window.frame.set_box((-1.0, 1.0, 10.0, 12.0))
    window.integrate_frame_box()
    pump(app.root)
    window.reset_map()


def test_an_edc_goes_to_the_list_and_opens(app, tmp_path):
    window = open_row(app, write_deflector(tmp_path / "cut.nxs", n_defl=1))
    panel = window.panel
    panel.set_cursor(0.0, float(np.mean(panel.y)))
    data = window.curve_to_list({"x": panel.y, "y": panel.values[15],
                                 "x_label": "Energy (eV)", "half_width": 0,
                                 "position": 0.0, "n_summed": 1})
    curves = app.open_data(data)
    curves.redraw()
