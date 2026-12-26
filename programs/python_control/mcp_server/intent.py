# -*- coding: utf-8 -*-
"""
interpret_request: the person's request in words -> the tool to call, or the options to ask about (2026-12-16).

A small local model (e.g. a 7B-27B model in llama.cpp) is good at talking and translating, less good at choosing one
tool among 50 with the right arguments. This module does the choosing with plain rules, and says when it is NOT sure:

    interpret(text, service) -> {
        "status": "clear" | "unclear" | "not_understood",
        "meaning": "Start a SPEM scan (Data acquisition)",     # clear: what will be done, in plain words
        "next_call": {"tool": "start_scan", "arguments": {...}},
        "acts": true,                                          # the call changes something
        "confirm_first": "Start a SPEM scan ...? (yes / no)",  # acts: ask the person this before the call
        "options": [{"number": 1, "meaning": ..., "next_call": ..., "acts": ...}, ...],   # unclear
        "ask_user": "I am not sure what you mean. 1) ... 2) ... 3) something else: say it in other words.",
        "why": "...",                                          # how the words were read
    }

"clear" needs one reading well ahead of the others AND every argument it needs. Otherwise "unclear" with the
readings as numbered options (an argument that is missing, e.g. which setup, gives one option per value), and the
model asks the person which one is meant. The model never picks an option itself.

English words only (the repository is English): the model translates the person's words first. Numbers in the
standard format (1234.5). Nothing here acts: it only reads the scan state (for "stop": the scan or the motors?) and
the configuration (axis names).
"""
import re

# ---- words ---------------------------------------------------------------------------------------------------
SCANS = [  # (scan id, words that name it)
    ("spem", r"spem|spatial map|real[- ]space map|raster"),
    ("focus", r"focus(ing)? scan|focus"),
    ("map_cut", r"map ?/ ?cut|map[- ]cut|deflector (scan|map)|fermi (surface )?map|k[- ]?map|\bmap\b|\bcut\b"),
    ("photon_energy", r"photon[- ]energy (scan|dependen\w*|series)|hv[- ]?(scan|dependen\w*|series)|energy scan"),
    ("motor_scan", r"motor scan"),
    ("beamline_alignment", r"beamline alignment|m1a alignment|align (the )?beamline"),
    ("sigray_mcp", r"sigray|capillary alignment|\bmcp\b"),
    ("beamline_scan", r"beamline scan"),
    ("analyser_test", r"analy[sz]er test|test (of )?the analy[sz]er"),
    ("goto_position", r"go ?to position"),
]
SCAN_TITLES = {"spem": "SPEM", "focus": "Focus scan", "map_cut": "Map / Cut", "photon_energy": "Photon energy scan",
               "motor_scan": "Motor scan", "beamline_alignment": "Beamline alignment", "sigray_mcp": "SigRay vs MCP",
               "beamline_scan": "Beamline scan", "analyser_test": "Analyser test", "goto_position": "Go to position"}
SETUPS = [("no_beam_no_optic", r"no beam|without beam|test setup|test mode"),
          ("beam_no_optic", r"no optic|without (an )?optic|optics? parked|park(ed)? (the )?(zp|zone plate|capillary)|"
                            r"macro ?mirror"),
          ("normal", r"normal")]
SETUP_TITLES = {"normal": "Normal: beam on the sample, ZP or capillary in place",
                "beam_no_optic": "Beam, no optic: ZP and capillary parked",
                "no_beam_no_optic": "Test: no beam, no ZP / capillary"}
ON = r"\b(on|enable[sd]?|activate|tick|check|turn on|switch on|yes)\b"
OFF = r"\b(off|disable[sd]?|deactivate|untick|uncheck|turn off|switch off|no|don'?t|do not)\b"
NUMBER = r"[-+]?\d+(?:\.\d+)?"
ATTRIBUTE = r"\b[\w.\-]+/[\w.\-]+/[\w.\-]+/[\w.\-]+\b"
FOLDER = r"(?:folder|directory|dir)\s+(?:to\s+|called\s+|named\s+)?['\"]?([\w.\-]+(?:/[\w.\-]+)*)"


def _has(pattern, text):
    return re.search(pattern, text) is not None


