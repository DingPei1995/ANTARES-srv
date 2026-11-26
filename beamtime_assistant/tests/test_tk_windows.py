"""The srv12 / srv11 windows of the Beamtime Assistant (Tk), end to end (needs a display: xvfb-run).

The digital twin is hidden from the windows but used here to make real data: a plate with its samples (saved as
the sample file "prepared on another computer") and a SPEM file for "Go to the cursor".
"""
import json
import os
import socket
import sys
import threading
import time

import pytest

tk = pytest.importorskip("tkinter")
if not os.environ.get("DISPLAY"):
    pytest.skip("no display (run under xvfb-run)", allow_module_level=True)

from beamtime_assistant.ui import tk_positions                                         # noqa: E402

if tk_positions.PYTHON_VERSION not in sys.path:
    sys.path.append(tk_positions.PYTHON_VERSION)


def located(a):
    e = a.exp
    for step in ("setup_demo", "start", "go_to_target", "spem_rough", "correct_and_go", "spem_fine"):
        e.run(step)
    return a


@pytest.fixture()
def gui(monkeypatch, tmp_path):
    import compat36
    compat36.boot()
    from ui import app as pc_app
    from widgets import tkutil
    dialogs = []

    def hook(kind, title, text, **kw):
        dialogs.append((kind, title, text))
        return kw["choices"][0] if kind == "choice" else True
    monkeypatch.setattr(tkutil, "DIALOG_HOOK", hook)
    monkeypatch.setattr("beamtime_assistant.ui.tk_samples.LAST_FILE", str(tmp_path / "last_file.txt"))
    monkeypatch.setattr("beamtime_assistant.ui.tk_main.LAST_FOLDER", str(tmp_path / "last_folder.txt"))
    root = pc_app.make_root()

    def step(n=10):
        for _ in range(n):
            root.update()
            time.sleep(0.02)
    yield {"root": root, "step": step, "dialogs": dialogs, "pc_app": pc_app}
    import gc
    from widgets import images
    images.clear()
    gc.collect()
    root.destroy()


def sample_file(a, tmp_path):
    """The plate of the twin as a QuickAlignment session file (what File > Save writes)."""
    from beamtime_assistant._vendor.quickalignment.core.session import Session
    path = str(tmp_path / "plate_prepared_elsewhere.json")
    Session(a.stage.session.layout).save(path)
    return path


def test_main_panel_samples_positions_and_viewer_request(gui, twin_l2, tmp_path):
    a = located(twin_l2)
    spem = a.data.latest("spem")
    path = sample_file(a, tmp_path)
    a.exp.session_loaded = False
    a.heights_exact = None
    from beamtime_assistant.ui.tk_main import MainPanel
    panel = MainPanel(gui["root"], a, confirm=False)
    gui["pc_app"]._start_pump(gui["root"], panel.chamber.ctx)
    gui["step"](5)
    assert "AI" not in "".join(panel.buttons) and "twin" not in "".join(panel.buttons)
    assert set(panel.buttons) == {"samples", "viewer", "chamber", "positions", "acquisition"}

    # Samples & devices: the file prepared elsewhere, Set SN by eye, done
    samples = panel.open_samples()
    assert samples.load(path)
    gui["step"](5)
    names = [s.name for s in samples.layout_model.samples]
    assert names and len(samples.table.get_children()) == len(names)
    h_before = samples.layout_model.samples[0].height
    sn = samples.sn_value() or 0.0
    from beamtime_assistant._vendor.quickalignment.core.stage import sn_from_height
    sn = sn_from_height(samples.config(), h_before + 0.05, samples.layout_model.plate)
    samples.check_sn.set("%.4f" % sn)
    assert samples.apply_height_check(name=names[0]) is not None
    assert abs(samples.layout_model.samples[0].height - (h_before + 0.05)) < 1e-4    # SN typed to 4 decimals
    assert samples.finish()                                   # hook: "Yes", heights accurate
    gui["step"](5)
    assert a.exp.session_loaded and a.heights_exact is True
    assert os.path.exists(os.path.join(a.work_path, "plate_session.json"))
    assert list(a.stage.target_names())

    # Targets & positions: First position, written into Motor positions
    r = panel.positions.first_position(known=True)
    gui["step"](20)
    assert r is not None and r["target_positions"]
    assert "motor" in panel.positions.result.get("1.0", "end")
    chamber = panel.chamber.ctx.windows.get("panel:chamber")
    assert chamber is not None
    from widgets.controls import SetEntry

    def walk(w):
        yield w
        for c in w.winfo_children():
            for x in walk(c):
                yield x
    filled = [e for e in walk(chamber) if isinstance(e, SetEntry) and e.text()]
    assert filled, "the next positions are in the set-point fields of Motor positions"

    # a request of ARPES viewer's "Go to the cursor" (the workbench protocol), answered in the window thread
    host, port, token = os.environ[tk_positions.ENV].split(":", 2)
    reply = {}

    def request():
        sock = socket.create_connection((host, int(port)), timeout=60)
        sock.sendall(json.dumps({"token": token, "action": "goto", "path": spem.path, "x": 150.0,
                                 "y": 150.0}).encode("utf-8") + b"\n")
        data = b""
        while b"\n" not in data:
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
        sock.close()
        reply.update(json.loads(data.split(b"\n", 1)[0].decode("utf-8")))
    thread = threading.Thread(target=request)
    thread.start()
    t = time.time()
    while thread.is_alive() and time.time() - t < 60:
        gui["step"](2)
    assert reply.get("ok"), reply
    assert "PIX" in reply["text"].upper() or "pix" in reply["text"]
    assert panel.positions.last["from"] == "SPEM"

    panel.close()
    gui["step"](3)
    assert panel.closed and tk_positions.ENV not in os.environ


def test_sample_file_errors_are_explained(gui, make_assistant, tmp_path):
    a = make_assistant(backend="manual")
    from beamtime_assistant.ui.tk_main import MainPanel
    panel = MainPanel(gui["root"], a, confirm=False)
    bad = tmp_path / "bad.json"
    bad.write_text("{\"samples\": [{\"name\": \"S1\", \"u\": \"x\"}]}")
    samples = panel.open_samples()
    assert not samples.load(str(bad))
    assert any("Prepare the samples on another computer" in d[2] for d in gui["dialogs"])
    assert not samples.finish()                              # nothing loaded: it says what to do
    panel.close()


def test_on_the_servers_tango_reading_only(tmp_path):
    """The Beamtime Assistant on srv12 / srv11: the beamline through Tango, read only, agent off; Motor positions
    from Tango unless --motors file; Data acquisition started reading only."""
    from beamtime_assistant import app
    s = app.server_settings(app.parse([]), str(tmp_path))
    assert s["backend"] == "tango" and s["tango"]["read_only"] and not s["tango"]["agent_control_enabled"]
    assert s["python_control"]["positions_from"] == "tango" and s["work_folder"] == app.WORK
    assert app.server_settings(app.parse(["--motors", "file"]))["python_control"]["positions_from"] == "file"
    from beamtime_assistant.ui import tk_main
    import inspect
    source = inspect.getsource(tk_main.MainPanel.open_acquisition)
    assert "--simulate" not in source and "ANTARES_OPERATE" in source
