"""
tkviewer/corelevel.py
=====================
The core-level check of a cut (Tools: **Core-level check...**), in Tk, after ARPES viewer's
ui/panels/corelevel.py: which element and orbital each peak of the angle-integrated EDC is.

One window, its three steps from top to bottom, each correctable before the next:

1. the sample's elements (a formula is fine: ``NbSCl``) and how strict to be;
2. the energy reference: the scale of the axis, hv, the work function and E_F -- found from the data
   (**Find E_F**) where the window holds the edge, otherwise hv - W (**E_F = hv - W**);
3. **Check**: the EDC on the binding-energy scale with every peak marked (colour = status), a table of what
   each one is, and the notes (missing levels, contamination, higher-order light). A click on the plot puts
   a peak there by hand; **Remove peak** drops the selected one; **Copy report** copies the whole report.

The analysis is ARPES viewer's ``tools.spectra.corelevel`` (converted, no window in it).
"""
import numpy as np
import tkinter as tk
from tkinter import ttk

import arpes_viewer.tools.spectra.corelevel as CL
from tkviewer import tkbase as T

STATUS_COLOURS = {"sample": "#2f7a3f", "ambiguous": "#1f6f8b", "uncertain": "#c47f00",
                  "unexplained": "#bd4921"}
COLUMNS = (("n", "#", 40), ("be", "E_B (eV)", 100), ("fwhm", "FWHM", 60), ("sig", "σ", 50),
           ("status", "Status", 150), ("assigned", "Assignment", 200), ("details", "Candidates / notes", 420))


def cut_edc(data):
    """``(energy, intensity, energy label)`` of a cut, summed over angle."""
    if data.kind != "cut":
        raise ValueError("the core-level check works on a cut")
    scan = data.scan
    energy, intensity = CL.integrated_edc(np.asarray(scan.value, dtype=float), scan.y, energy_dim=1)
    return energy, intensity, scan.labels.get("y", "Energy (eV)")


def plotted_counts(values, intensity, log):
    values = np.asarray(values, dtype=float)
    if not log:
        return values
    intensity = np.asarray(intensity, dtype=float)
    positive = intensity[np.isfinite(intensity) & (intensity > 0)]
    floor = 0.5 * float(positive.min()) if positive.size else 1e-3
    with np.errstate(invalid="ignore"):
        return np.log10(np.where(values > floor, values, floor))


def assignment_text(a):
    if a.status == "sample":
        m = a.matches[0]
        return "%s (Δ %+.2f)" % (m.line.label, m.delta)
    if a.status == "ambiguous":
        return " or ".join("%s (Δ %+.2f)" % (m.line.label, m.delta) for m in a.matches[:3])
    return ""


def candidates_text(a):
    parts = []
    if a.status in ("sample", "ambiguous"):
        doublet = [m for m in a.matches if m.partner is not None]
        if doublet:
            parts.append("doublet partner: peak %d" % (doublet[0].partner + 1))
        extra = a.matches[1:] if a.status == "sample" else []
        if extra:
            parts.append("also within tolerance: " + ", ".join(m.describe() for m in extra[:2]))
    if a.nearby:
        parts.append("nearest sample levels: " + "; ".join(m.describe() for m in a.nearby[:3]))
    if a.contaminants:
        parts.append("possible contamination: " + "; ".join(m.describe() for m in a.contaminants))
    if a.higher_order:
        parts.append("higher-order light: " + "; ".join(m.describe() for m in a.higher_order))
    parts += list(a.notes)
    sample, others = a.suggestions
    if sample:
        parts.append("sample within ±%g eV: %s" % (CL.HINT_EV, "; ".join(m.describe() for m in sample)))
    if others:
        parts.append("other elements within ±%g eV: %s" % (CL.HINT_EV, "; ".join(m.describe() for m in others)))
    return "  |  ".join(parts)