def _scan_of(text):
    for scan_id, words in SCANS:
        if _has(r"\b(%s)\b" % words, text):
            return scan_id
    return None


def _axes(service):
    try:
        return service.scan_manager.config["motors"]["axes"]
    except Exception:                                   # noqa: BLE001
        return {}


def _key(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _axis_of(text, service):
    """(axis name, its spec) named in the text ("SN", "S-N", "s n", "pix", "ZP S"...), the longest name first, or
    (None, None)."""
    axes = _axes(service)
    words = re.sub(r"[^a-z0-9.+]+", " ", text).split()
    joined = set()                                      # every run of 1 to 3 words, squeezed: "s n" -> "sn"
    for i in range(len(words)):
        for n in (1, 2, 3):
            if i + n <= len(words):
                joined.add("".join(words[i:i + n]))
    found = [name for name in axes if len(_key(name)) >= 2 and _key(name) in joined]
    if not found:
        return None, None
    best = max(found, key=lambda name: len(_key(name)))
    return best, axes[best]


def _number_after(text, start=0):
    found = re.search(NUMBER, text[start:])
    return float(found.group()) if found else None


def _read(service, spec):
    """The value of an axis now, or None (nothing is sent)."""
    try:
        return float(service.gateway.read_attribute(spec["device"], spec["attribute"])["value"])
    except Exception:                                   # noqa: BLE001
        return None


def _scan_running(service):
    try:
        return service.scan_manager.status().get("state") in ("running", "paused")
    except Exception:                                   # noqa: BLE001
        return False


# ---- the readings ---------------------------------------------------------------------------------------------
def _call(tool, meaning, acts=False, **arguments):
    return {"tool": tool, "arguments": arguments, "meaning": meaning, "acts": acts}


def readings(text, service):
    """Every reading of the text: [(score, call or None, options when an argument is missing)]."""
    t = " ".join(str(text or "").lower().replace("_", " ").split())
    out = []

    def add(score, call=None, choices=None):
        if score > 0:
            out.append((score, call, choices or []))

    scan = _scan_of(t)
    dry = _has(r"dry[- ]?run|simulat\w*|without (moving|sending)|what would|list (the )?actions|rehears\w*", t)
    start = _has(r"\b(start|run|launch|begin|measure|take|acquire|do)\b", t)
    # -- scans --
    if scan:
        title = SCAN_TITLES[scan]
        if dry:
            add(5, _call("scan_dry_run", "Dry run of a %s: list every action, send nothing" % title, True, scan=scan,
                         parameters={}))
        elif start:
            custom = (_has(NUMBER, t)
                      or _has(r"\b(fine|rough|coarse|from|step|dwell|pass energy|swept|fixed|range|width|around)\b", t))
            if custom:
                add(3, _call("scan_dry_run",
                             "Dry run of a %s first (custom values in words are not filled automatically)" % title,
                             True, scan=scan, parameters={}))
                add(3, _call("start_scan",
                             "Start a %s with the parameters currently in its form (defaults)" % title,
                             True, scan=scan, parameters={}))
                add(2, _call("list_scans", "Show the parameters of %s so they can be passed explicitly" % title))
            else:
                add(4, _call("start_scan", "Start a %s with the parameters of its form (defaults); it moves the axes "
                                           "and measures" % title, True, scan=scan, parameters={}))
                add(2, _call("scan_dry_run", "Dry run of a %s first: list every action, send nothing" % title, True,
                             scan=scan, parameters={}))
        elif _has(r"\b(parameters?|settings?|options?|fields?|how)\b", t):
            add(4, _call("list_scans", "Show the scans and their parameters"))
        else:
            add(2, _call("scan_dry_run", "Dry run of a %s: list every action, send nothing" % title, True, scan=scan,
                         parameters={}))
            add(2, _call("start_scan", "Start a %s (defaults of its form)" % title, True, scan=scan, parameters={}))
            add(1, _call("list_scans", "Show the parameters of the scans"))
    elif start and _has(r"\bscan\b", t) and not _has(r"scan (list|sequence)", t):
        add(3, None, [_call("start_scan", "Start a %s" % SCAN_TITLES[s], True, scan=s, parameters={})
                      for s in ("spem", "focus", "map_cut", "photon_energy")])
    if _has(r"\b(which|what|list|available|kinds? of) scans?\b|scans? (are )?available", t):
        add(4, _call("list_scans", "Show the scans and their parameters"))
    # -- pause / resume / stop --
    running = _scan_running(service)
    if _has(r"\bpause\b|hold on", t):
        add(5, _call("control_scan", "Pause the running scan", True, action="pause"))
    if _has(r"\b(resume|continue|go on|carry on|unpause)\b", t):
        add(5, _call("control_scan", "Resume the paused scan", True, action="resume"))
    if _has(r"\b(stop|abort|cancel|halt|kill)\b", t):
        everything = _has(r"\b(all|every|everything)\b.*\b(motors?|axes|moves?)\b|emergency|everything", t)
        if everything:
            add(6, _call("emergency_action", "EMERGENCY: stop all motors now", True, action="stop_all_motors"))
        if _has(r"\bscan\b", t) or (running and not everything):
            add(5 if _has(r"\bscan\b", t) else 4, _call("control_scan", "Stop the running scan (the axes stay "
                                                        "where they are)", True, action="stop"))
        if _has(r"preset|one[- ]key|go ?to", t):
            add(5, _call("stop_preset", "Stop the running one-key position", True))
        if not everything and not _has(r"\bscan\b|preset|one[- ]key|go ?to", t):
            add(3 if not running else 1, _call("control_scan", "Stop the running scan", True, action="stop"))
            add(3 if not running else 1, _call("emergency_action", "EMERGENCY: stop all motors", True,
                                               action="stop_all_motors"))
            add(2, _call("stop_preset", "Stop the running one-key position", True))
    if _has(r"close (the )?front ?end", t):
        add(6, _call("emergency_action", "EMERGENCY: close the front end", True, action="close_front_end"))
    # -- status --
    if _has(r"\b(status|progress|how far|how long|running|done yet|finished|state of the scan)\b", t) \
            and not _has(r"\b(start|run|launch)\b", t):
        add(3, _call("get_scan_status", "Show the state and progress of the scan"))
        add(2, _call("get_acquisition_state", "Show the state of Data acquisition (setup, data, scan)"))
    if _has(r"\b(acquisition|data acquisition) (state|status)|state of (data )?acquisition|overview", t):
        add(4, _call("get_acquisition_state", "Show the state of Data acquisition (setup, data, scan)"))
    if _has(r"\bpoints?\b", t) and _has(r"\b(last|show|latest|recent)\b", t):
        add(3, _call("get_scan_points", "Show the last points of the scan", last=10))
    if _has(r"\b(edc|mdc)\b|\bcut of (the )?(last )?point|spectrum of", t):
        add(4, _call("get_scan_cut", "Show the analyser cut of the last point (EDC; MDC at an energy)"))
    if _has(r"analy[sz]er", t) and not scan and _has(r"\b(read|show|values?|settings?|state|what)\b", t):
        add(4, _call("read_analyser", "Read every value of the analyser (GenAcqTE.vi)"))
    if _has(r"acquisition mode|where (do|does|will) the data go|tango or direct", t):
        add(4, _call("get_acquisition_mode", "Show the acquisition mode (tango / direct) and where the data go"))
    # -- setup --
    if _has(r"\bsetup\b|set ?up\b", t) or any(_has(w, t) for _, w in SETUPS[:2]):
        chosen = [s for s, w in SETUPS if _has(w, t)]
        if len(chosen) == 1:
            add(5 if _has(r"\bsetup\b|set ?up\b", t) else 3,
                _call("set_acquisition_setup", "Set Data acquisition's setup to '%s'" % SETUP_TITLES[chosen[0]], True,
                      setup=chosen[0]))
        elif _has(r"\b(set|change|switch|use|put)\b", t):
            add(4, None, [_call("set_acquisition_setup", "Set the setup to '%s'" % SETUP_TITLES[s], True, setup=s)
                          for s, _ in SETUPS])
        else:
            add(3, _call("get_acquisition_state", "Show the setup now (and the rest of Data acquisition's state)"))
    # -- beam loss --
    if _has(r"beam[- ]?loss|beam (is )?(lost|down|back)|lose the beam|restart (the scan )?after", t):
        on, off = _has(ON, t), _has(OFF, t)
        if on != off:
            add(5, _call("set_beam_loss_restart", "Restart the scan after a beam loss: %s" % ("ON" if on else "OFF"),
                         True, on=on))
        else:
            add(4, None, [_call("set_beam_loss_restart", "Restart the scan after a beam loss: ON", True, on=True),
                          _call("set_beam_loss_restart", "Restart the scan after a beam loss: OFF", True, on=False),
                          _call("get_acquisition_state", "Only show whether it is on now")])
    # -- data connection --
    data_words = _has(r"\b(data|project|proposal|ruche|storage)\b", t)
    if _has(r"\bdisconnect\b", t):
        add(5 if data_words else 3, _call("disconnect_data", "Disconnect the data (Data storage)", True))
    elif _has(r"\bconnect", t) and data_words or _has(r"com-?antares|commissioning", t):
        project = re.search(r"com-?antares|commissioning|\b\d{6,}\b", t)
        folder = re.search(FOLDER, str(text or ""), re.I)
        if project:
            name = "com-antares" if not project.group()[0].isdigit() else project.group()
            arguments = {"project": name}
            if folder:
                arguments["folder"] = folder.group(1)
            add(5, _call("connect_data", "Connect the data to project %s%s" % (
                name, (", folder " + folder.group(1)) if folder else ""), True, **arguments))
        else:
            add(4, None, [_call("connect_data", "Connect the commissioning project com-antares (no password)", True,
                                project="com-antares"),
                          _call("get_data_connection", "Only show the data connection now")])
    folder = re.search(FOLDER, str(text or ""), re.I)
    if folder and _has(r"\b(set|change|new|use|save|put|create|make)\b", t) and not _has(r"\bconnect", t):
        prefix = re.search(r"prefix\s+(?:to\s+)?['\"]?([\w.\-]+)", str(text or ""), re.I)
        arguments = {"folder": folder.group(1)}
        if prefix:
            arguments["prefix"] = prefix.group(1)
        add(5, _call("set_data_folder", "New files into the folder %s of the project" % folder.group(1), True,
                     **arguments))
    elif _has(r"\b(list|show|browse|what is in|look in)\b.*\b(folder|files)\b", t):
        add(4, _call("browse_data_folder", "Show the folders and files of the project",
                     folder=folder.group(1) if folder else ""))
    if data_words and _has(r"\b(connected|connection|where|status|which project)\b", t) \
            and not _has(r"\b(connect|disconnect)\b", t.replace("connected", "").replace("connection", "")):
        add(4, _call("get_data_connection", "Show the data connection (project, folder, prefix)"))
    # -- data format --
    names = re.findall(ATTRIBUTE, str(text or ""))
    record = _has(r"data format|record|recorded|nexus|snapshot|per[- ]point|every point|each point|log (the|a)", t)
    if record or (names and _has(r"\b(add|remove|record)\b", t)):
        where = "per_point" if _has(r"per[- ]point|every point|each point|at each|along", t) else \
            "snapshot" if _has(r"snapshot|once|each step|start of", t) else None
        if _has(r"\b(default|reset)\b", t):
            add(5, _call("reset_data_format", "Data format back to the configuration's lists", True))
        elif names and _has(r"\b(add|record|also|include)\b", t):
            if where:
                add(5, _call("set_data_format", "Record %s %s" % (", ".join(names), "at every point" if
                             where == "per_point" else "once per scan step"), True, add={where: names}))
            else:
                add(4, None, [_call("set_data_format", "Record %s at every point (per_point)" % ", ".join(names), True,
                                    add={"per_point": names}),
                              _call("set_data_format", "Record %s once per scan step (snapshot)" % ", ".join(names),
                                    True, add={"snapshot": names})])
        elif names and _has(r"\b(remove|delete|drop|stop recording|no longer)\b", t):
            lists = [where] if where else ["per_point", "snapshot"]
            add(5, _call("set_data_format", "Stop recording %s" % ", ".join(names), True,
                         remove={k: names for k in lists}))
        elif _has(r"\b(add|remove|change|set)\b", t):
            add(3, _call("get_data_format", "Show the data format lists and suggestions first (the attribute to add "
                                            "is needed as domain/family/member/attribute)"))
        else:
            add(4, _call("get_data_format", "Show what the NeXus files record (data format)"))
    # -- scan lists --
    if _has(r"scan (list|sequence|queue)|sequence of scans|several scans|one after the other", t):
        path = re.search(r"[\w./~\-]+\.json", str(text or ""))
        if path and _has(r"\b(load|open|read)\b", t):
            add(5, _call("load_scan_list", "Read the scan list %s" % path.group(), path=path.group()))
        elif path and _has(r"\bsave\b", t):
            add(4, None, [_call("load_scan_list", "(the steps to save are needed: build them first)",
                                path=path.group())])
        elif _has(r"\b(check|validate|verify|points?)\b", t):
            add(4, None, [_call("check_scan_list", "Check a scan list (the steps are needed)", steps=[])])
        elif dry:
            add(4, None, [_call("scan_list", "Dry run of a scan list (the steps are needed)", True, steps=[],
                                dry_run=True)])
        else:
            add(3, _call("list_scans", "Show the scans that can go into a scan list (set_beam between them)"))
    # -- motors --
    axis, spec = _axis_of(t, service)
    move = _has(r"\b(move|set|go|drive|put|change|bring|turn|rotate)\b", t)
    if axis and move and not scan:
        unit_pat = r"(mm|millimeters?|millimetres?|um|µm|microns?|micrometers?|micrometres?|deg|degrees?|ev)\b"
        connectors = {"and", "or", "then", "please", "now", "first"}
        match = (re.search(r"\bto\s+(%s)(?:\s*%s)?" % (NUMBER, unit_pat), t)
                 or re.search(r"(%s)(?:\s*%s)?\s*$" % (NUMBER, unit_pat), t))
        delta = re.search(r"\bby\s+(%s)(?:\s*%s)?" % (NUMBER, unit_pat), t)

        def _has_unknown_trailing_unit(m):
            if not m or m.group(2):
                return False
            rem = re.match(r"\s*([a-zµ°]+)", t[m.end():])
            return bool(rem and rem.group(1) not in connectors)

        def _norm_unit(u):
            s = (u or "").strip().lower().replace("µ", "u").replace("°", "deg")
            if s in ("mm", "millimeter", "millimeters", "millimetre", "millimetres"):
                return "mm"
            if s in ("um", "micron", "microns", "micrometer", "micrometers", "micrometre", "micrometres"):
                return "um"
            if s in ("deg", "degree", "degrees"):
                return "deg"
            if s == "ev":
                return "ev"
            return s

        def _convert(raw_val, spoken):
            if not spoken:
                return raw_val
            s = _norm_unit(spoken)
            a = _norm_unit(spec.get("unit") or "")
            if not a or s == a:
                return raw_val
            if s == "um" and a == "mm":
                return raw_val / 1000.0
            if s == "mm" and a == "um":
                return raw_val * 1000.0
            return None

        value = (_convert(float(match.group(1)), match.group(2))
                 if (match and not _has_unknown_trailing_unit(match)) else None)
        if value is not None and not delta:
            add(5, _call("write_attribute", "Move %s to %g %s (limits and anti-collision checked first)" % (
                axis, value, spec.get("unit", "")), True, device=spec["device"], attribute=spec["attribute"],
                value=value))
        else:
            choices = []
            now = _read(service, spec)
            step_val = (_convert(float(delta.group(1)), delta.group(2))
                        if (delta and not _has_unknown_trailing_unit(delta)) else None)
            if delta and step_val is not None and now is not None:  # relative: absolute target, to be confirmed
                if step_val < 0:
                    step = step_val
                else:
                    step = -step_val if _has(r"\b(down|back|backward|lower|minus|decrease)\b", t) else step_val
                choices.append(_call("write_attribute", "Move %s from %g to %g %s (by %+g)" % (
                    axis, now, now + step, spec.get("unit", ""), step), True, device=spec["device"],
                    attribute=spec["attribute"], value=round(now + step, 6)))
            choices.append(_call("read_attribute", "Only read where %s is now" % axis, device=spec["device"],
                                 attribute=spec["attribute"]))
            add(4, None, choices)
    elif axis and _has(r"\b(where|position|read|value|what is)\b", t):
        add(4, _call("read_attribute", "Read the position of %s" % axis, device=spec["device"],
                     attribute=spec["attribute"]))
    # -- photon energy --
    if _has(r"photon energy|\bhv\b|beam(line)? energy", t) and not scan and move:
        pe_m = (re.search(r"\b(?:to|at|=)\s*(%s)" % NUMBER, t)
                or re.search(r"(%s)\s*ev\b" % NUMBER, t))
        value = float(pe_m.group(1)) if pe_m else _number_after(t)
        try:
            pe = service.scan_manager.config["photon_energy"]
        except Exception:                               # noqa: BLE001
            pe = None
        if pe and value is not None:
            add(5, _call("write_attribute", "Set the photon energy to %g eV" % value, True, device=pe["device"],
                         attribute=pe["attribute"], value=value))
    # -- other parts of the beamline --
    if _has(r"vacuum|pressure|gauge|pump|valve", t) and not _has(r"\b(open|close)\b", t):
        add(3, _call("read_vacuum_overview", "Read the vacuum: valves, pumps and gauges"))
    if _has(r"preset|one[- ]key|transfer position|measurement position", t) and not _has(r"\bstop\b", t):
        add(3, _call("list_presets", "Show the one-key positions (then preset_plan, then go_preset)"))
    if _has(r"\b(can you|are you allowed|read[- ]only|allowed to act|agent control)\b", t):
        add(3, _call("get_status", "Show whether agents may act (read-only switch, agent control)"))
    if _has(r"^(help|what can you do|\?)", t):
        add(3, _call("get_acquisition_state", "Show the state of Data acquisition; ask the person what to do"))
    return sorted(out, key=lambda r: -r[0])


# ---- the answer -----------------------------------------------------------------------------------------------
def _option(number, call):
    return {"number": number, "meaning": call["meaning"],
            "next_call": {"tool": call["tool"], "arguments": call["arguments"]}, "acts": call["acts"]}


def _question(options):
    lines = ["I am not sure what you mean. Did you mean:"]
    lines += ["%d) %s" % (o["number"], o["meaning"]) for o in options]
    lines.append("%d) something else: please say it in other words" % (len(options) + 1))
    return "\n".join(lines)


def interpret(text, service=None):
    found = readings(text, service)
    if not found:
        common = [_call("get_acquisition_state", "Show the state of Data acquisition"),
                  _call("list_scans", "Show the scans that can be run"),
                  _call("get_scan_status", "Show the scan running or the last one")]
        options = [_option(i, c) for i, c in enumerate(common, 1)]
        return {"status": "not_understood", "request": text, "options": options, "ask_user": _question(options),
                "why": "no known words (scan names, setup, beam loss, data, format, stop, pause, a motor...). "
                       "Ask the person; do not guess."}
    best, call, choices = found[0]
    rivals = [r for r in found[1:] if r[0] >= best - 1 and (r[1] or r[2]) and
              (r[1] is None or call is None or (r[1]["tool"], r[1]["arguments"]) != (call["tool"], call["arguments"]))]
    if call is not None and not rivals:
        out = {"status": "clear", "request": text, "meaning": call["meaning"],
               "next_call": {"tool": call["tool"], "arguments": call["arguments"]}, "acts": call["acts"],
               "why": "one reading, well ahead of the others"}
        if call["acts"]:
            out["confirm_first"] = "%s? (yes / no)" % call["meaning"]
        return out
    calls, seen = [], set()
    for _, c, more in [(best, call, choices)] + rivals + [r for r in found[1:] if r not in rivals][:2]:
        for item in ([c] if c else []) + list(more):
            key = (item["tool"], repr(sorted(item["arguments"].items())))
            if key not in seen:
                seen.add(key)
                calls.append(item)
    options = [_option(i, c) for i, c in enumerate(calls[:5], 1)]
    return {"status": "unclear", "request": text, "options": options, "ask_user": _question(options),
            "why": "several readings are close, or an argument is missing: show these options to the person, then "
                   "make the next_call of the option chosen (an option that acts: it was chosen, no second question)"}
