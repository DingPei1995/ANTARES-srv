# -*- coding: utf-8 -*-
"""
The windows (srv12 version: Tk Toplevels; the Tk root stays hidden).

Header        title bar content shared by every window: title, data source, the
              read-only switch and, at the right, the two emergency buttons
              STOP ALL MOTORS and CLOSE FRONT END.
BaseWindow    a window that owns child windows: closing it closes its children,
              stops the readings of its page and frees its widgets.
MainPanel     the launcher: beamline map and one push button per panel.
PanelWindow   one panel (Vacuum, Source...) or a window opened from a panel
              (a vacuum chamber, M1 temperature...). One page, no menu.

Reading: a page reads only while its window is open. Closing a window
unsubscribes its widgets from the poller; a minute later the Tango
connections that nobody uses any more are released (tango_access/poller.py).
"""
import logging
import os
import subprocess
import sys
import tkinter as tk

from config import layout as layout_config
from runtime import emergency
from tango_access.gateway import ReadOnlyError
from widgets import style, tkutil
from widgets.base import Scope

log = logging.getLogger("antares.ui")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLOSE_TEXT = ("Closing only stops the display. It sends nothing to the beamline: "
              "every device stays in its current state.")


def panel_card(parent, title, description, facts="", button_text="Open", width=330, height=150):
    """A card of the main panel: title, what it is, a line of facts and its Open button.
    Returns (card, button)."""
    card = tk.Frame(parent, background=style.CARD, highlightbackground=style.BORDER, highlightthickness=1,
                    width=width, height=height)
    card.pack_propagate(False)
    inner = tk.Frame(card, background=style.CARD, padx=14, pady=10)
    inner.pack(fill="both", expand=True)
    tkutil.label(inner, title, "section").pack(anchor="w")
    row = tk.Frame(inner, background=style.CARD)
    row.pack(side="bottom", fill="x")
    tkutil.label(row, facts, "device").pack(side="left")
    button = tkutil.button(row, button_text, None, "command")
    button.pack(side="right")
    tkutil.label(inner, description, "muted", wraplength=width - 34).pack(anchor="w", fill="x")
    return card, button