class CoreLevelWindow(tk.Toplevel):
    """The three steps of the core-level check of one cut."""

    def __init__(self, parent, data, label, temperature=30.0, elements=""):
        tk.Toplevel.__init__(self, parent)
        self.title("Core-level check — %s" % label)
        self.geometry("1100x900")
        self.label = label
        self.energy, self.intensity, self.energy_label = cut_edc(data)
        self.info = dict(getattr(data.scan, "info", {}) or {})
        self.temperature = float(temperature)
        self.manual, self.ignored = [], []          # binding energies (eV) added / removed by hand
        self.report = None
        self.elements = []
        hv = CL.photon_energy_of(self.info)
        work = CL.work_function_of(self.info)
        scale = CL.detect_scale(self.energy, self.energy_label, hv)

        steps = ttk.Frame(self, padding=6)
        steps.pack(fill="x")
        one = ttk.LabelFrame(steps, text="1. The sample", padding=4)
        one.pack(side="left", fill="both", expand=True, padx=(0, 4))
        self.elements_var = tk.StringVar(value=elements)
        ttk.Label(one, text="Elements or formula (e.g. NbSCl, Bi2Se3)").grid(row=0, column=0, columnspan=2,
                                                                               sticky="w")
        ttk.Entry(one, textvariable=self.elements_var, width=28).grid(row=1, column=0, columnspan=2, sticky="ew")
        self.vars = {}
        for row, (key, text, value) in enumerate((("tolerance", "Tolerance (eV)", CL.TOLERANCE_EV),
                                                  ("uncertain", "Chemical shift up to (eV)", CL.UNCERTAIN_EV),
                                                  ("sensitivity", "Peak threshold (noise σ)", CL.SENSITIVITY),
                                                  ("min_relative", "Smallest peak (% of the largest)",
                                                   100 * CL.MIN_RELATIVE)), 2):
            ttk.Label(one, text=text).grid(row=row, column=0, sticky="w")
            self.vars[key] = tk.StringVar(value="%g" % value)
            ttk.Entry(one, textvariable=self.vars[key], width=8).grid(row=row, column=1, sticky="w")
        self.chemical = tk.BooleanVar(value=True)
        ttk.Checkbutton(one, text="Compare typical chemical-state values too",
                        variable=self.chemical).grid(row=6, column=0, columnspan=2, sticky="w")

        two = ttk.LabelFrame(steps, text="2. The energy reference", padding=4)
        two.pack(side="left", fill="both", expand=True)
        ttk.Label(two, text="Energy axis").grid(row=0, column=0, sticky="w")
        self.scale_var = tk.StringVar(value=CL.SCALE_LABELS[scale])
        ttk.Combobox(two, textvariable=self.scale_var, state="readonly", width=34,
                     values=[CL.SCALE_LABELS[s] for s in CL.SCALES]).grid(row=0, column=1, columnspan=2, sticky="w")
        for row, (key, text, value) in enumerate((("hv", "Photon energy hν (eV)", hv or 0.0),
                                                  ("work", "Work function W (eV)", work),
                                                  ("ef", "E_F on the axis (eV)", float("nan"))), 1):
            ttk.Label(two, text=text).grid(row=row, column=0, sticky="w")
            self.vars[key] = tk.StringVar(value="" if not np.isfinite(value) else "%g" % value)
            ttk.Entry(two, textvariable=self.vars[key], width=12).grid(row=row, column=1, sticky="w")
        ttk.Button(two, text="Find E_F", command=self.find_edge).grid(row=3, column=2, sticky="w", padx=2)
        ttk.Button(two, text="E_F = hν − W", command=self.use_expected).grid(row=4, column=2, sticky="w",
                                                                                   padx=2)
        self.reference_note = ttk.Label(two, text="", wraplength=430, justify="left", foreground="#225")
        self.reference_note.grid(row=5, column=0, columnspan=3, sticky="w")

        buttons = ttk.Frame(self, padding=(6, 0))
        buttons.pack(fill="x")
        ttk.Button(buttons, text="3. Check", command=self.analyse).pack(side="left")
        self.log_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(buttons, text="log scale", variable=self.log_var, command=self.draw).pack(side="left",
                                                                                               padx=8)
        self.lines_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(buttons, text="the sample's levels", variable=self.lines_var,
                        command=self.draw).pack(side="left")
        ttk.Button(buttons, text="Remove peak", command=self.remove_selected).pack(side="left", padx=(12, 2))
        ttk.Button(buttons, text="Reset peaks", command=self.reset_peaks).pack(side="left", padx=2)
        ttk.Button(buttons, text="Copy report", command=self.copy_report).pack(side="left", padx=2)
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="right")

        self.plot = T.PlotFrame(self, figsize=(9, 3.6))
        self.plot.pack(fill="both", expand=True, padx=6)
        self.ax = self.plot.figure.add_subplot(111)
        self.plot.figure.subplots_adjust(left=0.08, right=0.98, bottom=0.15, top=0.95)
        self.plot.canvas.mpl_connect("button_press_event", self._clicked)

        table = ttk.Frame(self)
        table.pack(fill="both", expand=False, padx=6, pady=4)
        self.table = ttk.Treeview(table, columns=[c[0] for c in COLUMNS], show="headings", height=7)
        for key, text, width in COLUMNS:
            self.table.heading(key, text=text)
            self.table.column(key, width=width, stretch=key == "details")
        ys = ttk.Scrollbar(table, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=ys.set)
        self.table.pack(side="left", fill="both", expand=True)
        ys.pack(side="left", fill="y")
        for status, colour in STATUS_COLOURS.items():
            self.table.tag_configure(status, foreground=colour)
        self.notes = tk.Text(self, height=6, wrap="word")
        self.notes.pack(fill="x", padx=6, pady=(0, 6))
        self.status = ttk.Label(self, text="Type the elements, check the energy reference, then Check.",
                                anchor="w", relief="sunken")
        self.status.pack(side="bottom", fill="x")
        self.find_edge()
        self.draw()

    # -- values ------------------------------------------------------------------------
    def scale(self):
        label = self.scale_var.get()
        return next(s for s in CL.SCALES if CL.SCALE_LABELS[s] == label)

    def number(self, key):
        text = self.vars[key].get().strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            raise ValueError("'%s' is not a number" % text)

    def photon_energy(self):
        hv = self.number("hv")
        return hv if hv and hv > 0 else None

    def reference(self):
        ef = self.number("ef")
        if ef is None:
            raise ValueError("E_F is not set: Find E_F, or E_F = hν − W")
        return CL.EnergyReference(self.scale(), ef, self.photon_energy(), self.number("work") or CL.DEFAULT_WORK_FUNCTION)

    def binding(self):
        return self.reference().binding(self.energy)

    # -- step 2 ------------------------------------------------------------------------
    def find_edge(self):
        try:
            estimate = CL.locate_fermi_edge(self.energy, self.intensity, self.scale(),
                                            photon_energy=self.photon_energy(),
                                            work_function=self.number("work") or CL.DEFAULT_WORK_FUNCTION,
                                            temperature=self.temperature)
        except ValueError as exc:
            self.reference_note.configure(text=str(exc))
            return None
        level = estimate.level
        if level is None or not np.isfinite(level):
            level = float(self.energy[-1]) if self.scale() == "kinetic" else 0.0
        self.vars["ef"].set("%.4f" % level)
        self.reference_note.configure(text=("" if estimate.found else "⚠ ") + estimate.message
                                      + "  " + self._check_text())
        return estimate

    def use_expected(self):
        try:
            expected = CL.expected_fermi_level(self.scale(), self.photon_energy(),
                                               self.number("work") or CL.DEFAULT_WORK_FUNCTION)
        except ValueError as exc:
            T.warning(self, "Energy reference", str(exc))
            return
        if expected is None:
            T.info(self, "Energy reference", "Type the photon energy first.")
            return
        self.vars["ef"].set("%.4f" % expected)
        self.reference_note.configure(text="E_F put at %.3f eV %s  %s" % (
            expected, "(hν − W)." if self.scale() == "kinetic" else "(the axis is already referred to E_F).",
            self._check_text()))

    def _check_text(self):
        try:
            reference = self.reference()
        except ValueError:
            return ""
        texts = []
        implied = reference.implied_work_function()
        if implied is not None:
            texts.append("hν − E_F = %.3f eV (should be the work function, typically 4–5 eV)." % implied)
            if not 3.5 <= implied <= 5.5:
                texts.append("⚠ That is not a plausible work function: the photon energy or E_F is off.")
        b = reference.binding(self.energy)
        texts.append("Binding-energy window: %.2f to %.2f eV." % (np.nanmin(b), np.nanmax(b)))
        return " ".join(texts)

    # -- step 3 ------------------------------------------------------------------------
    def analyse(self):
        elements, unknown = CL.parse_elements(self.elements_var.get())
        if unknown:
            T.warning(self, "Core-level check", "Not an element: %s" % ", ".join(unknown))
            return None
        if not elements:
            T.info(self, "Core-level check", "Type the sample's elements (or its formula) first.")
            return None
        try:
            reference = self.reference()
            settings = {k: self.number(k) for k in ("tolerance", "uncertain", "sensitivity", "min_relative")}
        except ValueError as exc:
            T.warning(self, "Core-level check", str(exc))
            return None
        self.elements = elements
        self.report = CL.check(reference.binding(self.energy), self.intensity, elements, reference,
                               sensitivity=settings["sensitivity"], tolerance=settings["tolerance"],
                               uncertain=settings["uncertain"], chemical_states=bool(self.chemical.get()),
                               min_relative=settings["min_relative"] / 100.0,
                               manual=list(self.manual), ignored=list(self.ignored))
        self.draw()
        self.fill_table()
        counts = {s: sum(a.status == s for a in self.report.assignments) for s in CL.STATUSES}
        self.status.configure(text="%d peak(s): %d sample, %d ambiguous, %d uncertain, %d not the sample%s" % (
            len(self.report.peaks), counts["sample"], counts["ambiguous"], counts["uncertain"],
            counts["unexplained"], "; %d added by hand" % len(self.manual) if self.manual else ""))
        return self.report

    def draw(self):
        ax = self.ax
        ax.clear()
        log = bool(self.log_var.get())
        try:
            b = self.binding()
        except ValueError:
            b = self.energy
        order = np.argsort(b)
        ax.plot(b[order], plotted_counts(self.intensity[order], self.intensity, log), color="#1f3a68", lw=1)
        ax.set_xlabel("Binding energy (eV)" if b is not self.energy else self.energy_label, fontsize=9)
        ax.set_ylabel("log10 counts" if log else "counts (angle-integrated)", fontsize=9)
        ax.tick_params(labelsize=8)
        report = self.report
        if report is not None:
            if self.lines_var.get():
                for line in CL.reference_lines(self.elements, chemical_states=False, window=report.window):
                    ax.axvline(line.energy, color="#9aa5b8", lw=0.8, ls="--", zorder=0)
            for n, a in enumerate(report.assignments, 1):
                colour = STATUS_COLOURS[a.status]
                y = float(plotted_counts([a.peak.height], self.intensity, log)[0])
                ax.plot([a.peak.binding], [y], "D" if a.peak.manual else "o", color=colour, ms=7, mec="w")
                ax.annotate("%d: %s" % (n, a.label), (a.peak.binding, y), xytext=(0, 6),
                            textcoords="offset points", ha="center", fontsize=8, color=colour)
        ax.invert_xaxis()                       # binding energy grows to the left, as in XPS
        self.plot.draw()

    def fill_table(self):
        self.table.delete(*self.table.get_children())
        self.notes.delete("1.0", "end")
        report = self.report
        if report is None:
            return
        for row, a in enumerate(report.assignments):
            p = a.peak
            values = ("%d%s" % (row + 1, " ◆" if p.manual else ""),
                      "%.2f" % p.binding + (" ± %.2f" % p.error if np.isfinite(p.error) else ""),
                      "%.2f" % p.fwhm if np.isfinite(p.fwhm) else "—",
                      "%.0f" % p.significance if np.isfinite(p.significance) else "—",
                      CL.STATUS_LABELS[a.status], assignment_text(a), candidates_text(a))
            self.table.insert("", "end", iid="p%d" % row, values=values, tags=(a.status,))
        ref = report.reference
        rows = ["E_F at %.3f eV on the axis (%s)%s, W = %g eV." % (
            ref.fermi_level, CL.SCALE_LABELS[ref.scale],
            ", hν = %g eV" % ref.photon_energy if ref.photon_energy else ", hν unknown", ref.work_function)]
        if report.missing:
            rows.append("Sample levels in the window with no peak: " + "; ".join(
                "%s %g eV%s" % (line.label, line.energy, why) for line, why in report.missing))
        for symbol, text in report.out_of_window.items():
            rows.append("%s: %s" % (symbol, text))
        rows += list(report.notes)
        rows.append("Status: sample = within the tolerance of a level of the sample; uncertain = within a chemical "
                    "shift, check it; not the sample = the candidates are common elements (contamination?), "
                    "higher-order light or Auger lines. Click the plot to add a peak there (◆).")
        self.notes.insert("1.0", "\n".join(rows))

    # -- peaks by hand -----------------------------------------------------------------
    def _clicked(self, event):
        if event.inaxes is not self.ax or event.button != 1 or self.plot.navigating() or self.report is None:
            return
        self.add_peak(float(event.xdata))

    def add_peak(self, binding):
        self.manual.append(float(binding))
        return self.analyse()

    def remove_selected(self):
        if self.report is None:
            return
        for iid in self.table.selection():
            a = self.report.assignments[int(iid[1:])]
            if a.peak.manual:
                self.manual = [e for e in self.manual if abs(e - a.peak.binding) > 0.3]
            else:
                self.ignored.append(a.peak.binding)
        self.analyse()

    def reset_peaks(self):
        self.manual, self.ignored = [], []
        if self.report is not None:
            self.analyse()

    def copy_report(self):
        if self.report is None:
            return
        self.clipboard_clear()
        self.clipboard_append(self.report.text())
        self.status.configure(text="The report is on the clipboard.")
