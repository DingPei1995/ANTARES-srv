"""The Beamtime Assistant's main panel on srv12 / srv11 (Tk). Upstream: ui/main_panel.py.

    Data folder  [..........................................] [Browse...]

    [Samples & devices]  [ARPES viewer]  [Motor positions]  [Targets & positions]  [Data acquisition]

* Samples & devices: the plate from a sample file prepared on another computer (ui/tk_samples.py), Set SN by eye,
  "Samples and devices done";
* ARPES viewer: the ARPES viewer of this repository (beamtime_assistant/arpes_viewer), a program of its own, with
  the Beamtime Assistant's buttons in its SPEM and map windows (Go to the cursor, Line -> SRn, Cursor -> lens axis);
* Motor positions: Python Control's Main Chamber Positions (python_version), read only (ui/tk_positions.py);
* Targets & positions: the target, First position..., the answers to ARPES viewer's buttons;
* Data acquisition: Python Control's Data acquisition program (python_version), its own process: on Tango read
  only when TANGO_HOST is defined, else the simulated devices.

Not shown until a local AI can be reached: the AI assistant (agent window, approvals) and the digital twin.

Closing the main panel closes everything opened from it (ARPES viewer included). It sends nothing to the beamline.
"""
import os
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog

from .tk_positions import PYTHON_VERSION, Chamber, PositionsWindow, WorkbenchServer

REPO = os.path.dirname(PYTHON_VERSION)
ARPES_VIEWER = os.path.join(REPO, "beamtime_assistant", "arpes_viewer", "ARPES_viewer.py")
TITLE = "ANTARES Beamtime Assistant \u2014 main panel"
LAST_FOLDER = os.path.join(os.path.expanduser("~"), ".antares_beamtime_assistant", "last_data_folder.txt")
CLOSE_TEXT = ("Closing the main panel closes everything opened from it: Samples & devices, ARPES viewer (datasets "
              "computed there and not saved are lost), Motor positions and Targets & positions.\n\n"
              "It sends nothing to the beamline.\n\nClose the main panel?")
CARDS = [
    ("samples", "Samples & devices", "The plate, its samples and devices from a sample file prepared on another "
     "computer (QuickAlignment, File > Save); Set SN by eye; then 'Samples and devices done'."),
    ("viewer", "ARPES viewer", "A program of its own, started in the data folder, with the Beamtime Assistant's "
     "buttons in its SPEM and map windows: Go to the cursor, Line \u2192 SRn, Cursor \u2192 lens axis."),
    ("chamber", "Motor positions", "Python Control's Main Chamber Positions, read only: the experiment info of the "
     "file looked at, or the beamline (--motors tango). Undulator and Beamline optics beside its title."),
    ("positions", "Targets & positions", "The target, First position\u2026, and the next positions asked from "
     "ARPES viewer's windows; also written into the set-point fields of Motor positions."),
    ("acquisition", "Data acquisition", "Python Control's Data acquisition program, its own windows: on the "
     "beamline read only (dry runs and readings), else the simulated devices."),
]


def remembered_folder():
    try:
        with open(LAST_FOLDER, "r", encoding="utf-8") as fh:
            path = fh.read().strip()
        return path if os.path.isdir(path) else ""
    except OSError:
        return ""


def remember_folder(path):
    try:
        os.makedirs(os.path.dirname(LAST_FOLDER), exist_ok=True)
        with open(LAST_FOLDER, "w", encoding="utf-8") as fh:
            fh.write(path)
    except OSError:
        pass


