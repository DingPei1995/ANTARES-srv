"""The buttons under the list (Combine, Truncate, Compress, Self-normalise) and the Datasets box (Log format,
Auto Exp. log, Session log), driven end to end on synthetic ANTARES files (xvfb-run on a headless machine)."""
import os

import numpy as np
import pytest

tk = pytest.importorskip("tkinter")

from test.fakes import write_deflector                                   # noqa: E402
from test.test_gui import app, pump, root                                # noqa: E402,F401


def add_and_select(app, paths):
    app.add_files([str(p) for p in paths], background=False)
    keys = [k for k in app.order if any(k[0].endswith(os.path.basename(str(p))) for p in paths)]
    app.tree.selection_set([app.items[k]["iid"] for k in keys])
    app.root.update()
    return keys


def last(app):
    return app.items[app.order[-1]]["memory"]


def test_the_buttons_are_there_and_lit_for_what_they_take(app, tmp_path):
    texts = [b.cget("text") for b in app.list_buttons.values()]
    for text in ("Combine...", "Truncate...", "Compress...", "Self-normalise...", "Rename", "Save", "Remove"):
        assert text in texts
    assert [b.cget("text") for b in app.dataset_buttons.values()] == [
        "Experiment info", "Log format...", "Auto Exp. log", "Session log..."]
    add_and_select(app, [write_deflector(tmp_path / "one.nxs", n_defl=1)])
    assert app.list_buttons["combine"].instate(["disabled"])          # one row: nothing to combine
    assert not app.list_buttons["truncate"].instate(["disabled"])


def test_truncate_compress_normalise(app, tmp_path):
    paths = [write_deflector(tmp_path / "a.nxs", n_defl=1), write_deflector(tmp_path / "b.nxs", n_defl=1)]
    keys = add_and_select(app, paths)

    def reselect():
        app.tree.selection_set([app.items[k]["iid"] for k in keys])
        app.root.update()
    dialog = app.run_action("truncate")
    dialog.trunc_vars[0][0].set("-5")
    dialog.trunc_vars[0][1].set("5")
    created = dialog.apply()
    assert len(created) == 2 and created[0].source_label.endswith("[crop]")
    assert created[0].scan.x.min() >= -5 and created[0].scan.x.max() <= 5
    dialog.destroy()

    reselect()
    dialog = app.run_action("compress")
    dialog.factors[1].set("2")
    created = dialog.apply()
    assert np.asarray(created[0].scan.value).shape[1] == 20             # 41 energies, in pairs
    dialog.destroy()

    reselect()
    dialog = app.run_action("normalise")
    created = dialog.apply()                                            # each EDC by its own total
    edc_sums = np.nansum(np.asarray(created[0].scan.value), axis=1)
    np.testing.assert_allclose(edc_sums[np.isfinite(edc_sums) & (edc_sums > 0)], 1.0, rtol=1e-6)
    dialog.destroy()
    assert sum(1 for k in app.order if app.items[k].get("memory") is not None) == 6


def test_combine_stack_join_and_sum(app, tmp_path):
    paths = [write_deflector(tmp_path / ("cut%d.nxs" % i), n_defl=1) for i in range(3)]
    add_and_select(app, paths)
    dialog = app.run_action("combine")
    assert dialog.mode.get() == "stack"
    dialog.vars["start"].set("10")
    dialog.vars["step"].set("5")
    dialog.show()
    dialog.reverse()
    stacked = dialog.combine()
    assert stacked is not None and stacked.kind in ("map", "kz_map")
    np.testing.assert_allclose(stacked.scan.x, [10, 15, 20])
    assert last(app) is stacked

    maps = [write_deflector(tmp_path / ("m%d.nxs" % i), n_defl=5) for i in range(2)]
    add_and_select(app, maps)
    dialog = app.run_action("combine")
    assert dialog.mode.get() == "join"
    dialog.show()
    plan = dialog.join_plan()
    if isinstance(plan, dict):                       # two identical pieces: averaged where they overlap
        joined = dialog.combine()
        assert joined is not None
    else:
        dialog.destroy()

    add_and_select(app, paths)
    dialog = app.run_action("combine")
    dialog.mode.set("sum")
    dialog._mode_changed()
    window = dialog.combine()
    assert window is not None and not window.plan_problem
    window.compare(background=False)
    assert window.diagnosis is not None
    summed = window.sum_to_list()
    assert summed is not None and last(app) is summed
    window.destroy()


def test_experiment_log_and_session_log(app, tmp_path, monkeypatch):
    from arpes_viewer.tools.output import explog as EL
    keys = add_and_select(app, [write_deflector(tmp_path / "logged.nxs", n_defl=1)])
    folder = tmp_path / "logs"
    folder.mkdir()
    windows = []

    def no_wait(self):
        windows.append(self)
        self.folder_var.set(str(folder))
        self.name_var.set("beamtime.csv")
        self._sync_to_file()
        assert self.template.columns and self.table.get_children()
        assert any(self.field_ids.values())
        self.accept()
    from tkviewer import explog as tk_explog
    monkeypatch.setattr(tk_explog.ExpLogFormatWindow, "wait_window", no_wait)
    written = app.run_action("explog")             # not set up yet: the format window first, then the record
    assert written == 1
    assert EL.load_settings().configured
    text = (folder / "beamtime.csv").read_text(encoding="utf-8-sig")
    assert "\nlogged," in text and len(text.strip().splitlines()) == 2
    assert app.record_exp_log(keys) == 0           # already in the log: skipped
    window = app.run_action("log")
    assert "ADD" in window.text.get("1.0", "end") if hasattr(window, "text") else window is not None
