# -*- coding: utf-8 -*-
"""Part 2 of the technical documents of ANTARES-srv: the user interface and the functions, and how to change them.

CHANGES OFTEN (owner, 2026-12-17): written so that a person WITHOUT AI help can change the layout of the windows,
add or remove a function, and make a new scan from the existing modules. Keep it up to date with every new
function: the recipes (what file, what key) and the catalogue of the current functions (section 9). The foundation
underneath is Part 1 (content_architecture.py), the AI assistant Part 3 (content_ai.py).
Blocks: see build_pdf.build()."""

META = {
    "file": "ANTARES-srv_Technical_2_User_Interface_EN.pdf",
    "title": "ANTARES-srv - Technical document, Part 2: User interface and functions",
    "author": "ANTARES beamline",
    "subject": "How the windows of Python Control and the Beamtime Assistant are described, how to change their "
               "layout, add or remove functions and make new scans from the existing modules",
    "cover_kicker": "SYNCHROTRON SOLEIL  ·  ANTARES BEAMLINE  ·  PART 2 OF 3",
    "cover_title": "User interface and functions: how to change them",
    "cover_subtitle": "ANTARES-srv technical document: the configuration files, the scan forms, new scans from the "
                      "existing modules, and the functions of today",
    "header": "ANTARES-srv – Part 2: User interface and functions",
    "header_right": "Version 3.0 · 17 December 2026",
    "footer": "Repository ANTARES-srv · docs/technical (Part 2 of 3)",
    "page": "Page",
    "toc": "Contents",
    "cover_blocks": [
        ("p", "This part is for the person who has to change the programs **without AI help**: move a device to "
              "another group, rename it, hide a panel, change a default value of a scan, add a parameter, open a "
              "new card, or make a new scan from the modules that exist. Most of these are edits of a JSON file "
              "followed by a restart; the rest are short, local edits of Python whose place is given here. Each "
              "recipe ends with the test to run."),
        ("table", (["Document", "Content", "Changes"], [
            ["Part 1: Architecture and hardware maintenance", "Layers, Tango, scan engine, data, safety, "
             "deployment, hardware changes", "Rarely"],
            ["**Part 2 (this one)**: User interface and functions", "How the windows are described and changed; "
             "new functions and scans from the existing modules; the functions of today", "With every new function"],
            ["Part 3: AI assistant and agent interfaces", "HTTP API, MCP, the agent, what SOLEIL must allow",
             "When the AI assistant is opened"],
            ["User guide (`docs/beamtime_assistant/USER_GUIDE.md`)", "How to use the windows during a beamtime",
             "With the windows"],
        ], [2.0, 3.0, 1.8])),
        ("note", "**Conventions.** Paths are relative to `programs/python_control` unless they start with "
                 "`programs/beamtime_assistant` or a top-level folder. Every JSON file explains its own keys in "
                 "`_comment` / `_<key>` entries: read them first, they are more precise than this summary."),
    ],
}