class MainPanel(tk.Toplevel):
    def __init__(self, root, assistant, confirm=True):
        tk.Toplevel.__init__(self, root)
        from widgets import style, tkutil
        self.root, self.a, self.confirm = root, assistant, confirm
        self.tkutil = tkutil
        self.title(TITLE)
        self.configure(background=style.BG)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.closed = False
        self.samples = None
        self.viewer = None                                   # the ARPES viewer process
        self.chamber = Chamber(assistant, root)
        self.positions = PositionsWindow(root, assistant, self.chamber)
        self.positions.withdraw()
        self.server = WorkbenchServer(self.positions.handle, self.chamber.ctx.post)
        self.acquisition = None

        head = tk.Frame(self, background="#ffffff", padx=14, pady=8)
        head.pack(fill="x")
        tkutil.label(head, "ANTARES Beamtime Assistant", "appTitle", background="#ffffff").pack(side="left")
        mode = tk.Label(head, text="READ-ONLY", font=style.font("smallBold"), padx=8)
        style.pill(mode, ("#15803d", "#ffffff", "#15803d"))
        tkutil.tip(mode, "Nothing is sent to the beamline from this program: Motor positions is read only, the next "
                   "positions are numbers to set by hand.")
        mode.pack(side="right")
        body = tk.Frame(self, background=style.BG, padx=18, pady=12)
        body.pack(fill="both", expand=True)
        row = tk.Frame(body, background=style.BG)
        row.pack(fill="x")
        tkutil.label(row, "Data folder", "bold").pack(side="left")
        self.folder = tk.StringVar(value=assistant.data.path)
        entry = tk.Entry(row, textvariable=self.folder, font=style.font("mono"))
        entry.pack(side="left", fill="x", expand=True, padx=6)
        entry.bind("<Return>", lambda _e: self.set_data_folder(self.folder.get()))
        tkutil.button(row, "Browse\u2026", self._browse).pack(side="left")
        tkutil.label(body, "The folder where the beamtime's data files appear (set once for the whole beamtime). "
                     "ARPES viewer starts there; the assistant reads the files from there.", "muted",
                     wraplength=1200).pack(anchor="w", pady=(2, 10))
        tkutil.label(body, "Panels", "section").pack(anchor="w", pady=(0, 6))
        cards = tk.Frame(body, background=style.BG)
        cards.pack(fill="x")
        from widgets.tkutil import button
        self.buttons, self.facts = {}, {}
        for index, (key, title, text) in enumerate(CARDS):
            card = tk.Frame(cards, background=style.CARD, highlightbackground=style.BORDER, highlightthickness=1,
                            width=330, height=160)
            card.pack_propagate(False)
            card.grid(row=index // 3, column=index % 3, padx=(0, 12), pady=(0, 12), sticky="nw")
            inner = tk.Frame(card, background=style.CARD, padx=14, pady=10)
            inner.pack(fill="both", expand=True)
            tkutil.label(inner, title, "section").pack(anchor="w")
            foot = tk.Frame(inner, background=style.CARD)
            foot.pack(side="bottom", fill="x")
            self.facts[key] = tkutil.label(foot, "", "device")
            self.facts[key].pack(side="left")
            self.buttons[key] = button(foot, "Open", lambda k=key: self.open_card(k), "command")
            self.buttons[key].pack(side="right")
            tkutil.label(inner, text, "muted", wraplength=296).pack(anchor="w", fill="x")
        tkutil.label(body, "The AI assistant and the digital twin are not shown here until a local AI can be reached "
                     "from this computer.", "muted").pack(anchor="w", pady=(8, 0))
        self.status = tkutil.StatusBar(self)
        self.status.pack(side="bottom", fill="x")
        self.geometry("1100x560")
        self._facts()

    # ---- data folder -------------------------------------------------------------
    def _browse(self):
        path = filedialog.askdirectory(parent=self, title="Data folder", initialdir=self.a.data.path)
        if path:
            self.set_data_folder(path)

    def set_data_folder(self, path):
        path = os.path.abspath(os.path.expanduser(path.strip())) if path.strip() else ""
        if not path or not os.path.isdir(path):
            self.tkutil.warning(self, "Data folder", "%s is not a folder." % (path or "(empty)"))
            self.folder.set(self.a.data.path)
            return False
        self.a.data.set(path)
        self.a.settings["data_folder"] = path
        self.folder.set(self.a.data.path)
        remember_folder(self.a.data.path)
        self.a.journal.add("data_folder", path=self.a.data.path, by="person")
        self.say("Data folder: %s" % self.a.data.path)
        return True

    def say(self, text):
        self.status.showMessage(text, 15000)

    def _facts(self):
        if self.closed:
            return
        samples = [s.name for s in self.a.stage.session.layout.samples] if getattr(
            self.a.exp, "session_loaded", False) else []
        self.facts["samples"].configure(text="%d sample(s) loaded" % len(samples) if samples else "no sample file yet")
        self.facts["viewer"].configure(text="running" if self.viewer_running() else "not started")
        self.facts["chamber"].configure(text="source: %s" % self.chamber.source)
        self.facts["positions"].configure(text="%d target(s)" % len(self.a.stage.target_names()) if samples else
                                          "load the samples first")
        self.facts["acquisition"].configure(text=self.acquisition_mode())
        self.after(2000, self._facts)

    # ---- the cards ------------------------------------------------------------------
    def open_card(self, key):
        return getattr(self, "open_" + key)()

    def open_samples(self):
        from .tk_samples import SamplesWindow
        if self.samples is not None and not self.samples.closed:
            self.samples.deiconify()
            self.samples.lift()
            return self.samples
        self.samples = SamplesWindow(self.root, self.a, on_done=self._samples_done,
                                     optic=self.a.settings.get("optic"))
        return self.samples

    def _samples_done(self):
        self.chamber.set_optic(self.a.beamline.optic_axis if hasattr(self.a.beamline, "optic_axis") else "CAP S")
        self.positions.refresh_targets()
        self.say("Samples and devices done: %s. Next: Targets & positions, First position\u2026"
                 % ", ".join(self.a.stage.target_names()))
        self.open_positions()

    def viewer_running(self):
        return self.viewer is not None and self.viewer.poll() is None

    def open_viewer(self):
        if self.viewer_running():
            self.say("ARPES viewer is running (its own program).")
            return self.viewer
        args = [sys.executable, ARPES_VIEWER, "--folder", self.a.data.path]
        try:
            self.viewer = subprocess.Popen(args, cwd=os.path.dirname(ARPES_VIEWER), env=dict(os.environ),
                                           stdin=subprocess.DEVNULL)
        except OSError as exc:
            self.tkutil.warning(self, "ARPES viewer", "Could not start %s:\n%s" % (ARPES_VIEWER, exc))
            return None
        self.say("ARPES viewer started in %s, with the Beamtime Assistant's buttons." % self.a.data.path)
        return self.viewer

    def open_chamber(self):
        return self.chamber.show()

    def open_positions(self):
        self.positions.refresh_targets()
        self.positions.deiconify()
        self.positions.lift()
        return self.positions

    def acquisition_mode(self):
        return "beamline, read only" if os.environ.get("TANGO_HOST") else "simulated devices"

    def open_acquisition(self):
        script = "Data_Acquisition_Tango_ReadOnly.pyw" if os.environ.get("TANGO_HOST") else "Data_Acquisition.pyw"
        args = [sys.executable, os.path.join(PYTHON_VERSION, script)]
        if not os.environ.get("TANGO_HOST"):
            args.append("--simulate")
        try:
            self.acquisition = subprocess.Popen(args, cwd=PYTHON_VERSION, stdin=subprocess.DEVNULL,
                                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            self.tkutil.warning(self, "Data acquisition", "Could not start it:\n%s" % exc)
            return None
        self.say("Data acquisition started (%s): a program of its own." % self.acquisition_mode())
        return self.acquisition

    # ---- closing ------------------------------------------------------------------------
    def close(self):
        if self.closed:
            return True
        if self.confirm and not self.tkutil.ask_yes_no(self, "Close", CLOSE_TEXT):
            return False
        self.closed = True
        if self.samples is not None and not self.samples.closed:
            self.samples.close()
        if self.viewer_running():
            self.viewer.terminate()
        self.server.close()
        self.chamber.close_all()
        try:
            self.positions.destroy()
        except tk.TclError:
            pass
        self.a.journal.add("closed")
        try:
            self.destroy()
        except tk.TclError:
            pass
        self.root.quit()
        return True