class Header(tk.Frame):
    def __init__(self, parent, ctx, title, window, emergency_buttons=True):
        tk.Frame.__init__(self, parent, background="#ffffff", padx=14, pady=6, highlightthickness=0)
        self.ctx, self.window_ = ctx, window
        self.title = tkutil.label(self, title, "appTitle", background="#ffffff")
        self.title.pack(side="left")
        self.beside = tk.Frame(self, background="#ffffff")
        self.beside.pack(side="left", padx=10)
        backend = ctx.gateway.backend
        simulated = backend.name == "simulation"
        self.stop_all = tkutil.button(self, "STOP ALL MOTORS",
                                      lambda: ctx.emergency_click(emergency.STOP_MOTORS, window), "emergencyStop")
        self.front_end = tkutil.button(self, "CLOSE FRONT END",
                                       lambda: ctx.emergency_click(emergency.FRONT_END, window), "emergencyFrontEnd")
        if emergency_buttons:                         # hidden in windows where no motor can move (Trend...)
            self.front_end.pack(side="right", padx=(6, 0))
            self.stop_all.pack(side="right", padx=(6, 0))
        self.lock_var = tk.BooleanVar(value=ctx.gateway.read_only)
        self.lock = tk.Checkbutton(self, text="Read-only", variable=self.lock_var, command=self._toggle,
                                   background="#ffffff", activebackground="#ffffff", highlightthickness=0)
        self.lock.pack(side="right", padx=(8, 8))
        tkutil.set_enabled(self.lock, ctx.gateway.allow_unlock)
        if not ctx.gateway.allow_unlock:
            tkutil.tip(self.lock, "Locked by config/settings.json (allow_unlock_in_ui = false)")
        self.mode = tk.Label(self, text="", font=style.font("smallBold"), padx=8)
        self.mode.pack(side="right", padx=4)
        source = tk.Label(self, text="SIMULATION" if simulated else "Tango: %s" % backend.host,
                          font=style.font("smallBold"), padx=8)
        style.pill(source, ("#fff7ed", "#9a3412", "#fdba74") if simulated else ("#eff6ff", "#1e40af", "#bfdbfe"))
        tkutil.tip(source, "Values are fake" if simulated else "Tango database")
        source.pack(side="right", padx=4)
        ctx.gateway.on_read_only_changed(self._show_threadsafe)
        self._show(ctx.gateway.read_only)

    def add_beside_title(self, factory):
        """A widget right after the title (e.g. the stage drawing of Main Chamber Positions).
        factory(parent) -> widget."""
        widget = factory(self.beside)
        widget.pack(side="left")
        return widget

    def _show_threadsafe(self, read_only):
        self.ctx.post(self._show, read_only)

    def _show(self, read_only):
        try:
            self.lock_var.set(read_only)
            self.mode.configure(text="READ-ONLY" if read_only else "CONTROL ENABLED")
            tkutil.tip(self.mode, "Nothing can be sent to the beamline" if read_only else "Buttons act on the beamline")
            style.pill(self.mode, ("#15803d", "#ffffff", "#15803d") if read_only else ("#b91c1c", "#ffffff", "#b91c1c"))
            note = "\nREAD-ONLY MODE: nothing is sent while read-only is on." if read_only else ""
            n = len(self.ctx.emergency.targets(emergency.STOP_MOTORS))
            tkutil.tip(self.stop_all, "Stops every motor group at once (%d stop commands, config/emergency.json)."
                       "\n%s. Priority over everything except CLOSE FRONT END.%s" % (
                           n, self._ask(emergency.STOP_MOTORS), note))
            fe = self.ctx.emergency.targets(emergency.FRONT_END)[0]
            tkutil.tip(self.front_end, "Closes the front end: %s / %s.\n%s. Highest priority.%s" % (
                fe["device"], fe["command"], self._ask(emergency.FRONT_END), note))
        except tk.TclError:
            self.ctx.gateway.off_read_only_changed(self._show_threadsafe)

    def _ask(self, kind):
        return "Asks once before sending" if self.ctx.emergency.needs_confirmation(kind) else "No confirmation"

    def release(self):
        self.ctx.gateway.off_read_only_changed(self._show_threadsafe)

    def _toggle(self):
        checked = bool(self.lock_var.get())
        if not checked:
            target = "simulated devices" if self.ctx.gateway.backend.name == "simulation" else "REAL beamline"
            if not tkutil.ask_yes_no(self, "Enable control", "Turn read-only mode OFF?\n\nCommands, set-points and "
                                     "scans will act on the %s." % target):
                self.lock_var.set(True)
                return
        try:
            self.ctx.gateway.set_read_only(checked)
        except ReadOnlyError as exc:
            tkutil.info(self, "Read-only mode", str(exc))
            self.lock_var.set(True)
        self._show(self.ctx.gateway.read_only)


def confirm_close(window, ctx, what):
    """Ask before closing. Returns True when the window may close."""
    if not ctx.settings.get("confirm_on_close", True):
        return True
    text = "Close %s?\n\n%s" % (what, CLOSE_TEXT)
    if ctx.presets.is_busy():
        text += ("\n\nA one-key position is running. Closing stops the list of moves; the axis that is "
                 "moving finishes its move.")
    if ctx.scans is not None and ctx.scans.is_busy():
        text += ("\n\nA scan is running. Closing stops the scan loop; axes stay where they are "
                 "and the analyser is asked to stop.")
    return tkutil.ask_yes_no(window, "Close", text)