BLOCKS = [
    # ------------------------------------------------------------------ 1
    ("h1", "Before changing anything"),
    ("h2", "What can be changed where"),
    ("table", ["To change", "Where", "Kind of edit"], [
        ["Panels of the main panel: groups, devices, names, STOP buttons, pop-ups, hidden devices", "`config/layout.json`", "JSON"],
        ["One-key positions (Go to ...), their values and order", "`config/presets.json` (or *Edit* beside the button, staff)", "JSON / window"],
        ["One-key homing", "`config/homing.json` (or *Edit*, staff)", "JSON / window"],
        ["Pressure colours", "`config/vacuum.json`", "JSON"],
        ["Limits of values typed in the panels", "staff card *Motor limits* (`~/.antares_motor_limits.json`; defaults `config/motor_limits.json`)", "window / JSON"],
        ["Emergency targets", "`config/emergency.json`", "JSON"],
        ["Reading periods, layout tabs / windows, staff password, API", "`config/settings.json`", "JSON"],
        ["Scan axes, limits, default ranges, analyser, detectors, defaults of the functions", "`config/acquisition.json`", "JSON"],
        ["What the NeXus file records", "card *Data format* in Data acquisition", "window"],
        ["The fields of a scan form, their defaults, a new parameter", "`acquisition/scans.py` (the `fields` of the scan)", "Python, a list of dicts"],
        ["The cards of Data acquisition (which, order, texts, staff only) and the list on its left", "`config/acquisition_window.json`", "JSON"],
        ["A new scan", "`acquisition/scans.py` (a class) + `config/acquisition_window.json` (its card)", "Python (section 6) + JSON"],
        ["Beamtime Assistant: settings, ARPES viewer tools, scan templates", "`programs/beamtime_assistant/configs/assistant.json`", "JSON"],
        ["Beamtime Assistant: cards of the main panel", "`ui/main_panel.py` (`specs`)", "Python, a list"],
        ["Colours and fonts of every window", "`widgets/style.py`", "Python constants / Qt style sheet"],
        ["Size of everything on one screen", "`~/.antares_ui_scale` (e.g. `1.25`)", "one number"],
    ], [2.9, 2.7, 1.2]),
    ("h2", "Working rules"),
    ("ul", [
        "Edit in the repository (`~/ANTARES-srv` on the servers is a git checkout): `git diff` shows what changed and "
        "`git checkout -- <file>` undoes it.",
        "JSON has no comments: explanations are the keys starting with `_`, which the programs ignore. A missing "
        "comma breaks the file; check it with `python -m json.tool <file>` before restarting.",
        "Restart the program after an edit: the files are read at start-up.",
        "Try in simulation first: `cd programs/python_control && python main.py --simulate` (fake devices, nothing "
        "real moves); a scan: tick *Dry run* (lists every action, sends nothing).",
        "Run the test of the area changed (section 11), then on the beamline the read-only test if devices changed.",
        "Owner's rules: English only in the repository; numbers as `1234.5`; an entry in `CHANGELOG.md` for every "
        "change; merge into `main` and push.",
        "Never edit `programs/beamtime_assistant/src/beamtime_assistant/_vendor/` or `_apps/` (copies of "
        "QuickAlignment and ARPES viewer): change them upstream (Part 1).",
    ]),
    ("h2", "Text on the windows (owner's rules)"),
    ("ul", [
        "No long texts on the pages: explanations go into the **tooltip** (`setToolTip`, or the `help` of a scan "
        "field); only short warnings about the state stay visible.",
        "Short button names; one line per device; names from the COOX screens (\u201cV slits gap\u201d, \u201cM1A\u201d), "
        "the Tango name in the tooltip.",
        "Qt layouts only, never fixed coordinates; the windows must work from a laptop screen to the beamline screens.",
    ]),

    # ------------------------------------------------------------------ 2
    ("h1", "Main panel and its panels: config/layout.json"),
    ("shot", "01_main_panel.png", 1.0, "The main panel: the beamline map and one card per panel of `config/layout.json`."),
    ("h2", "How a panel is described"),
    ("p", "A panel is not programmed screen by screen. `config/layout.json` lists the panels (one card each on the "
          "main panel, in this order) and, per panel, its groups of devices. The program builds every line, value, "
          "Set field, command button and STOP from this description and from what it knows of each device "
          "(`data/interface.json`)."),
    ("code", "layout_json", "config/layout.json (excerpt)"),
    ("table", ["Key", "Meaning"], [
        ["panel `id`, `title`, `description`", "The card on the main panel and the page"],
        ["panel `kind`", "A page with its own code: `vacuum`, `prep`, `trend`, `homing` (else: groups of devices)"],
        ["panel `columns`; group `column`", "1 or 2 columns; 0 = left, 1 = right (the groups of a column are stacked)"],
        ["panel `staff`", "true: asks \u201cstaff only\u201d before opening"],
        ["group `devices`", "Tango names; `*` and `?` are wildcards. A device goes to the FIRST group that names it"],
        ["group `children`", "Sub-groups"],
        ["`readonly`", "Values only: no Set, no command, no ATK button"],
        ["`attrs`", "`{device: [attribute, ...]}`: show only these attributes of that device, in this order"],
        ["`hide_commands`", "Commands not shown as buttons in this group (`hide_commands_everywhere`: in every group but Homing)"],
        ["`stop`", "The large red STOP of the group: `{device, command}` (e.g. the StopAll of the state composer) or `{each: \"Stop\"}`"],
        ["`popup`", "true: not drawn in the panel; a button opens the group in its own window"],
        ["`presets`", "Id of a block of `config/presets.json`: one-key Go to buttons in the group"],
        ["`picture`, `picture2`", "An image of `assets/images` shown in the group"],
        ["`exclusive`, `option`", "Only the child group of the selected option is drawn (HU60 / HU256)"],
        ["`instructions`", "Id of a procedure of `config/homing.json` (Homing panel)"],
        ["`exclude` (top level)", "Devices never shown (with a reason); `elsewhere: true` = drawn by another part of the program"],
        ["`labels` (top level)", "The names shown instead of the Tango member name"],
    ], [2.2, 4.6]),
    ("h2", "Recipes"),
    ("table", ["Task", "Edit"], [
        ["Rename a device on every page", "`labels`: `\"i12-m-cx1/ex/sample-mt_st\": \"S-T\"`"],
        ["Move a device to another group", "Remove it from the old group's `devices`, add it to the new one (the first group naming it wins)"],
        ["Hide a device", "Add `{\"pattern\": \"<device>\", \"reason\": \"...\"}` to `exclude`"],
        ["Show only some attributes", "`\"attrs\": {\"<device>\": [\"position\", \"velocity\"]}` in its group"],
        ["Hide a command button", "`\"hide_commands\": [\"Init\"]` in the group"],
        ["A new group with its STOP", "Add `{\"id\", \"title\", \"stop\": {\"each\": \"Stop\"}, \"devices\": [...]}` to the panel's `groups`"],
        ["A group in its own window", "`\"popup\": true`"],
        ["Values only (no Set)", "`\"readonly\": true`"],
        ["Reorder the panels / groups", "Move the entries in their lists"],
        ["A new panel", "Add `{\"id\", \"title\", \"description\", \"columns\": 2, \"groups\": [...]}` to `panels`"],
        ["Remove a panel", "Delete its entry (its devices then appear in \u201cNot classified yet\u201d unless excluded)"],
    ], [2.2, 4.6]),
    ("p", "After an edit: `python tools/print_tree.py` writes the whole window tree to `docs/python_control/UI_TREE.md` "
          "(check where every device is), and the \u201cNot classified yet\u201d window of the main panel lists the "
          "devices that are in no group. A device that the programs do not know at all (not in `data/interface.json`: "
          "new hardware) is added in `config/tango_corrections.json` `add_devices` "
          "is a hardware change: Part 1, section 9."),
    ("shot", "06_chamber.png", 0.95, "Main Chamber Positions, built from its groups: one STOP per group, read value and new value + Set on each line, ATK right after the buttons."),
    ("h2", "The other files of the panels"),
    ("table", ["File", "What", "How"], [
        ["`config/presets.json`", "One-key positions: per block `axes` (device, attribute, unit, `hidden`), `order` (one axis at a time), `presets` (id, label, targets, `ask` a question first, `reference_only`)", "Copy a preset, change id, label and targets; `verified: false` until checked (the box says so)"],
        ["`config/homing.json`", "Homing texts (word for word from COOX) and the one-key steps that follow them", "Edit the numbers with *Edit* (staff); the text only after checking on the beamline"],
        ["`config/vacuum.json`", "Pressure colours: `good_below`, `warn_below` per device (`by_device`), per type (`by_type`), `default`", "Change the numbers"],
        ["`config/motor_limits.json`", "Default limits of typed values (`device/attribute`: min, max)", "The staff card *Motor limits* writes the person's values to `~/.antares_motor_limits.json`"],
        ["`config/emergency.json`", "STOP ALL MOTORS targets (device, command), CLOSE FRONT END, the confirmations", "Add / remove a target line"],
        ["`config/settings.json`", "Reading periods (`poll_*`), `ui_layout` (`tabs`: pages on the left; `windows`: one window per function), `staff_password`, `trend_tool`, API", "Change the value"],
    ], [1.7, 3.1, 2.0]),

    # ------------------------------------------------------------------ 3
    ("h1", "Data acquisition: the window"),
    ("shot", "20_acquisition.png", 0.9, "Data acquisition: Current optics, During scans, Data storage, the cards; the list of pages on the left."),
    ("h2", "The cards and the pages"),
    ("p", "The cards, their order and texts, and the list of pages on the left are described in "
          "`config/acquisition_window.json` (read by `config/acquisition_window.py`). A scan card takes its title and "
          "description from the scan class (`acquisition/scans.py`) unless the file gives its own."),
    ("table", ["Key", "Meaning"], [
        ["`cards`", "The cards in the order of the overview. `key`: a scan id of `acquisition/scans.py`, or `@analyser` (analyser front panel), `@custom` (Scan sequence), `@viewer` (Data viewer), `@format` (Data format)"],
        ["card `title`, `text`, `nav`, `facts`", "The title; the one line under it; the name in the list on the left; the small grey words at the bottom"],
        ["card `staff`", "true: shown only in staff mode (the header's *Staff mode*); put these cards last"],
        ["card `analyser`", "true: a measurement that drives the analyser: only one such window open at a time, and an *Add ...* button in the Scan sequence"],
        ["`sections`", "The list on the left, in order: `{\"title\", \"keys\": [...], \"staff\"}`; a card in no section goes to *Other*"],
    ], [1.6, 5.2]),
    ("table", ["Task", "Edit in config/acquisition_window.json"], [
        ["Reorder the cards", "Move the entries of `cards`"],
        ["Remove a card", "Delete its entry (the scan stays usable through the API and the Scan sequence)"],
        ["Make a card staff only, or open it to everyone", "`\"staff\": true` / delete `staff`"],
        ["Change a card's text or its name on the left", "`text`, `nav`"],
        ["A new section on the left", "Add `{\"title\": \"...\", \"keys\": [...]}` to `sections`"],
    ], [2.4, 4.4]),
    ("p", "A card naming a scan that does not exist is left out (said in the log); a file that cannot be read "
          "(a missing comma) gives the usual cards and the status bar of the window says why - check the file with "
          "`python -m json.tool config/acquisition_window.json`. Test: `tests/test_acquisition_window.py`."),
    ("h2", "The lines above the cards"),
    ("table", ["Line", "Code", "Settings"], [
        ["Acquisition mode", "`_mode_banner`", "`acquisition_mode` (`tango` / `direct`) in `config/acquisition.json`"],
        ["Current optics", "`_setup_row`", "`config/current_optics.py` (the choices and titles); the same setting as the Beamtime Assistant's"],
        ["During scans", "`_beam_row`, `_lock_rows`", "*Restart after beam loss*: `beam_loss`; *Keep intensity (M1A)*: `position_lock.m1a`; grouped *Keep sample point (drift)* + *Reference SPEM ...* box (visually separated from M1A): `position_lock.drift` (`offered` true by default)"],
        ["Data storage", "`_data_row`, `DataConnectionCard`", "`ruche_link` (`enabled`, `required`)"],
    ], [1.4, 1.7, 3.7]),

    # ------------------------------------------------------------------ 4
    ("h1", "Data acquisition: the scan forms"),
    ("shot", "22_acquisition_spem.png", 0.95, "A scan window: the run bar, the analyser now, the Analyser Setting, the scan's own fields in groups."),
    ("h2", "A form is built from its schema"),
    ("p", "A scan window is not drawn by hand. Each scan of `acquisition/scans.py` lists its `fields` (and `tables`); "
          "`ui/scan_page.py` (`ScanForm`) builds the form from them: a new field appears in the window, in the "
          "parameters remembered between sessions, in the API and in the checks, without any other edit. The analyser "
          "part (*Analyser Setting*: energy regions, detector window, DeflX) is common to the analyser scans "
          "(`REGION_COLUMNS`, `FIXED_MODE_FIELDS` at the top of `scans.py`)."),
    ("table", ["Key of a field", "Meaning"], [
        ["`key`", "Name of the parameter (in the saved parameters, the API, `params[...]` in the scan's code)"],
        ["`label`", "Text shown in the form"],
        ["`type`", "`number` (float), `int`, `bool` (check box), `choice` (drop-down of `choices`), `option` (drop-down that also accepts a typed value), `text`"],
        ["`default`", "The value of a new form; `None` = empty"],
        ["`group`", "The box the field is in (e.g. \u201cScan limits\u201d); fields of one group share a grid"],
        ["`help`", "Tooltip of the field (the place for explanations)"],
        ["`axis`, `part`", "From / to / step of one scanned axis on one line (made by `axis_row(...)`)"],
        ["`sets`", "For a `choice`: `{choice: {other key: value}}`, fills other fields when the choice changes"],
        ["`new_row`", "The field starts a new row of its group"],
    ], [1.4, 5.4]),
    ("code", "fields = [\n"
             "    {\"key\": \"m1a_from\", \"label\": \"M1A from (window: M1A now - 500)\", \"type\": \"number\",\n"
             "     \"default\": None, \"group\": \"M1A scan\"},\n"
             "    {\"key\": \"n_steps\", \"label\": \"Nb steps\", \"type\": \"int\", \"default\": 50, \"group\": \"M1A scan\"},\n"
             "    {\"key\": \"integration_s\", \"label\": \"Integration time (s)\", \"type\": \"number\", \"default\": 1.0,\n"
             "     \"group\": \"M1A scan\"},\n"
             "    {\"key\": \"use_cx0_diode\", \"label\": \"Result from the diode at CX0 (normal use); off = diode at C05\",\n"
             "     \"type\": \"bool\", \"default\": True, \"group\": \"M1A scan\"},\n"
             "]",
     "acquisition/scans.py - BeamlineAlignment.fields"),
    ("h2", "Recipes"),
    ("table", ["Task", "Edit"], [
        ["Change a default value (e.g. Nb steps 50 -> 40)", "The `default` of the field in `scans.py`. A person's last values are remembered (`~/.antares_scan_parameters.json`) and win over the default: delete that scan's entry there to see the new default"],
        ["Change a label or a tooltip", "`label` / `help` of the field"],
        ["Add a parameter", "Add a field to `fields`, then use `params[\"<key>\"]` in the scan's `check` / `plan`"],
        ["Remove a parameter", "Remove the field and its uses in `check` / `plan` (search the key in the file)"],
        ["A check before the start", "In the scan's `check(params, config)`: `raise ScanError(\"what is wrong\")`; the window shows the message and nothing starts"],
        ["Default range around the motor now", "`scan_half_range` in `config/acquisition.json` (per axis)"],
        ["SPEM axes and steps", "`spem.rough` / `spem.fine` (axes, steps, `before` moves)"],
        ["Focus scan optics and fast axes; focus precision", "`focus_optics`, `focus_y_axes`, `focus_precision`"],
        ["Axes offered for image scans", "`image_scan_axes`"],
        ["Detector window set before every analyser scan", "`detector_home`"],
        ["Size of the cuts kept for the Data viewer", "`live_data`"],
    ], [2.4, 4.4]),
    ("note", "Fields that a window treats in a special way (buttons beside them, values filled from the viewer) are "
             "named in `ui/scan_page.py`; search the field's key there before renaming it."),

    # ------------------------------------------------------------------ 5
    ("h1", "The modules a scan is made of"),
    ("p", "Every scan, whatever its window, is the same generic scan (`acquisition/generic.py`, as the SOLEIL "
          "ScanServer): a scan class only turns its form into a **Plan**. The engine then does everything else for "
          "it: the checks before the start (limits, anti-collision, file size, scan lock, beam shutter), the moves "
          "(DISABLE / OFF motors), the measurement, the NeXus file, the Data viewer, pause / stop, beam loss, the "
          "result file. A new scan written this way gets all of it."),
    ("table", ["Plan argument", "What it is", "Examples"], [
        ["`axes`", "0, 1 or 2 `generic.Axis(name, values)` (X slow, Y fast); `name` an axis of `motors.axes`, `\"DeflX\"` or `\"hv\"`", "SPEM: S-T x S-Z; Beamline Alignment: M1A"],
        ["`sensor`", "`\"mbs\"` the analyser; `\"mcp\"` the CX0 camera; `\"attributes\"` Tango attributes read after `dwell_s`; `\"detectors\"` the extras only", "Map/Cut: mbs; Beamline Alignment: attributes"],
        ["`regions`", "Analyser regions `[(n, region dict)]` (from the *Analyser Setting* table); `region_loop` `outside` (one region, then all its points) or `inside`", "Map/Cut: outside; Photon Energy: inside"],
        ["`keep`", "What is kept per point: `E vs K (image)`, `EDC`, `Total intensity`", ""],
        ["`attributes`", "For `sensor=\"attributes\"`: `{\"items\": {label: {device, attribute}}, \"prefix\", \"series_label\", \"result\"}`", "the photodiodes of `config/acquisition.json` `diodes`"],
        ["`extras`", "Read at every point besides the sensor (curves in the viewer, `data_NN` in the file)", "Beamline scan"],
        ["`outer`", "An outer loop: one item per sample position or photon energy (`say`, `moves`, `hv`, `regions`)", "Map/Cut positions; SigRay energies"],
        ["`before`", "Moves made once before the scan", "SPEM rough: the piezo to 150 / 150"],
        ["`tracking`", "A rotation keeping the sample point on the beam (QuickAlignment model)", "Motor scan on S-Rn"],
        ["`post`", "A function of the points giving a one-line result", "Beamline Alignment: the peak"],
        ["`says`", "Lines written in the scan log at the start", ""],
    ], [1.2, 3.8, 1.8]),
    ("p", "The view in the Data viewer is chosen by the scan class's `view`: `curve` (1D), `map` (constant-energy "
          "map / photon energy), `raster` (an image: SPEM, Focus), `cut` (one spectrum)."),

    # ------------------------------------------------------------------ 6
    ("h1", "Making a new scan"),
    ("p", "Example: a scan of one motor (M1A or the vertical slit gap) against the two photodiodes, read after an "
          "integration time. It is a class in `acquisition/scans.py`; it was run in simulation while this document "
          "was written (dry run and a real run on the fake devices)."),
    ("code", "class DiodeScan(Scan):\n"
             "    \"\"\"One motor against the two photodiodes.\"\"\"\n"
             "    id, title = \"diode_scan\", \"Diode scan\"\n"
             "    description = \"One motor moved step by step; the photodiodes C05 and CX0 read at every step.\"\n"
             "    uses_analyser = False                       # no analyser: VS.10 is not asked\n"
             "    fields = [\n"
             "        {\"key\": \"motor\", \"label\": \"Motor\", \"type\": \"choice\", \"choices\": [\"M1A\", \"V slit gap\"],\n"
             "         \"default\": \"M1A\", \"group\": \"Scan\"},\n"
             "    ] + axis_row(\"x\", \"Motor\", {\"from\": -100.0, \"to\": 100.0, \"step\": 10.0}, group=\"Scan\") + [\n"
             "        {\"key\": \"dwell_s\", \"label\": \"Integration time (s)\", \"type\": \"number\", \"default\": 1.0,\n"
             "         \"group\": \"Scan\"},\n"
             "    ]\n"
             "\n"
             "    def axis_names(self, config):               # the from / to / step line is named after the motor\n"
             "        return {\"x\": {\"field\": \"motor\", \"map\": None}}\n"
             "\n"
             "    def check(self, params, config):\n"
             "        if not params[\"x_step\"]:\n"
             "            raise ScanError(\"The step must not be 0\")\n"
             "\n"
             "    def count(self, params):\n"
             "        return len(frange(params[\"x_from\"], params[\"x_to\"], params[\"x_step\"]))\n"
             "\n"
             "    def plan(self, params, config, now):\n"
             "        values = frange(params[\"x_from\"], params[\"x_to\"], params[\"x_step\"])\n"
             "        diodes = {k: v for k, v in config[\"diodes\"].items() if isinstance(v, dict)}\n"
             "        return generic.Plan(self.id, [generic.Axis(params[\"motor\"], values)],\n"
             "                            sensor=\"attributes\", dwell_s=params[\"dwell_s\"],\n"
             "                            attributes={\"items\": diodes, \"prefix\": \"diode_\",\n"
             "                                        \"series_label\": \"Diode %s\", \"result\": \"diode_CX0\"})",
     "acquisition/scans.py - a new scan (example)"),
    ("h2", "The steps"),
    ("ul", [
        "**The class** in `acquisition/scans.py`, as above: `id` (unique), `title`, `description`, `fields`, `check`, "
        "`count`, `plan`. Copy the closest existing scan (BeamlineAlignment for a detector scan, MapCutScan for an "
        "analyser scan, RasterScan for an image) and change it.",
        "**Register it**: add an instance to `ALL` at the end of `scans.py` (`ALL = [..., DiodeScan()]`). The engine, "
        "the API and the MCP server know it from there (`scan_start(\"diode_scan\", ...)`).",
        "**Its card**: in `config/acquisition_window.json` add `{\"key\": \"diode_scan\", \"text\": \"...\"}` to "
        "`cards` (`\"staff\": true` for staff only; `\"analyser\": true` for an analyser scan) and its key to a "
        "section of `sections`. In the Scan sequence: `in_queue = True` in the class.",
        "**Try it**: `python main.py --simulate`, open the card, *Dry run* (the list of actions, nothing sent), then "
        "a real run on the fake devices; the Data viewer shows the curves.",
        "**Test it**: add a check to `tests/test_acquisition_modes.py` (a dry run of the new scan) and run the tests "
        "of section 11; then on the beamline a short run, and note it in `CHANGELOG.md`.",
    ]),
    ("h2", "Without a new window"),
    ("p", "Many measurements need no new scan at all: the **Motor scan** (staff) scans any one or two axes (motors, "
          "DeflX, hv) against the analyser; the **Beamline scan** (staff) scans any motors against any detectors - the "
          "analyser, the MCP, the photodiodes, any Tango attribute; the **Scan sequence** chains the scans; the API "
          "starts any scan with its parameters (Part 3). A new window is worth it for a measurement that is repeated "
          "often with the same few parameters."),
    ("h2", "The SOLEIL ScanServer"),
    ("p", "The points are made by this program. The COOX Passerelle sequences handed each Map/Cut line to the SOLEIL "
          "ScanServer; this is kept as an option (`scanserver.points_by` in `config/acquisition.json`, "
          "`acquisition/scanserver.py`, not verified). While the ScanServer runs a scan not started here, the "
          "measurement windows are locked."),

    # ------------------------------------------------------------------ 7
    ("h1", "The Data viewer"),
    ("shot", "30_viewer_map.png", 0.95, "The Data viewer: the constant-energy map on the left, the cut of the chosen point on the right, progress and log below."),
    ("p", "The Data viewer (`ui/viewer.py`, image widget `ui/imageview.py`) is a program of its own that reads the "
          "live files and result files only; it never moves anything. Its requests go to Data acquisition as short "
          "messages, which Data acquisition checks and runs:"),
    ("table", ["In the viewer", "Message / file", "Data acquisition does"], [
        ["*Go to ...* (the chosen point's motors)", "`goto:{moves}`", "Asks, then the step Go to position with every check of a scan"],
        ["*Next region (box)*, *Focus line*, then *Send parameters to scan*", "`range:{...}`", "Fills the SPEM or Focus window and shows it"],
        ["The cursor on a SPEM", "`viewer_cursor.json` (`livedata.write_cursor`)", "*Add viewer cursor* in Map/Cut reads it"],
        ["STOP SCAN", "`stop`", "Stops the scan"],
    ], [2.4, 2.0, 2.4]),
    ("p", "The orientation of the images follows ARPES viewer (`spatial_orientation`: SPEM with S-T / PI X across, "
          "S-Z / PI Y up; a Focus scan with the optic up). A new drawing tool: a button in `ViewerWindow`, the drawing "
          "mode in `imageview.py` (`set_draw`), and a message handled in `AcquisitionWindow` (search `range:`)."),

    # ------------------------------------------------------------------ 8
    ("h1", "The Beamtime Assistant's windows"),
    ("asset", "docs/beamtime_assistant/images/00_main_panel.png", 0.9, "The Beamtime Assistant's main panel: Data storage at the top, then the cards."),
    ("table", ["To change", "Where (programs/beamtime_assistant/...)"], [
        ["The cards of the main panel (title, text, order, which window)", "`src/beamtime_assistant/ui/main_panel.py`: the list `specs` (key, title, text, function that opens it)"],
        ["Hide the AI assistant card", "`ui.ai_assistant: false` in the settings (set on the servers by `site/sitecustomize.py`)"],
        ["The ARPES viewer tools shown while measuring", "`configs/assistant.json`: `arpes_viewer.tools`"],
        ["The buttons added to ARPES viewer", "`src/beamtime_assistant/viewer_side.py` (ARPES viewer itself is never edited here)"],
        ["What is hidden in QuickAlignment's windows", "`ui/workbench.py` (Samples & devices), `ui/targets.py` (Targets & positions)"],
        ["The Go to panel", "`ui/move_measure.py` (`GotoPanel`)"],
        ["Default settings (backend, data folder, optic, envelope ...)", "`configs/assistant.json` (each key explained in its `_comment`)"],
        ["Data acquisition", "Python Control's own window (sections 3-6): nothing to change in the Assistant"],
    ], [2.6, 4.2]),
    ("p", "The Assistant's own windows use Python Control's look (`ui/look.py` imports `widgets/style.py`). After a "
          "change of a window, update the user guide and its screenshots: "
          "`QT_QPA_PLATFORM=offscreen python src/beamtime_assistant/twin/screenshots.py`."),

    # ------------------------------------------------------------------ 9
    ("h1", "The functions of today"),
    ("p", "One line per function: where it is and what sets it. How to use each one is in the user guide; this table "
          "is the map for changing them. **Keep it up to date with every new function.**"),
    ("h2", "Scans"),
    ("table", ["Scan (id)", "Class / plan", "Settings"], [
        ["SPEM (`spem`)", "`SpemScan` (`RasterScan`): rough S-T x S-Z (piezo centred first) or fine PI X x PI Y; total and cut per point; time budget (fine)", "`spem`, `scan_half_range`, `time_budget`"],
        ["Focus (`focus`)", "`FocusScan`: ZP S or CAP S (slow) x S-Z / PI X / PI Y; recommended focus in the viewer (`acquisition/focus_finder.py`), *Refine*", "`focus_optics`, `focus_y_axes`, `focus_precision`"],
        ["Map/Cut (`map_cut`)", "`MapCutScan`: per sample position (table) and energy region, DeflX fixed (cut) or a range (map); positions from the motors or the viewer cursor; time budget (number of frames)", "`time_budget`, `analyser`"],
        ["Photon Energy (`photon_energy`)", "`PhotonEnergyScan`: hv steps, the analyser cut at each; energy window follows hv (`region_at`), gold Fermi-edge calibration option; exit slit follows hv", "`energy_dependent_scans`, `photon_energy_calibration`, `polarisation`"],
        ["Scan sequence (`@custom`)", "`QueuePage`: the scans with `in_queue`, photon energy / polarisation steps (`SetBeam`)", "-"],
        ["Beamline Alignment (`beamline_alignment`)", "`BeamlineAlignment`: M1A x the photodiodes; the peak reported", "`diodes`, `scan_half_range.M1A`"],
        ["Motor scan (`motor_scan`, staff)", "`MotorScan`: any 1-2 axes x the analyser; S-Rn / S-Rz keep the sample point", "`motors.axes`"],
        ["SigRay vs MCP (`sigray_mcp`, staff)", "`SigRayMcpScan`: PI X x PI Z x the MCP, optionally several photon energies", "`mcp`"],
        ["Beamline scan (`beamline_scan`, staff)", "`BeamlineScan`: any motors x any detectors; back to start / stay / maximum", "`motors.axes` (`staff` axes)"],
        ["Go to position (`goto_position`)", "`GoToPosition`: the viewer's Go to, with the checks of a scan", "-"],
    ], [1.6, 3.6, 1.6]),
    ("h2", "During scans and around them"),
    ("table", ["Function", "Code", "Settings (config/acquisition.json)"], [
        ["Restart after beam loss", "`acquisition/beam_watch.py`; `ScanRewind` in `generic._Runner`", "`beam_loss`"],
        ["Keep intensity (M1A from the photodiode), noted in the data", "`acquisition/position_lock.py` (`m1a_*`), `ScanContext.between_points`", "`position_lock.m1a`, `ask_above_h`"],
        ["Keep sample point (drift with a reference SPEM): grouped with *Reference SPEM ...*, separated from M1A; Normal / Beam clean / Beam damage modes & perpendicular boundary lines", "`position_lock.py` (`register`, `plan_region`, `plan_boundary_lines`, `solve_boundary_drift`), `ui/position_lock_dialog.py`, `ui/imageview.py`", "`position_lock.drift` (`offered` true by default)"],
        ["Long scan question (> 4 h)", "`ui/scan_page.py` `check_long_scan`", "`position_lock.ask_above_h`"],
        ["Time budget (Map/Cut, PI SPEM)", "`acquisition/time_budget.py`; row in `ui/scan_page.py`", "`time_budget.open`, `overhead_s`"],
        ["Scan timing records (to open more budgets later)", "`acquisition/scan_timing.py` (`python -m acquisition.scan_timing`)", "`scan_timing`"],
        ["Anti-collision, limits, file size", "`acquisition/preflight.py`, `generic.check`", "`collision_check`, `motors.axes.*.limits`, `max_2d_file_mb`"],
        ["No hand moves of the main chamber motors during a scan (panels, one-key, homing, API, Assistant); STOP passes", "`acquisition/scan_guard.py` (in `Scope`, `presets.py`, `homing.py`, `api/service.py`, the Assistant's `control/beamline.py`)", "`scan_guard` (devices, `allow_commands`)"],
        ["VS.10 asked before a beam scan", "`ui/scan_page.py` `check_beam_shutter`", "`beam_shutter`"],
        ["One scan at a time (srv11, srv12, Assistant)", "`acquisition/scan_lock.py`", "-"],
        ["Inputs greyed while a scan runs", "`ui/scan_input_lock.py`", "-"],
        ["What the NeXus file records", "`acquisition/data_format.py`, card Data format", "`nexus_file`"],
        ["Data connection", "`acquisition/ruche_link.py`, `DataConnectionCard`", "`ruche_link`"],
    ], [2.2, 2.8, 1.8]),
    ("h2", "Panels"),
    ("table", ["Function", "Code", "Settings"], [
        ["Panels built from groups", "`ui/pages.py`, `widgets/`", "`config/layout.json`"],
        ["Vacuum synoptic and chambers", "`ui/vacuum.py`", "`config/vacuum.json`"],
        ["One-key positions", "`acquisition/presets.py`, `motion.py`", "`config/presets.json`"],
        ["One-key homing (staff)", "`acquisition/homing.py`", "`config/homing.json`"],
        ["Motor limits (staff)", "`config/motor_limits.py`, `ui/motor_limits.py`", "`config/motor_limits.json`"],
        ["Trend", "`ui/trend.py`, `runtime/atk_trend.py`", "`config/trends/`, `trend_tool`"],
        ["Print / PDF of any page", "`widgets/printing.py`", "-"],
        ["Alarm emails", "`runtime/alarms.py`, `alarm_notifier.py`", "`config/alarm_names.json`, `alarm_rules.json`"],
    ], [2.2, 2.6, 2.0]),
    ("h2", "Switched off or waiting"),
    ("p", "Functions that exist but are not offered are switched off in configuration, so they can be toggled "
          "without code: time budgets of other scans (`time_budget.open`), the scans that change the photon energy "
          "with the zone plate (`energy_dependent_scans`), the alarm notifier (`alarm_rules.json`), the AI assistant "
          "card (`ui.ai_assistant`, Part 3); the drift correction can also be hidden by setting "
          "`position_lock.drift.offered` to false. A setting `verified: false` means not yet checked on the beamline: "
          "the windows say so."),

    # ------------------------------------------------------------------ 10
    ("h1", "Look and feel"),
    ("p", "Every window of both programs takes its colours, fonts and the look of its cards and buttons from "
          "`widgets/style.py`: colour constants at the top (`ACCENT`, `DANGER`, `READ_BG` ...) and one Qt style "
          "sheet, `SHEET`. A widget gets a style by its object name (`setObjectName(\"pageSub\")`) or a property; "
          "search the name in `SHEET`. The size of everything on one screen is `~/.antares_ui_scale` (or "
          "`ANTARES_UI_SCALE`), read by `run.sh`."),

    # ------------------------------------------------------------------ 11
    ("h1", "After a change: the checklist"),
    ("table", ["Change", "Run (in programs/python_control unless said)"], [
        ["`config/layout.json`, a panel", "`python tools/print_tree.py`; `QT_QPA_PLATFORM=offscreen python tests/test_ui_panels.py`"],
        ["One-key positions, homing", "`tests/test_presets_interlock.py`"],
        ["A scan, its fields, `config/acquisition.json`", "`tests/test_acquisition_modes.py`, `test_scan_window_fixes.py`, `test_scan_inputs.py` (and the test named after the function, e.g. `test_time_budget.py`)"],
        ["Data acquisition window, `config/acquisition_window.json`", "`tests/test_acquisition_window.py`, `test_ui_panels.py`, `test_tab_layout.py`"],
        ["`config/tango_corrections.json` (a new device)", "`tests/test_tango_corrections.py`; on the beamline `tools/readonly_test.py`"],
        ["Data viewer", "`tests/test_viewer.py`"],
        ["The API / MCP (a scan added)", "`python -m mcp_server.catalog --write`; `tests/test_catalog.py`"],
        ["Beamtime Assistant", "`python -m pytest` (in `programs/beamtime_assistant`)"],
        ["Screenshots of the documents", "`tests/test_ui_panels.py --shots`, `tests/test_viewer.py --shots`; the Assistant: `twin/screenshots.py`"],
        ["Any change", "`CHANGELOG.md` entry of the day; `HANDOFF.md` what is still to check; merge into `main` and push"],
    ], [2.2, 4.6]),
    ("p", "The full list of tests is in `CLAUDE.md` and `tests/README.md`. Long tests: "
          "`python devtools/timed.py python_control:<test file> --cwd programs/python_control -- python tests/<test file>` "
          "(from the top of ANTARES-srv) says the usual time and when a run is probably stuck. Update this part "
          "(`docs/technical/tools/content_ui.py`, then `python build_pdf.py ui`) when a function is added, removed "
          "or moved."),
]
