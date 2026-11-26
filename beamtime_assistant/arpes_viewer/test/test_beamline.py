"""The Beamtime Assistant's buttons (tkviewer/beamline.py) against a fake main panel."""
import json
import socket
import threading

import pytest

tk = pytest.importorskip("tkinter")

from test.fakes import write_deflector, write_spem   # noqa: E402
from test.test_gui import app, open_row, pump, root  # noqa: E402,F401


@pytest.fixture()
def workbench(monkeypatch):
    """A fake main panel: answers every request with its action and fields."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(4)
    requests = []

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            data = b""
            while b"\n" not in data:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
            request = json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
            requests.append(request)
            conn.sendall(json.dumps({"ok": True, "summary": "answered", "text": "motor new\nPIX 150"}).encode() + b"\n")
            conn.close()
    threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setenv("BTA_WORKBENCH", "127.0.0.1:%d:secret" % server.getsockname()[1])
    from tkviewer import beamline, viewers
    saved = {cls: cls.__init__ for cls in (viewers.SpatialScanWindow, viewers.ContourWindow)}
    beamline.install()
    yield requests
    for cls, init in saved.items():
        cls.__init__ = init
        cls._beamline_installed = False
    server.close()


def test_spem_window_go_to_the_cursor(app, workbench, tmp_path):
    window = open_row(app, str(write_spem(tmp_path / "spem.nxs")))
    pump(app.root)
    texts = [b.cget("text") for b in window.beamline_buttons]   # tkviewer/tktext.py may write arrows in ASCII
    assert len(texts) == 1 and texts[0].startswith("Go to the cursor")
    window.spatial.cursor = (1.5, 2.5)
    from tkviewer import beamline
    reply = beamline.goto_cursor(window)
    assert reply["ok"] and workbench[-1]["action"] == "goto" and workbench[-1]["token"] == "secret"
    assert (workbench[-1]["x"], workbench[-1]["y"]) == (1.5, 2.5)
    assert workbench[-1]["path"].endswith("spem.nxs")


def test_map_window_line_and_axis(app, workbench, tmp_path):
    window = open_row(app, str(write_deflector(tmp_path / "map.nxs")))
    pump(app.root)
    texts = [b.cget("text") for b in window.beamline_buttons]
    assert texts[0].startswith("Line") and "SRn" in texts[0] and texts[1].endswith("lens axis")
    window.panel.cursor = (0.5, -1.0)
    from tkviewer import beamline
    assert beamline.cursor_to_axis(window)["ok"]
    assert workbench[-1]["action"] == "axis" and workbench[-1]["cursor"] == [0.5, -1.0]
    dialog = beamline.LineDialog(window)
    dialog.vars["angle"].set("30")
    dialog.across.set(True)
    dialog.send()
    assert workbench[-1]["action"] == "direction" and workbench[-1]["across"] is True
    assert workbench[-1]["p1"] == [0.5, -1.0]


def test_no_buttons_without_the_main_panel(app, tmp_path, monkeypatch):
    monkeypatch.delenv("BTA_WORKBENCH", raising=False)
    window = open_row(app, str(write_spem(tmp_path / "spem.nxs")))
    pump(app.root)
    assert not getattr(window, "beamline_buttons", None)
