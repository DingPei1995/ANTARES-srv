"""The next positions as HTML (the ANTARES dock): a table motor / now / new / change, and the notes."""
pass  # (from __future__ import annotations: Python 3.7+)


def _html_positions(rows, before: 'str' = "in the file") -> 'str':
    out = ["<table cellspacing=0 cellpadding=3 border=1 style='border-collapse:collapse'>",
           f"<tr><th>motor</th><th>{before}</th><th>new</th><th>change</th></tr>"]
    for r in rows:
        ch = r["change"]
        bold = ch is not None and abs(ch) > 1e-4
        before_text = "" if r["file"] is None else "%.4f" % r["file"]
        new_text = ("<b>%.4f</b>" if bold else "%.4f") % r["new"]
        change_text = "" if ch is None else "%+.4f" % ch
        out.append(f"<tr><td>{r['motor']}</td><td align=right>{before_text}</td><td align=right>{new_text}</td>"
                   f"<td align=right>{change_text}</td></tr>")
    out.append("</table>")
    return "".join(out)


def _warnings(r) -> 'str':
    w = []
    for k in ("out_of_range", "collisions"):
        if r.get(k):
            w.append(f"<span style='color:#c00'><b>{k.replace('_', ' ')}</b>: {', '.join(map(str, r[k]))}</span>")
    return "<br>".join(w)


def result_html(r: 'dict') -> 'str':
    """A navigation result (stage/navigate.py) as HTML for the result panel."""
    parts = []
    src = r.get("from", "")
    if src == "SPEM":
        parts.append(f"<b>Go to</b> the point {r['picked']} of {r['file']}: {r['how']}.")
        parts.append(_html_positions(r["positions"]))
        if r.get("alternative"):
            parts.append(f"<br><i>Or</i> ({r['alternative']['how']}):")
            parts.append(_html_positions(r["alternative"]["positions"]))
        if r.get("beam_lands_on"):
            parts.append(f"<br>Beam lands on: {r['beam_lands_on']}")
    elif src in ("map direction", "symmetry axis", "map point"):
        if src == "map point":
            s0 = r["srz_only"]
            parts.append(f"<b>To the lens axis</b>: the point {r['picked_deg']} of {r['file']}.<br>"
                         f"<b>Usual way, SRz only</b>: {s0['how']}. SRz {s0['srz']:.3f} (Δ {s0['delta_srz']:+.3f}).")
            parts.append(_html_positions(s0[s0["recommended"]]["positions"]))
            parts.append(_warnings(s0[s0["recommended"]]))
            parts.append(f"<br><b>Or SRn and SRz</b> (the point exactly on the lens axis): "
                         f"SRn {r['srn']:.3f} (Δ {r['delta_srn']:+.3f}), SRz {r['srz']:.3f} (Δ {r['delta_srz']:+.3f})")
        else:
            if r.get("viewer_rotation_deg") is not None:
                what = f"ARPES viewer's sample rotation {r['viewer_rotation_deg']:.2f}°"
            elif src == "map direction":
                what = (f"direction {r['direction_plate_deg']:.2f}° on the plate "
                        f"(slit now {r['slit_now_plate_deg']:.2f}°)")
            else:
                what = f"axis {r['axis_plate_deg']:.2f}° on the plate"
            parts.append(f"<b>{r['goal'].capitalize()}</b>: {what}.<br>SRn {r['srn']:.3f} (Δ {r['delta_srn']:+.3f}), "
                         f"SRz kept {r['srz']:.3f}. Other SRn: "
                         + ", ".join(f"{o['srn']:.2f}" for o in r.get("srn_options", [])[1:4]))
        rec = r["recommended"]
        parts.append(f"<br>Positions after the turn, keeping the measured point on the beam "
                     f"(<b>{rec.replace('_', ' ')}</b> recommended: {r.get('why', '')}):")
        parts.append(_html_positions(r[rec]["positions"]))
        other = "sn_corrected" if rec == "sn_kept" else "sn_kept"
        parts.append(f"<br><i>{other.replace('_', ' ')}</i> (point {r[other]['distance_from_analyzer_focus_um']} µm "
                     "from the analyser focus):")
        parts.append(_html_positions(r[other]["positions"]))
        parts.append(_warnings(r[rec]))
    elif src == "start plan":  # (kept for the agent's reports)
        parts.append(f"<b>{r['target']}</b>: H = {r['H_mm']:.4f} mm, SN {r['sn_source']}. "
                     f"Beam lands on: {r.get('beam_lands_on')}")
        for st in r["steps"]:
            parts.append(f"<br><b>Step {st['step']}</b> — {st['what']}: "
                         + ", ".join(f"{k} {v}" for k, v in st["set"].items()))
        parts.append("<br>" + _html_positions(r["positions"], "now"))
    parts.append(_warnings(r))
    return "".join(p for p in parts if p)