class BaseWindow(tk.Toplevel):
    """A window with the common header, one page, and child windows that close with it."""

    def __init__(self, ctx, title, key=None, parent_window=None, standalone=False, emergency=True, scroll=True):
        tk.Toplevel.__init__(self, ctx.root, background=style.BG)
        self.ctx, self.key, self.parent_window, self.standalone = ctx, key, parent_window, standalone
        self.child_windows, self.page, self.force_close, self.closed = [], None, False, False
        self.title("ANTARES - %s" % title)
        self.header = Header(self, ctx, title, self, emergency)
        self.header.pack(side="top", fill="x")
        tk.Frame(self, background=style.BORDER, height=1).pack(side="top", fill="x")
        self.status_bar = tkutil.StatusBar(self)
        self.status_bar.pack(side="bottom", fill="x")
        if scroll:
            self.scroll = tkutil.ScrollFrame(self)
            self.scroll.pack(side="top", fill="both", expand=True)
            self.holder = self.scroll.body
        else:
            self.scroll = None
            self.holder = tk.Frame(self, background=style.BG)
            self.holder.pack(side="top", fill="both", expand=True)
        self.protocol("WM_DELETE_WINDOW", self.close)
        if parent_window is not None:
            parent_window.child_windows.append(self)

    def statusBar(self):                        # the Qt name: Scope.status() and the pages call it
        return self.status_bar

    def set_page(self, page, width=None, height=None):
        self.page = page
        page.pack(fill="both", expand=True)
        self.update_idletasks()
        w = width or min(page.winfo_reqwidth() + 40, 1560)
        h = height or page.winfo_reqheight() + self.header.winfo_reqheight() + 60
        w, h = min(w, self.winfo_screenwidth() - 60), min(h, self.winfo_screenheight() - 80)
        self.geometry("%dx%d" % (max(w, 760), max(h, 300)))
        self.ctx.poller.refresh_now()

    # ---- used by the pages ------------------------------------------------
    def open_child(self, key, factory, unique=True):
        """Open (or raise) a child window. factory(parent_window) -> BaseWindow."""
        return self.ctx.open_window(key, factory, self, unique)

    def open_valve(self, equipment):
        from .vacuum import ValveDialog
        dialog = ValveDialog(equipment, self.ctx, self)
        self._last_valve_dialog = dialog
        return dialog

    def open_chamber(self, section_id):
        from .vacuum import open_chamber
        return open_chamber(self.ctx, section_id, self)

    # ---- closing ----------------------------------------------------------
    def may_close(self):
        return True

    def close(self):
        """Close this window and its children (asks first when may_close() says so)."""
        if self.closed:
            return True
        if not self.force_close and not self.may_close():
            return False
        self.closed = True
        for child in list(self.child_windows):          # children first: they close with their parent
            child.force_close = True
            child.close()
        self.release()
        if self.parent_window is not None and self in self.parent_window.child_windows:
            self.parent_window.child_windows.remove(self)
        self.ctx.window_closed(self)
        try:
            self.destroy()
        except tk.TclError:
            pass
        return True

    def isVisible(self):
        try:
            return bool(self.winfo_exists()) and not self.closed
        except tk.TclError:
            return False

    def release(self):
        """Stop every reading of this window."""
        if self.page is not None and hasattr(self.page, "release"):
            try:
                self.page.release()
            except Exception:
                log.exception("release failed")
        self.page = None
        self.header.release()


class PanelWindow(BaseWindow):
    """One panel. page_factory(window, holder) -> the page widget (it must have release())."""

    def __init__(self, ctx, title, page_factory, key=None, parent_window=None, standalone=False,
                 width=None, height=None, emergency=True):
        BaseWindow.__init__(self, ctx, title, key, parent_window, standalone, emergency)
        self.title_text = title
        self.set_page(page_factory(self, self.holder), width, height)

    def may_close(self):
        return not self.standalone or confirm_close(self, self.ctx, "the %s panel" % self.title_text)


