# -*- coding: utf-8 -*-
"""
The beamline as a picture (srv12 version: Tk).

BeamlineMap   one row, upstream on the left, downstream on the right: every
              chamber with its drawing, joined by arrows, the sector valves
              between them. Click a valve: window to open or close it. Click
              a chamber: its vacuum details.
ValveMark     a valve as a coloured mark (its state); click = ValveDialog.
The drawings and symbols are those of the COOX project (assets/images).
"""
import tkinter as tk

from widgets import images, style, tkutil


def picture_label(parent, name, width, height, fallback="", same_height=False):
    """A label showing a picture of assets/images (or the fallback text)."""
    bg = style.bg_of(parent)
    image = images.photo(parent, name, width, height, same_height)
    if image is not None:
        box = tk.Label(parent, image=image, background=bg, borderwidth=0)
        box.image = image                          # keep a reference
        return box
    return tk.Label(parent, text=fallback, width=max(1, width // 8), foreground=style.MUTED, background=bg)


def valve_place(equipment):
    """Where a valve is, in words. Sector valves: the two chambers; others: the text of the COOX screen."""
    link = equipment.get("connects")
    if link:
        return "between %s (upstream) and %s (downstream)" % (link["upstream"], link["downstream"])
    if equipment.get("role"):
        return equipment["role"]
    return "position not given in the COOX synoptic"


def short_valve_name(equipment):
    name = equipment["name"].rsplit("_", 1)[-1] if "_" in equipment["name"] else equipment["name"]
    if name.lower() in ("valve", "") or not any(c.isdigit() for c in name):
        name = equipment["device"].rsplit("/", 1)[-1].upper()
    return name


class ValveMark(tk.Label):
    """A valve: its short name on its state colour. Click: window to open or close it."""

    def __init__(self, parent, equipment, scope, text=None, width=6):
        tk.Label.__init__(self, parent, text=text or short_valve_name(equipment), width=width,
                          font=style.font("smallBold"), cursor="hand2", padx=2, pady=1)
        self.equipment, self.scope = equipment, scope
        self._paint(style.NO_ANSWER, "no answer yet")
        scope.watch_state(equipment["device"], self.on_state)
        self.bind("<Button-1>", self.click)

    def _paint(self, colors, state):
        style.pill(self, colors)
        tkutil.tip(self, "%s  (%s)\nValve %s\nState: %s\nClick to open or close it" % (
            self.equipment["title"], self.equipment["device"], valve_place(self.equipment), state))

    def on_state(self, payload):
        if not payload["ok"]:
            self._paint(style.NO_ANSWER, "no answer")
        else:
            self._paint(style.STATE_STYLE.get(payload["state"], style.STATE_STYLE["UNKNOWN"]), payload["state"])

    def click(self, _event=None):
        opener = getattr(self.scope.navigator, "open_valve", None)
        if opener is not None:
            opener(self.equipment)


def sector_valves(data, upstream, downstream):
    return [e for e in sorted(data["equipment"].values(), key=lambda e: e["name"])
            if e.get("connects") and e["connects"]["upstream"] == upstream
            and e["connects"]["downstream"] == downstream]


class BeamlineMap(tk.Frame):
    """counts: {section id: number of vacuum items}. on_section(code) is called on a click."""

    def __init__(self, parent, data, counts, scope=None, on_section=None):
        tk.Frame.__init__(self, parent, background=style.CARD, highlightbackground=style.BORDER,
                          highlightthickness=1, padx=12, pady=8)
        self.on_section = on_section
        self.boxes = {}
        head = tk.Frame(self, background=style.CARD)
        head.pack(fill="x")
        tkutil.label(head, "Beamline map", "section").pack(side="left")
        tkutil.label(head, "left = upstream (source)   →   right = downstream (sample).   Coloured marks = "
                     "sector valves: click one to open or close it.   Click a chamber for its vacuum details.",
                     "muted").pack(side="left", padx=10)
        row = tk.Frame(self, background=style.CARD)
        row.pack(fill="x", pady=(6, 0), anchor="w")
        sections = [s for s in data["sections"] if s["id"] != "C00"]     # C00 = common devices, not a chamber
        for index, section in enumerate(sections):
            if index:
                self._gap(row, data, sections[index - 1]["id"], section["id"], scope).pack(side="left", fill="y")
            count = counts.get(section["id"], 0)
            box = self._box(row, section, data["section_pictures"].get(section["id"]), count, count > 0)
            box.pack(side="left", fill="y")
            self.boxes[section["id"]] = box

    def _gap(self, parent, data, upstream, downstream, scope):
        box = tk.Frame(parent, background=style.CARD)
        tk.Label(box, text="→", font=style.font("section"), foreground="#94a3b8",
                 background=style.CARD).pack(pady=(30, 2))
        if scope is not None:
            for equipment in sector_valves(data, upstream, downstream):
                ValveMark(box, equipment, scope).pack(pady=1)
        return box

    def _box(self, parent, section, picture_name, count, active):
        code = section["id"]
        bg = "#ffffff" if active else "#f1f3f5"
        frame = tk.Frame(parent, background=bg, highlightbackground=style.BORDER, highlightthickness=1,
                         padx=3, pady=4, cursor="hand2" if active else "", width=92, height=122)
        frame.pack_propagate(False)
        drawing = picture_label(frame, picture_name, 50, 44, "-", same_height=True)
        drawing.configure(background=bg)
        drawing.pack()
        tk.Label(frame, text=code, font=style.font("cardTitle"), background=bg).pack()
        tk.Label(frame, text=section["title"] or "", font=style.font("small"), foreground=style.MUTED,
                 background=bg, wraplength=86, justify="center").pack()
        try:
            frame.configure(width=max(92, drawing.winfo_reqwidth() + 8))
        except tk.TclError:
            pass
        tkutil.tip(frame, "%s  %s\n%d valves, pumps and gauges. Click: vacuum details of this chamber" % (
            code, section["title"], count) if active else "%s  %s" % (code, section["title"]))
        if active:
            for w in [frame] + list(frame.winfo_children()):
                w.bind("<Button-1>", lambda _e, c=code: self.on_section and self.on_section(c))
        frame.code = code
        frame.active = active
        return frame