class MainPanel(BaseWindow):
    def __init__(self, ctx):
        BaseWindow.__init__(self, ctx, "ANTARES beamline - main panel", "main")
        from .synoptic import BeamlineMap
        data = ctx.data
        page = tk.Frame(self.holder, background=style.BG, padx=18, pady=14)
        page.pack(fill="both", expand=True)
        self.scope = Scope(ctx.gateway, ctx.poller, self, self)
        counts = {"FE": 4}                              # front end: TDL, valve, pump, diaphragm
        for e in data["equipment"].values():
            if e["vacuum"]:
                counts[e["section"]] = counts.get(e["section"], 0) + 1
        self.beam_map = BeamlineMap(page, data, counts, self.scope, on_section=self.open_chamber)
        self.beam_map.pack(fill="x", anchor="w")

        tkutil.label(page, "Panels", "section").pack(anchor="w", pady=(12, 6))
        holder = tk.Frame(page, background=style.BG)
        holder.pack(fill="x", anchor="w")
        self.buttons = {}
        cards = []
        for panel in ctx.layout["panels"]:
            devices = sum(layout_config.count(g) for g in panel["groups"])
            if panel["kind"] == "vacuum":
                facts = "%d valves, pumps and gauges" % len({e["device"].lower() for e in data["equipment"].values()
                                                             if e["vacuum"]})
            elif panel["kind"] == "trend":
                facts = "a new window at each click"
            elif panel["kind"] == "homing":
                facts = "%d procedures" % len([g for g in panel["groups"] if g["instructions"]])
            else:
                facts = "%d devices in %d groups" % (devices, len(panel["groups"]))
            card, button = panel_card(holder, panel["title"], panel["description"], facts)
            button.configure(command=lambda pid=panel["id"]: ctx.open_panel(pid, self))
            self.buttons[panel["id"]] = button
            cards.append(card)
        card, button = panel_card(holder, "Data acquisition", "Scans and data recording. A separate program "
                                  "(Data_Acquisition.pyw): its memory, scans and readings are independent of this "
                                  "main panel, and it stays open when the main panel is closed.",
                                  "separate program", "Start")
        button.configure(command=self.start_acquisition)
        self.buttons["acquisition"] = button
        cards.append(card)
        from runtime import tango_tools
        for tool, text in (("jive", "Jive: the Tango database (devices, servers, properties, attributes). "
                                    "Opened read-only while this program is read-only."),
                           ("astor", "Astor: the device servers of each host, running or not. "
                                     "Opened read-only while this program is read-only.")):
            card, button = panel_card(holder, tango_tools.TOOLS[tool]["title"], text, "Tango tool (Java)", "Open")
            tkutil.tip(button, "Starts %s from the TangoRoot folder (settings: tango_root, java).\n"
                       "What is done in it does not pass through this program." % tango_tools.TOOLS[tool]["title"])
            button.configure(command=lambda t=tool: self.start_tool(t))
            self.buttons[tool] = button
            cards.append(card)
        for index, card in enumerate(cards):                 # four cards per line (Qt: a flow layout)
            card.grid(row=index // 4, column=index % 4, padx=(0, 12), pady=(0, 12), sticky="nw")
        if ctx.layout["unclassified"]:
            rest = tkutil.button(page, "Not classified yet (%d)" % len(ctx.layout["unclassified"]),
                                 lambda: ctx.open_panel("@unclassified", self))
            tkutil.tip(rest, "Devices of the COOX project that are in no panel of config/layout.json")
            rest.pack(anchor="w")
            self.buttons["@unclassified"] = rest
        self.info = tkutil.label(page, "", "muted", wraplength=1300)
        self.info.pack(anchor="w", pady=(10, 0))
        self.page_widget = page
        self.geometry("1420x800")
        self._timer = None
        self._show_load()

    def _show_load(self):
        if self.closed:
            return
        keys, _callbacks, devices = self.ctx.poller.counts()
        connections = self.ctx.gateway.backend.open_connections() if hasattr(
            self.ctx.gateway.backend, "open_connections") else 0
        self.statusBar().showMessage(
            "Open windows: %d      reading %d values of %d devices (only what the open windows show)"
            "      Tango connections kept: %d" % (1 + len(self.ctx.windows), keys, devices, connections))
        self._timer = self.after(2000, self._show_load)

    def start_acquisition(self):
        """A separate process: nothing is shared with the main panel."""
        script = os.path.join(ROOT, "Data_Acquisition.pyw")
        args = [sys.executable, script]
        if self.ctx.settings.get("_argv"):
            args += [a for a in self.ctx.settings["_argv"] if a in ("--simulate", "--tango", "--read-only")]
        try:
            subprocess.Popen(args, cwd=ROOT, close_fds=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.statusBar().showMessage("Data acquisition started as a separate program", 8000)
        except OSError as exc:
            tkutil.warning(self, "Data acquisition", "Could not start %s:\n%s" % (script, exc))

    def start_tool(self, tool):
        """Jive or Astor (separate Java programs). Read-only unless control is enabled AND the user asks."""
        from runtime import atk, tango_tools
        title = tango_tools.TOOLS[tool]["title"]
        read_only = True
        if not self.ctx.gateway.read_only:
            answer = tkutil.ask_choice(
                self, title, "Open %s read-only, or with write access?\n\nWith write access, what is done in %s "
                "(database edits, starting / stopping device servers) does not pass through this "
                "program: no confirmation box, no log line." % (title, title), ["Read-only", "Write access"])
            if answer is None:
                return
            read_only = answer == "Read-only"
        try:
            self.statusBar().showMessage(tango_tools.start(tool, self.ctx.gateway, self.ctx.settings, read_only), 8000)
        except atk.AtkError as exc:
            tkutil.warning(self, title, str(exc))

    def set_info(self, text):
        self.info.configure(text=text)

    def may_close(self):
        return confirm_close(self, self.ctx, "the ANTARES main panel and all its panels")

    def release(self):
        if self._timer is not None:
            try:
                self.after_cancel(self._timer)
            except Exception:
                pass
        self.scope.release()
        self.header.release()
