# -*- coding: utf-8 -*-
"""English text of the technical document. Blocks: see build_pdf.build()."""

META = {
    "file": "ANTARES_PythonVersion_Technical_Document_EN.pdf",
    "title": "ANTARES beamline interface - Python version - Technical document",
    "author": "ANTARES beamline",
    "subject": "Architecture, UI, Tango connection, read-only mode, comparison with COOX",
    "cover_kicker": "SYNCHROTRON SOLEIL  \u00b7  ANTARES BEAMLINE",
    "cover_title": "ANTARES interface \u2013 Python version",
    "cover_subtitle": "Technical document: architecture, UI, Tango connection and comparison with COOX",
    "header": "ANTARES interface \u2013 Python version \u2013 Technical document",
    "header_right": "Version 1.0 \u00b7 17 November 2026",
    "footer": "Prepared for the SOLEIL IT department (ICA) \u00b7 code: D:\\AntaresSupervision\\PythonVersion",
    "page": "Page",
    "toc": "Contents",
    "cover_blocks": [
        ("p", "This document describes the structure of the new Python interface of the ANTARES beamline "
              "(folder `PythonVersion`), which replaces the COOX supervision project for the beamline hardware. "
              "It is written for the SOLEIL IT department: it explains how the program is built, how the user "
              "interface is connected to the code and to Tango, how memory and connections are controlled, how "
              "the read-only mode protects the beamline, and how each function relates to the former COOX "
              "screens. Every part gives short excerpts of the real source code."),
        ("table", (["Item", "Value"], [
            ["Program", "ANTARES interface, Python version (`PythonVersion`)"],
            ["Technology", "Python 3 (3.14.7 on the operation PC), PyQt5, PyTango 10.3.2, numpy; matplotlib for the stage drawing"],
            ["Size", "about 16,000 lines of Python in 73 files; no compiled part"],
            ["Replaces", "the COOX project of the beamline (`COOXVersion`) for hardware display and control"],
            ["State on 17 Nov 2026", "read-only use on the real ANTARES Tango system verified (12 Nov 2026); "
                                     "nothing has been written or sent to the beamline yet"],
            ["Audience", "SOLEIL IT department (ICA), beamline staff"],
        ], [1, 3.2])),
        ("note", "**Conventions.** Code excerpts are copied from the sources and shortened; `...` marks removed lines. "
                 "Paths are relative to the `PythonVersion` folder. Screenshots come from the automatic tests: they are "
                 "rendered off-screen with the **simulation backend** (fake devices), where the tests unlock control, "
                 "which is why some show \u201cCONTROL ENABLED\u201d. The program itself always starts read-only."),
    ],
}

BLOCKS = [
    # ------------------------------------------------------------------ 1
    ("h1", "Introduction"),
    ("h2", "Purpose of this document"),
    ("p", "The ANTARES beamline has been operated through a COOX supervision project: a set of screens, built in "
          "the COOX graphical editor, that display and drive the Tango devices of the beamline. The Python version "
          "keeps the functions of these screens but rebuilds the program around a small number of explicit rules: "
          "one door to Tango, a read-only mode that is on by default, windows that read only while they are open, "
          "separate programs for control, acquisition and data display, and a description of the interface in "
          "readable JSON files."),
    ("p", "This document answers the questions an IT department usually asks about such a program:"),
    ("ul", [
        "How is the program structured, and where is each responsibility in the code? (sections 2 and 4)",
        "What does the operator see, and how is a window built from configuration files? (section 3)",
        "How are memory, threads and Tango connections kept under control? (section 5)",
        "How is the beamline protected: read-only mode, confirmations, audit log, emergency actions? (section 6)",
        "How does the program talk to Tango, and what was learned on the real system? (section 7)",
        "What changes compared with COOX, and which COOX screen does each function come from? (sections 11 and 12)",
    ]),
    ("h2", "Background: from COOX to Python"),
    ("p", "The COOX project is stored in undocumented binary files (`.view`, `.cbvi`, `.cview`, `.cbus`, `.lay`, "
          "`.eng`). The Python version does not copy the COOX screens pixel by pixel. Instead, a one-time extraction "
          "step (`extract/`) reads the COOX files and writes what the interface needs - devices, equipment, valve "
          "connections, chamber drawings and names - to `data/interface.json`. The panels are then described in "
          "`config/layout.json` and built at run time with Qt layouts. The COOX project is needed only to rebuild "
          "this data; the Python folder can be copied alone to another PC."),
    ("h2", "Current status"),
    ("table", ["Area", "Status", "Evidence"], [
        ["All windows, panels and child windows", "Verified in simulation", "`tests/test_ui_panels.py`, 81 checks (off-screen)"],
        ["Data viewer (2D cuts, maps, SPEM images)", "Verified in simulation", "`tests/test_viewer.py`, 28 checks, real image size 800 x 983"],
        ["Layout, interlock, one-key positions, emergency, agent rules", "Verified in simulation", "`tests/test_presets_interlock.py`, 43 checks"],
        ["Tango read, write, commands, type conversion, both read-only locks", "Verified with real PyTango 10.3.2 and local test devices", "`tests/test_tango_backend.py`, 49 checks"],
        ["MCP protocol and generated API reference", "Verified", "`tests/test_catalog.py`, 10 checks"],
        ["Reading on the real ANTARES Tango system", "**Verified 12 Nov 2026**", "206 devices tested, 177 fully correct; the others are not used by the interface or were removed"],
        ["ATKPanel, Jive, Astor started from the program", "**Verified 12 Nov 2026**", "`logs/atk_test/`"],
        ["Read-only monitoring of a running COOX map measurement", "**Verified 12 Nov 2026**", "`logs/acquisition_monitor/`"],
        ["Writes, commands, motors, emergency actions, MBS acquisition, NeXus recording", "**Not done yet**", "planned step by step (section 14)"],
    ], [2.4, 1.6, 2.6]),
    ("h2", "Key figures"),
    ("tiles", [("16 000", "lines of Python, 73 files"), ("206", "Tango devices known to the interface"),
               ("113", "equipment items (valves, pumps, gauges...)"), ("3 + 1", "programs: main panel, acquisition, viewer + MCP server"),
               ("1", "door to Tango: `tango_access/gateway.py`"), ("2", "independent read-only locks"),
               ("34", "MCP tools (10 of them act)"), ("211", "automatic checks in 5 test scripts")]),
    ("h2", "Glossary"),
    ("table", ["Term", "Meaning in this document"], [
        ["COOX", "The former supervision project of the beamline: screens made in a Java graphical editor, stored in binary files"],
        ["Passerelle sequence", "A COOX workflow (`.moml` file) that runs a scan, a homing or a predefined position"],
        ["Device / attribute / command", "Tango notions: a device (e.g. `i12-m-cx1/ex/pi`) has attributes (values) and commands"],
        ["Set-point", "An attribute the operator can change (“new value + Set”)"],
        ["State composer", "A Tango device that groups motors; its `StopAll` is used by the group STOP buttons"],
        ["Gateway", "The single object through which the program reads and acts (`tango_access/gateway.py`)"],
        ["Read-only switch", "`read_only` in `config/settings.json` and the “Read-only” box in every header"],
        ["ATKPanel, Jive, Astor", "SOLEIL Java tools: generic device panel, Tango database browser, device-server manager"],
        ["MBS", "The electron analyser; its LabVIEW program is the Tango device `i12-m-cx1/ex/mbs`"],
        ["MCP", "Model Context Protocol: how an AI agent calls the tools of the program"],
        ["Simulation backend", "Fake devices used for tests and screenshots; nothing is connected to Tango"],
    ], [1.6, 5]),

    # ------------------------------------------------------------------ 2
    ("h1", "Overall architecture"),
    ("h2", "Design principles"),
    ("ul", [
        "**One door to the hardware.** Every read and every action goes through one object, the `Gateway`. No widget, "
        "scan or API call imports PyTango; only `tango_access/backend_tango.py` does.",
        "**Safe by default.** The program starts read-only. Unlocking needs a setting *and* an action in the window, "
        "and every write still asks for confirmation.",
        "**Configuration, not code, describes the interface.** Panels, groups, names, the STOP of each group and the "
        "devices that are hidden are in `config/layout.json`; safety settings in `config/settings.json`.",
        "**Read only what is shown.** A window subscribes to its values when it opens and unsubscribes when it "
        "closes; idle Tango connections are released.",
        "**Separate programs.** Control panels, data acquisition and data display run in separate processes and "
        "share no memory: a problem in one cannot freeze the others.",
        "**Closing never acts.** Stopping, closing or crashing the program sends nothing to the beamline.",
        "**Testable without a beamline.** A simulation backend with fake devices lets every window and scan be "
        "tested off-screen.",
    ]),
    ("h2", "Layers inside one program"),
    ("fig", "architecture.png", 0.9, "Figure 1 - The layers of one process. Arrows show who calls whom; the red layers are where the read-only switch is enforced."),
    ("table", ["Layer", "Files", "Responsibility"], [
        ["UI", "`ui/*.py`, `widgets/*.py`", "Windows, pages, device tables, buttons. Never calls Tango, never blocks on the network."],
        ["Scope", "`widgets/base.py`", "Per page: subscriptions to values, enabling / disabling controls with the switch, confirmation boxes."],
        ["Poller", "`tango_access/poller.py`", "Background reading of every subscribed value; results go back to the window thread through a Qt signal."],
        ["Gateway", "`tango_access/gateway.py`", "The single door: read-only switch, exclusive groups (HU60 / HU256), audit log, read-error log."],
        ["Backend", "`tango_access/backend_tango.py`, `backend_sim.py`", "PyTango (or fake devices): proxies, timeouts, type conversion, a second read-only lock."],
        ["Services", "`acquisition/`, `runtime/emergency.py`, `api/`", "Scans and one-key positions, emergency actions, the HTTP API and MCP server. All go through the Gateway."],
        ["Data", "`data/interface.json`, `config/*.json`", "What exists (from COOX) and how it is shown (hand-written)."],
    ], [1, 2.1, 4]),
    ("h2", "Process model"),
    ("fig", "processes.png", 0.92, "Figure 2 - The programs of the interface. Each has its own memory; they communicate through Tango and through files."),
    ("table", ["Program", "Started by", "Talks to Tango", "Local API"], [
        ["Main panel `ANTARES.pyw`", "double-click, shortcut", "yes (own Gateway and Poller)", "127.0.0.1:8765"],
        ["One panel alone `apps/*.pyw`", "double-click", "yes", "8765 if free"],
        ["Data acquisition `Data_Acquisition.pyw`", "double-click or the main panel", "yes (own Gateway, Poller, scan engine)", "127.0.0.1:8766"],
        ["Data viewer `Data_Viewer.pyw`", "each scan window", "**never** (reads result files only)", "-"],
        ["MCP server `python -m mcp_server`", "the MCP client (agent)", "yes, through `api/service.py`", "stdio"],
        ["ATKPanel, Jive, Astor (Java)", "buttons of the panels", "directly (outside this program)", "-"],
    ], [2.2, 1.7, 2.1, 1.2]),
    ("h2", "Source tree"),
    ("table", ["Folder", "Content"], [
        ["`ui/`", "Windows and pages: start-up (`app.py`), window classes (`windows.py`), panels (`pages.py`), vacuum, trend, acquisition, Data viewer"],
        ["`widgets/`", "Building blocks: `Scope`, value fields, state chips, Set fields, STOP buttons, device table, style sheet"],
        ["`tango_access/`", "The only code that talks to the control system: Gateway, backends, poller, interlock, error classification"],
        ["`acquisition/`", "Scan engine, the five scans, one-key positions, analyser interface, live data for the viewer"],
        ["`config/`", "Settings, layout, emergency list, presets, homing texts, acquisition names, pressure limits, Tango corrections"],
        ["`extract/`", "Reader of the COOX binary files and builder of `data/interface.json` (run once)"],
        ["`api/`, `mcp_server/`", "HTTP API and MCP server for agents, generated reference `mcp_server/API.md`"],
        ["`runtime/`", "Crash guard, launcher, single instance, emergency manager, ATK / Jive / Astor launchers"],
        ["`tools/`, `tests/`", "Read-only connection tests, ATK test, acquisition monitor; automatic test scripts"],
        ["`stage_model/`", "Copy of the core of ANTARES-stage-alignment (stage drawing of the main chamber)"],
    ], [1.3, 5]),
    ("h2", "Start-up sequence"),
    ("p", "Every launcher (`.pyw` file, `main.py`, `apps/*.pyw`) ends in the same function, `ui/app.py: run()`. The "
          "order matters: logging and the crash guard first, then the settings, then the single-instance check, "
          "and only then the Gateway, which decides read-only or not before any window exists."),
    ("code", "app_run", "ui/app.py (shortened)"),

    # ------------------------------------------------------------------ 3
    ("h1", "User interface design"),
    ("h2", "Principles"),
    ("p", "The first version of the Python interface copied the COOX screens with absolute positions; it was "
          "rejected by the beamline because items overlapped and the screens were hard to read. The current design "
          "keeps every COOX function but follows these rules:"),
    ("ul", [
        "**Windows, not tabs.** Every function is a window opened by a push button. A window opened from another one is "
        "its child and closes with it.",
        "**Qt layouts, never fixed coordinates.** Pages are grids and cards that adapt to the window size and the screen "
        "resolution (high-DPI scaling enabled).",
        "**One line per device.** Name, state, the read value and, for a set-point, an input field with `Set`, then "
        "commands and `ATK`. All read values have the same width (120 px) and are right-aligned.",
        "**Names from the COOX screens** (\u201cV slits gap\u201d, \u201cM1A\u201d); the Tango name is in the tooltip.",
        "**One red STOP per group,** larger than the other buttons, instead of a Stop on every line.",
        "**Two emergency buttons** (`STOP ALL MOTORS`, `CLOSE FRONT END`) at the right of the title bar of every window that "
        "can move a motor, and only there.",
        "**The state of the program is always visible:** data source (SIMULATION / Tango host), READ-ONLY or CONTROL "
        "ENABLED, in the header of every window.",
    ]),
    ("h2", "Main panel"),
    ("shot", "01_main_panel.png", 1.0, "Figure 3 - Main panel: beamline map (upstream to downstream; sector valves are clickable) and one card per panel. Header: data source, read-only state, emergency buttons."),
    ("p", "The beamline map shows the chambers from the front end to the experimental chamber with the drawings "
          "taken from COOX, and the sector valves between them, coloured by state. A click on a valve opens a small "
          "Open / Close window that states which two chambers it connects; a click on a chamber opens its vacuum "
          "details. The cards below open the panels in a fixed order. The status bar shows how many values are being "
          "read and how many Tango connections are kept."),
    ("h2", "A panel is described in JSON"),
    ("p", "A panel is not programmed screen by screen. `config/layout.json` lists the panels and, per panel, the groups "
          "and the devices (wildcards allowed). Options decide the STOP of the group, a pop-up window, read-only groups, "
          "the attributes shown, pictures, one-key positions, and exclusive options (HU60 / HU256). A device goes to the "
          "first group that names it; a device that is neither placed nor excluded appears in a \u201cNot classified "
          "yet\u201d window, so nothing from COOX can be lost silently."),
    ("code", "layout_json", "config/layout.json (excerpt)"),
    ("p", "The resulting tree of all windows is printed to `docs/UI_TREE.md` by `python tools/print_tree.py`. The main "
          "panel builds its cards from the same file:"),
    ("code", "panel_card", "ui/windows.py (excerpt)"),
    ("h2", "Device tables and controls"),
    ("shot", "06_chamber.png", 0.95, "Figure 4 - Main Chamber Positions: optics on the left, sample stage on the right. One STOP per group; read value and new value + Set on each line; ATK right after the buttons."),
    ("table", ["Widget", "File", "Behaviour"], [
        ["`StateChip`, `ValueField`, `PressureField`", "`widgets/indicators.py`", "Show state and values; long texts elided with the full value in the tooltip; pressures coloured by limits and Tango alarm quality"],
        ["`SetEntry`", "`widgets/controls.py`", "Input field + Set beside the read value. Enter or Set opens the confirmation box (current -> new)"],
        ["`CommandButton`", "`widgets/controls.py`", "One Tango command, after confirmation; stop-like commands are red and sent at once"],
        ["`StopButton`", "`widgets/controls.py`", "The one red STOP of a group: `StopAll` of the group and `Stop` of its devices, no confirmation"],
        ["`AtkButton`", "`widgets/controls.py`", "Opens ATKPanel for the device, read-only (`-ro`) while the program is read-only"],
        ["`DeviceTable`", "`widgets/device_table.py`", "Several devices as one grid: columns line up, one row per value"],
    ], [1.8, 1.6, 3.6]),
    ("h2", "Vacuum"),
    ("shot", "02_vacuum.png", 1.0, "Figure 5 - Vacuum synoptic, laid out after the COOX \u201cVacuum Synoptic\u201d: chambers in three rows, valves between them, pumps and gauges with coloured pressures."),
    ("p", "The vacuum panel is organised by chamber, not by device type. Each chamber box has the same height; "
          "\u201cDetails\u201d opens one chamber with every valve, pump and gauge. Pressure colours come from "
          "`config/vacuum.json` (green below `good_below`, yellow below `warn_below`, red above), per device, per type "
          "or by default; the Tango alarm quality also counts. COOX only used the Tango alarm quality; the numeric "
          "limits are new and are still starting values to be adjusted by the beamline."),
    ("shot", "12_valve_dialog.png", 0.45, "Figure 6 - Valve window: which two chambers the valve connects, its state, Open and Close (each asks for confirmation)."),
    ("h2", "Other panels"),
    ("table", ["Panel", "Content"], [
        ["Prep chamber sample stage", "PREVAC manipulator: COOX drawings of the axes and positions, X / Y / R1 / Z, one-key positions (one axis at a time, in a fixed order)"],
        ["Undulator", "Machine values (read only), beamline energy with the monochromator energy beside it, undulator in use (HU60 or HU256, only one shown and allowed)"],
        ["Beamline optics", "Mirror M1 (temperature and cooling in their own windows), slits, Wolter mirrors, monochromator"],
        ["Main Chamber Positions", "Zone plate, OSA, capillary, pinhole; sample stage, piezo stage, sample temperature; live stage drawing"],
        ["Trend", "A new window at each click; two Y axes with unit rules, log / linear, CSV and JSON export; its own reader thread"],
        ["Homing (staff only)", "One button per equipment: the COOX instructions word for word, and the motors concerned"],
        ["Jive, Astor", "The SOLEIL Java tools, started read-only while the program is read-only"],
    ], [1.7, 5]),
    ("shot", "03_prep.png", 0.85, "Figure 7 - Prep chamber: the PREVAC drawings come from the COOX project; the one-key positions list every move and ask before starting."),
    ("h2", "Data acquisition and Data viewer"),
    ("p", "Data acquisition is a separate program with seven cards: Map/Cut, Photon Energy, SPEM, Focus, Beamline "
          "Alignment, Custom scan list and Data storage. Only one of the four analyser measurements can be open at a "
          "time, so that two forms never send different settings to the analyser. Scan windows hold no data: each one "
          "opens its own Data viewer, a third program that only reads files."),
    ("shot", "21_acquisition_map_cut.png", 0.95, "Figure 8 - Map/Cut scan window: control bar, \u201cAnalyser now\u201d (live), analyser settings sent by the scan, stage now and the positions to measure."),
    ("shot", "30_viewer_map.png", 0.95, "Figure 9 - Data viewer: on the right the 2D cut (angle x kinetic energy) of one point, growing during integration; on the left the constant-energy map. Progress and log below."),

    # ------------------------------------------------------------------ 4
    ("h1", "Connection between the UI and the code"),
    ("h2", "The Scope: what a page gives to its widgets"),
    ("p", "Each page (or dialog) owns a `Scope`. Widgets never hold a reference to Tango; they ask their Scope to watch "
          "a value or to send an action. The Scope keeps the list of its subscriptions and of its controls, so that "
          "everything a page started can be ended in one call when the window closes."),
    ("code", "scope_subscribe", "widgets/base.py (shortened)"),
    ("h2", "Read path"),
    ("fig", "read_path.png", 0.92, "Figure 10 - A value goes from Tango to a widget without the window thread ever waiting on the network."),
    ("p", "Values are identified by a key (`attr|device|attribute` or `state|device`). A background loop groups the "
          "subscribed keys by device and gives each device to a worker of a thread pool (8 workers by default). A "
          "device is never read twice at the same time, and a device that fails is left alone for 20 s "
          "(`retry_failed_after_s`) so that a few dead devices do not slow down the others. The result comes back "
          "through a Qt signal, which Qt delivers in the window thread; only there are widgets touched."),
    ("code", "poller", "tango_access/poller.py (shortened)"),
    ("h2", "Write path"),
    ("fig", "write_path.png", 0.92, "Figure 11 - A write passes a confirmation box and two independent locks; each refusal is logged and nothing is sent."),
    ("code", "scope_write", "widgets/base.py - Scope.write (shortened)"),
    ("h2", "Controls follow the read-only switch"),
    ("p", "Every widget that can act registers itself with its Scope. When the switch or an exclusive group changes, "
          "the Gateway notifies the Scopes, which enable or disable their controls and update the tooltip with the "
          "reason. A disabled button is only a convenience: if one slipped through, the Gateway would still refuse."),
    ("code", "register_control", "widgets/base.py (shortened)"),
    ("h2", "Threads"),
    ("table", ["Thread", "Created by", "Does"], [
        ["Window thread (Qt)", "`QApplication`", "All widgets; never waits for Tango"],
        ["Poller loop", "`Poller.__init__`", "Every `poll_period_s` (2 s): decides which devices to read, releases idle connections"],
        ["Poller pool (8)", "`ThreadPoolExecutor`", "Reads devices; results sent by Qt signal"],
        ["Emergency worker", "`EmergencyManager`", "Serves the priority queue; sends up to 16 stop commands in parallel"],
        ["Scan worker", "`ScanManager` (acquisition only)", "Runs one scan or one scan list; events to the window through a Qt signal"],
        ["Trend sampler", "each `TrendWindow`", "Samples the curves of that window; stopped when it closes"],
        ["HTTP server", "`api/http_server.py`", "Serves the local API; goes through the same Gateway"],
    ], [1.6, 2.0, 3.6]),
    ("h2", "Adding a function: the checklist"),
    ("p", "Because the parts are separated, adding a function always touches the same places, in this order:"),
    ("ul", [
        "a device or group: `config/layout.json` only (then `python tools/print_tree.py`);",
        "a new kind of widget: `widgets/`, registered with the Scope if it acts;",
        "the same function for agents: `api/service.py`, `api/http_server.py` and `mcp_server/server.py` (add the tool to "
        "`ACTING` if it acts), then `python -m mcp_server.catalog --write`; `tests/test_catalog.py` fails while the reference is out of date;",
        "a check in the matching test script.",
    ]),

    # ------------------------------------------------------------------ 5
    ("h1", "Memory and resource control"),
    ("h2", "Read only what is shown"),
    ("fig", "memory.png", 0.95, "Figure 12 - A window reads its devices only while it is open; its Tango connections are released a minute after it closes."),
    ("p", "The program reads a value only while a window shows it. With only the main panel open, the program reads the "
          "states of the sector valves of the beamline map; opening the vacuum panel adds its pumps and gauges; closing "
          "it removes them again. The main panel status bar shows the live count: windows, values, devices, connections."),
    ("h2", "Window life cycle"),
    ("p", "Windows are created with `WA_DeleteOnClose`, so Qt frees the C++ objects when they close. Before that, "
          "the window closes its child windows and releases its page: every subscription and every read-only listener "
          "of the page is removed. A test opens and closes every panel 12 times: the number of widgets and the memory "
          "of the process do not grow (113 widgets and 99 MB before and after)."),
    ("code", "window_close", "ui/windows.py (shortened)"),
    ("h2", "Tango connections"),
    ("p", "The backend keeps one `DeviceProxy` per device, created on first use with a 3 s timeout. Each poll cycle "
          "the poller asks the backend to drop the proxies of devices that no open window shows and that were not used "
          "for `release_connections_after_s` (60 s). Cached attribute configurations and command lists of those devices "
          "are dropped at the same time."),
    ("code", "backend_proxy", "tango_access/backend_tango.py (shortened)"),
    ("h2", "Large data: analyser images"),
    ("p", "The MBS analyser image (`Image32`) is 800 angles x 983 energies, about 3.1 MB as float32, and it is re-read "
          "about once a second during an acquisition. It never goes through JSON or the window thread of the control "
          "program:"),
    ("ul", [
        "the cut being integrated is written to `scan_results/_live/frame.npy` (full size, overwritten);",
        "at the end of a point the cut is binned to at most 200 x 500 (map) or 60 x 200 (SPEM), i.e. 0.4 MB or 48 kB, and "
        "written to `cut_00012.npy`; the record in `live.jsonl` carries only the file name and the axes `[first, step, n]`;",
        "files are written to a temporary name and renamed, so the viewer never reads half a file;",
        "the control program keeps no images in memory; the viewer applies gamma through a 256-entry colour table instead "
        "of a second copy of the image; percentiles for the colour scale use at most 200,000 values.",
    ]),
    ("code", "livedata", "acquisition/livedata.py (shortened)"),
    ("h2", "Separate processes and single copies"),
    ("p", "The main panel, Data acquisition and the Data viewer are separate processes: the scan engine and the large "
          "arrays live only in the programs that need them, and the operating system frees everything when one closes. "
          "Each program runs only once: a second start finds the first one through a local named pipe, brings it to the "
          "front and exits (Trend windows excepted)."),
    ("code", "single_instance", "runtime/single_instance.py (shortened)"),

    # ------------------------------------------------------------------ 6
    ("h1", "Read-only mode and safety"),
    ("safe", "**Status:** all use on the real beamline so far has been read-only. The read-only switch is on by default "
             "and is the first thing checked before anything can be sent. This section describes how it is enforced."),
    ("h2", "The switch and its settings"),
    ("table", ["Setting in config/settings.json", "Default", "Meaning"], [
        ["`read_only`", "`true`", "No command, no attribute write, no real scan, no emergency command"],
        ["`allow_unlock_in_ui`", "`false`", "The \u201cRead-only\u201d box in the header cannot be unticked"],
        ["`agent_control_enabled`", "`false`", "The HTTP API and the MCP server can read and dry-run, never act"],
    ], [2.2, 0.8, 4]),
    ("code", "settings_json", "config/settings.json (main keys; comments added here)"),
    ("p", "The command line can only add safety: `--read-only` forces read-only and forbids unlocking, whatever the file "
          "says. `ANTARES_Tango_ReadOnly.pyw`, the read-only test tools and the acquisition monitor always use it."),
    ("code", "settings_cli", "config/settings.py"),
    ("p", "To act, three things are therefore needed: `allow_unlock_in_ui: true` in the file, the operator unticking "
          "\u201cRead-only\u201d (a warning box asks to confirm, naming the REAL beamline), and then a confirmation for each "
          "action. Every new start is read-only again."),
    ("h2", "Two independent locks"),
    ("p", "**Lock 1** is the Gateway: `command()`, `write_attribute()` and `emergency_command()` raise `ReadOnlyError` "
          "before anything is sent. **Lock 2** is in the Tango backend: it refuses on its own unless a function installed "
          "by the Gateway says writes are allowed. A backend created without a Gateway - a test script, an interactive "
          "session - is therefore read-only by construction."),
    ("code", "gateway_guard", "tango_access/gateway.py (shortened)"),
    ("code", "backend_guard", "tango_access/backend_tango.py (shortened)"),
    ("h2", "Confirmations"),
    ("table", ["Action", "Confirmation", "Notes"], [
        ["Set a value", "Always (default answer No)", "Box shows device, current value and new value"],
        ["Command button", "Always", "Except stop-like commands (Stop, Abort, EndRecording)"],
        ["STOP of a group", "None, sent at once", "Ends a running one-key position first"],
        ["One-key position", "Box lists every move (current -> target)", "Moves one axis at a time; Carroussel also asks if the manual valve is open"],
        ["STOP ALL MOTORS", "None, sent at once", "18 stop commands in parallel"],
        ["CLOSE FRONT END", "Asked once", "The beam is cut for the whole beamline"],
        ["Turn read-only off", "Warning box", "Only if `allow_unlock_in_ui` is true"],
        ["Start a scan", "Box lists all settings", "\u201cSettings complete: start\u201d / \u201cGo back\u201d (default)"],
    ], [1.6, 2.0, 3.2]),
    ("h2", "Audit trail"),
    ("p", "Every attempt to act is written to `logs/actions.log`: `REFUSED` (by the switch, an interlock or the backend "
          "lock), or `SENT` followed by `OK` or `FAILED` with Tango's answer; emergency actions are marked `EMERGENCY`. "
          "Every failed read is written once to `logs/tango_read_errors.log` (again only when the cause changes) with "
          "`RECOVERED` when it works again. Log files rotate at 2 MB."),
    ("code", "actions_log", "logs/actions.log"),
    ("h2", "Exclusive groups (HU60 / HU256)"),
    ("p", "The undulator is not controlled by the beamline; the control room chooses it. The operator selects the "
          "undulator in use in the Undulator panel; the Gateway then refuses every command and write to the other one, "
          "and its widgets are disabled with the reason in the tooltip. The choice is kept in `config/state.json`. "
          "Emergency commands ignore this lock (stopping is always allowed) but not the read-only switch."),
    ("h2", "Emergency actions"),
    ("p", "`CLOSE FRONT END` has priority over `STOP ALL MOTORS`, and both over everything else of the program. One "
          "worker thread serves a priority queue; before the first command leaves, the one-key position and the scan "
          "running in this process are ended, so they cannot send a new move after the stop. The list of targets is "
          "in `config/emergency.json`; the read-only test checks that each target command exists on its device."),
    ("code", "emergency", "runtime/emergency.py (shortened)"),
    ("h2", "What this protection does not cover"),
    ("safe", "The read-only mode protects against **this program** only. ATKPanel, Jive and Astor are separate Java "
             "programs that talk to Tango directly: the program opens them with their read-only options (`-ro`, `-r`, "
             "`-db_ro`) while it is read-only, but what is done in them is not confirmed or logged here. COOX and other "
             "clients remain able to write. **An independent guarantee needs Tango Access Control (TAC) on the control "
             "system side; this is a question for the SOLEIL IT department (section 14).**"),

    # ------------------------------------------------------------------ 7
    ("h1", "Low level: connection to Tango"),
    ("h2", "Two backends, one interface"),
    ("p", "The Gateway works with any object that offers the same methods. `TangoBackend` uses PyTango; `SimBackend` "
          "builds fake devices from `data/interface.json` (values that vary slowly, states that change after a command). The choice is "
          "`\"backend\": \"tango\" | \"simulation\"` in the settings or `--tango` / `--simulate` on the command line."),
    ("table", ["Method", "Used for"], [
        ["`read_state(device)`", "State and Status"],
        ["`read_attribute(device, attribute)`", "Value, set value, quality, unit, format, label, writable, type"],
        ["`list_attributes`, `list_commands`, `read_property`", "Read-only test, ATK, API"],
        ["`command(device, name, argument)`", "Commands (lock 2 inside)"],
        ["`write_attribute(device, attribute, value)`", "Set-points (lock 2 inside)"],
        ["`release_idle(max_idle_s, keep)`", "Drop unused connections"],
        ["`ping`, `device_db_info`, `attribute_infos`, `command_infos`", "Read-only test only"],
    ], [2.6, 4]),
    ("h2", "Database address and proxies"),
    ("p", "The `TangoSetting` folder (copy of `\\\\deviceservers\\tango-root`) holds no address: like the SOLEIL Java "
          "tools, the program uses the `TANGO_HOST` variable of the PC (on the operation PC "
          "`tangodb:20001,tangodb:20002`, two redundant databases). A value in `settings.json` or `--tango-host` "
          "overrides it. Without any address the program says so in a message box instead of failing silently."),
    ("h2", "Reading"),
    ("code", "read_attribute", "tango_access/backend_tango.py (shortened)"),
    ("p", "Values are converted to plain Python types (numpy arrays to lists, `DevState` to text), so the same dict "
          "serves the widgets, the API and the MCP server. A value of quality `INVALID` is shown as empty."),
    ("h2", "Writing and type conversion"),
    ("p", "The operator types text; Tango expects a type. The backend reads the attribute configuration (or the "
          "command's input type) and converts: boolean, integer (7.5 is refused for an integer), float, string, enum by "
          "label, arrays as `1, 2.5, 4`. A write to an attribute Tango declares read-only, an unknown command, or a "
          "missing argument are refused **before** anything is sent."),
    ("code", "convert", "tango_access/backend_tango.py (shortened)"),
    ("h2", "Error classification"),
    ("p", "Tango errors are sorted into causes with a hint (`tango_access/errors.py`), used by the read-error log, the "
          "status of the widgets and the read-only test:"),
    ("code", "errors_categories", "tango_access/errors.py - causes and hints"),
    ("h2", "Encoding of units (found on the real system)"),
    ("p", "The SOLEIL C++ device servers send texts such as the units `\u00b0`, `\u00b0C` and `\u00b5m` in latin-1. "
          "PyTango 10.3.2 decodes attribute configurations as strict UTF-8, so `get_attribute_config` failed on the "
          "operation PC. The fix is to set `ORBnativeCharCodeSet=UTF-8` before `tango` is imported, so that omniORB "
          "converts the strings; it was verified on the operation PC with `tools/encoding_probe.py`. A fallback "
          "(`_FallbackConfig`) rebuilds the configuration from one read if it ever fails again."),
    ("h2", "Corrections learned from the real system"),
    ("p", "The COOX files contain names that the real system does not have any more (removed attributes, read-only "
          "attributes, renamed commands, commands that need an argument). They are listed in "
          "`config/tango_corrections.json` and applied when `data/interface.json` is loaded, so the generated data stays "
          "untouched and every correction is visible in one file."),
    ("h2", "Read-only test tools"),
    ("code", "readonly_test", "Test commands (send nothing)"),
    ("p", "For every device of the interface and of the scans, `tools/readonly_test.py` checks the database entry, "
          "ping, state, the attributes shown, whether the attributes set are writable in Tango and whether the commands "
          "exist (including the targets of the STOP and emergency buttons). It writes a short `error_log` with only "
          "what failed, grouped by cause, plus full text and JSON reports. On 12 Nov 2026: 206 devices tested, 177 fully "
          "correct; the others are devices the interface does not use or has removed."),
    ("h2", "The analyser: a LabVIEW program that is a Tango device"),
    ("p", "The MBS analyser is driven by the LabVIEW program `GenAcqTE.vi`, built with the SOLEIL Tango binding for "
          "LabVIEW 2015: it *is* the Tango device `i12-m-cx1/ex/mbs` (server `MBSAcquisition/I12-M`, interface "
          "`POGO/MBSAcquisition.xmi`, 62 attributes) and exists only while the VI runs. The scans use only the five "
          "methods of `Analyser`; the implementation is chosen in `config/acquisition.json`. Because the device has no "
          "state machine and accepts writes in any state, the Python side refuses to write while it is RUNNING, FAULT "
          "or UNKNOWN, and checks lens mode and pass energy against the analyser's own lists (`LMList`, `PEList`)."),
    ("code", "analyser", "acquisition/analyser.py (shortened)"),

    # ------------------------------------------------------------------ 8
    ("h1", "Data acquisition"),
    ("h2", "Scans"),
    ("table", ["Scan window", "COOX origin", "What it does"], [
        ["Map/Cut", "Multi ARPES DeflX (`Multi_ARPES_DeflX.moml`)", "For each sample position and energy region: steps DeflX (one cut, or a map)"],
        ["Photon Energy", "PhD", "Steps the beamline energy; analyser cut at each energy"],
        ["SPEM", "Image Acquisition (`SPEM.moml`)", "Image with the analyser in fixed mode; rough (S-T x S-Z) or fine (PI X x PI Y)"],
        ["Focus", "ZP OSA Alignment", "Zone plate (ZP S) or capillary (CAP S) against S-Z, PI X or PI Y"],
        ["Beamline Alignment", "M1A scan", "M1A steps; two photodiodes read and plotted; no analyser"],
        ["Custom scan list", "-", "A list of the measurements above, run in order"],
        ["Test run", "View_MBS Start / Stop", "One acquisition of the selected region: no motion, no recording"],
    ], [1.4, 2.1, 3.5]),
    ("p", "`acquisition/engine.py` runs one scan or one list at a time (start, pause, resume, stop). A scan only acts "
          "through a `ScanContext` that goes through the Gateway, so read-only and the motor limits "
          "(`motors.axes.<axis>.limits`) apply to every move. A **dry run** lists every action and sends nothing; it "
          "works in read-only mode and is how the scans were tested."),
    ("h2", "Recording order taken from the Passerelle sequences"),
    ("p", "The two COOX sequences `SPEM.moml` and `Multi_ARPES_DeflX.moml` were read. The recording commands are sent "
          "in the same order: `expName`, `acqName`, `rootNode`, `StartRecording`; per region `NewFile`, the analyser "
          "settings, `mbsRegion`, `RecordDefaultList`; at the end `RecordPostAcqList`, `EndRecording`."),
    ("note", "**Open difference with COOX.** In COOX the points are made by the ScanServer `i12-m-c00/ex/scan.1` with "
             "pre-configured scans (`root/GS/FS/LineScan_FS_MBS_DeflX`, `root/GS/Microscopy/Img/Scan2D_MBS_vs_PIX_PIY`), "
             "which also hands each point to the RecordingManager. The Python scans step the axes themselves, so the NeXus "
             "file would not contain every cut. Recording stays off until this is decided (use the ScanServer as COOX, "
             "or record one entry per point)."),

    # ------------------------------------------------------------------ 9
    ("h1", "Interfaces for agents: HTTP API and MCP"),
    ("p", "The program offers the same functions to other programs and to AI agents through `api/service.py`, used by "
          "a local HTTP API and by an MCP server. They follow the conventions of the beamline's ARPES viewer (same "
          "protocol file, `readOnlyHint` on every tool, generated reference `mcp_server/API.md`)."),
    ("code", "service_rules", "api/service.py (shortened)"),
    ("ul", [
        "The HTTP API listens on `127.0.0.1` only (8765 main panel, 8766 Data acquisition). Each start writes a random "
        "token to `~/.antares_supervision/agent_bridge_<program>.json`, readable by the user only; every request must "
        "carry it in `X-API-Token`.",
        "The MCP server (`python -m mcp_server`) is a separate process over stdio with 34 tools; the 10 that act are "
        "marked `readOnlyHint: false`.",
        "Acting needs `read_only: false` **and** `agent_control_enabled: true`, then still passes the Gateway.",
    ]),
    ("code", "mcp_config", "Client configuration and an HTTP call"),

    # ------------------------------------------------------------------ 10
    ("h1", "Robustness and deployment"),
    ("h2", "The program must not crash easily"),
    ("p", "By default PyQt5 ends the process on an unhandled exception in a slot. The crash guard replaces the "
          "exception hooks of the window thread and of the worker threads: the error is logged and shown in the status "
          "bar, and the program keeps running. A window that cannot be built shows a message instead of closing the "
          "program. Hard crashes (segmentation faults) are written to `logs/fatal.log` by `faulthandler`. None of this "
          "sends anything to the beamline: the program never sends a command when it stops, whether closed, crashed or killed."),
    ("code", "crash_guard", "runtime/crash_guard.py (shortened)"),
    ("h2", "Double-click launchers"),
    ("code", "pyw", "ANTARES.pyw and runtime/launcher.py (shortened)"),
    ("h2", "Installation on the operation PC"),
    ("ul", [
        "Python 3.14.7, PyQt5, PyTango 10.3.2 and numpy were installed from an offline kit; `python` is not on the PATH.",
        "`Setup_Python.bat` (run once) finds `python.exe` or asks for it, writes `python_path.txt`, checks the packages, "
        "creates shortcuts that start the `.pyw` files with `pythonw.exe`, and only on request associates `.pyw` for the "
        "current user (HKCU).",
        "Java 8 (32-bit, on the PATH) runs ATKPanel, Jive and Astor from TangoRoot 26.4.2.",
        "The PC must resolve the host names of the device servers and reach their ports, not only the database.",
    ]),
    ("h2", "Log files"),
    ("table", ["File", "Content"], [
        ["`logs/app.log`, `app_<program>.log`", "Program log (start, stop, errors); stdout / stderr of `pythonw`"],
        ["`logs/actions.log`", "Every attempt to act: REFUSED / SENT / OK / FAILED / EMERGENCY"],
        ["`logs/tango_read_errors.log`", "Reads that fail, once per cause, and their recovery"],
        ["`logs/fatal.log`", "Hard crashes (faulthandler)"],
        ["`logs/startup_error.log`", "A start that failed before the window existed"],
        ["`logs/tango_test/`, `atk_test/`, `acquisition_test/`, `acquisition_monitor/`", "Reports of the read-only tests"],
    ], [2.6, 4]),

    # ------------------------------------------------------------------ 11
    ("h1", "Comparison with COOX and improvements"),
    ("h2", "How the COOX project is organised"),
    ("p", "Seen from its files, the COOX project is a Java-based supervision application. Equipment *instances* "
          "(e.g. `C01_Valve_Vu0`, model `res_met_BL_Valve`, `DeviceName=i12-m-c01/vi/vs.1`) live in the engine file; "
          "*views* place *visuals* (`.cbvi`) at absolute positions; each visual links properties of the model to "
          "properties of a Java *bean* (e.g. `tangowidget.device.DeviceStateButton`) that talks to Tango. Behaviour is "
          "added by Java script blocks, expressions and logic gates, and the sequences (scans, homing, predefined "
          "positions) are Passerelle workflows. User access levels are handled by layers and dedicated widgets."),
    ("fig", "extraction.png", 0.95, "Figure 13 - The one-time extraction: the chain instance -> visual -> bean gives every COOX widget its Tango device."),
    ("code", "build_model", "extract/build_model.py - the decoded chain"),
    ("code", "coox_binary", "extract/coox_binary.py - scanner of the undocumented format (shortened)"),
    ("h2", "Side-by-side comparison"),
    ("table", ["Aspect", "COOX project", "Python version"], [
        ["Source format", "Binary files of a graphical editor, not documented; changes are hard to review", "Python text and JSON; readable, comparable line by line, versionable"],
        ["Screen layout", "Absolute positions per screen", "Qt layouts built from `config/layout.json`; adapts to window size and DPI"],
        ["Device names", "Chain instance -> visual -> bean; 161 widgets get their device only at run time", "Explicit names in JSON; unplaced devices listed in \u201cNot classified yet\u201d"],
        ["Reading", "Screens and widgets own their reading", "One poller per program; only open windows are read; idle connections released after 60 s"],
        ["Protection", "User access levels (\u201cRestricted write\u201d, staff / admin layers)", "Read-only by default, two independent locks, confirmation of every write, audit log"],
        ["Emergency", "Stop buttons on the screens", "STOP ALL MOTORS and CLOSE FRONT END in every motor window, with priority and parallel sending"],
        ["Pressure colours", "Tango alarm quality only", "Limits per device / type plus the Tango alarm quality"],
        ["Scans", "Passerelle sequences + ScanServer", "Python step scans with dry run; ScanServer not used yet (section 8)"],
        ["Data display", "Scan viewers inside the screens", "Separate Data viewer program, files only, binned 2D cuts"],
        ["Isolation", "One application", "Main panel, Data acquisition and Data viewer are separate processes"],
        ["Errors", "-", "Crash guard, error causes with hints, read-error log"],
        ["Testing", "On the beamline", "Simulation backend; 211 automatic checks off-screen; read-only test tools for the real system"],
        ["Automation", "-", "Local HTTP API with token, MCP server for agents, generated reference"],
        ["Deployment", "COOX runtime on the beamline PC", "Python + 4 packages; double-click `.pyw`; folder can be copied"],
    ], [1.3, 2.6, 3.1]),
    ("h2", "Main improvements"),
    ("ul", [
        "**Safety made explicit:** one door to Tango, a switch that is on at every start, a second lock in the backend, "
        "confirmations with current and new value, and a log line for every attempt.",
        "**Lower load on the control system:** values are read only for open windows, in a bounded thread pool, with dead "
        "devices left alone for 20 s and idle connections released.",
        "**Responsiveness:** the window thread never waits for the network; a dead device cannot freeze a window.",
        "**Clarity for operators:** one line per device, aligned values, COOX names, one STOP per group, the emergency "
        "buttons always in the same place, the program state always visible.",
        "**Maintainability:** what a panel shows is a JSON edit; real-system corrections are in one file; the whole "
        "tree is regenerated in `docs/UI_TREE.md`.",
        "**Diagnosis:** read-only test tools classify every failure (wrong name, server stopped, network, timeout...) "
        "and say what to do.",
    ]),

    # ------------------------------------------------------------------ 12
    ("h1", "Where each function comes from in COOX"),
    ("h2", "Panels and screens"),
    ("table", ["Python function", "Code", "COOX counterpart"], [
        ["Main panel: beamline map and cards", "`ui/windows.py`, `ui/synoptic.py`", "COOX main screen and navigation (`view.nav`); chamber drawings of the project"],
        ["Vacuum synoptic", "`ui/vacuum.py` (`VacuumPage`)", "\u201cVacuum Synoptic\u201d screen (layout, rows, valve positions)"],
        ["Chamber details", "`ui/vacuum.py` (`ChamberPage`)", "Vacuum screens of each chamber"],
        ["Valve window (Open / Close, connected chambers)", "`ui/vacuum.py` (`ValveDialog`)", "Valve buttons (`res_met_BL_Valve`, `DeviceStateButton` bean); connections read from the synoptic"],
        ["Prep chamber sample stage", "`ui/pages.py`, `config/presets.json`", "`DevicesManipulatorPREVAC.view`, PREVAC drawings; predefined-position sequences (GoTo...)"],
        ["Undulator, beamline energy", "`config/layout.json` (`source`)", "Source / undulator screens (HU60, HU256), energy bar Beamline / Mono"],
        ["Beamline optics", "`config/layout.json` (`optics`)", "M1, slits, Wolter and monochromator screens (`MonoFunctions.view`...)"],
        ["Main Chamber Positions", "`config/layout.json` (`chamber`)", "Sample, ZP / OSA, capillary and pinhole screens"],
        ["Stage schematic", "`ui/stage_schematic.py`, `stage_model/`", "New (from the ANTARES-stage-alignment project)"],
        ["Trend", "`ui/trend.py`", "\u201cATK Trend\u201d buttons and attribute charts"],
        ["Homing (staff only)", "`config/homing.json`, `ui/pages.py`", "Homing screens (`HomingPrevacManipulator.view`, `Manual_Homing_*`...), text copied word for word; \u201cList of devices to init\u201d"],
        ["Map/Cut, Photon Energy, SPEM, Focus, Beamline Alignment", "`acquisition/scans.py`, `ui/scan_page.py`", "Multi ARPES DeflX, PhD, Image Acquisition, ZP OSA Alignment, M1A scan (Passerelle screens)"],
        ["Test run", "`ui/scan_page.py`", "`View_MBS` Start / Stop"],
        ["Data storage", "`ui/acquisition.py` (`RecordingPage`)", "Data Storage window (`storage/management/recordingmanager.1`)"],
        ["Data viewer", "`ui/viewer.py`, `ui/imageview.py`", "Scan viewers (`Scan2DViewer`, spectrum charts)"],
        ["Jive, Astor", "`runtime/tango_tools.py`", "Workstation buttons of the COOX screens"],
    ], [2.2, 2.0, 3.0]),
    ("h2", "Widgets and mechanisms"),
    ("table", ["Python", "COOX"], [
        ["`SetEntry`: read value + new value + Set, with confirmation", "`AttributeWrite` \u201cinput + Go\u201d components"],
        ["`StateChip`, `ValueField`", "Tango state and attribute beans of `tangowidget`"],
        ["`PressureField` with limits", "Pressure fields with `alarmEnabled = true` (Tango alarm quality)"],
        ["`StopButton` (one per group)", "State composer `StopAll` and the Stop buttons of each line"],
        ["`AtkButton`", "ATK buttons"],
        ["Exclusive group HU60 / HU256 in the Gateway", "HU60 and HU256 functions of the source screens (the lock itself is new)"],
        ["Read-only switch + confirmations", "User access levels (`OpenCloseAccessToUser`, \u201cRestricted write\u201d)"],
        ["One-key positions, one axis at a time", "Passerelle predefined-position sequences"],
        ["Names in `layout.json` `labels`", "Texts written beside the widgets (multilingual strings)"],
    ], [3.2, 3.2]),
    ("h2", "Not ported (yet)"),
    ("table", ["COOX function", "Size", "Note"], [
        ["Automatic homing and other Passerelle sequences", "about 30 screens", "Homing text and motors are available; the sequences are not"],
        ["Relative moves (step buttons)", "332 script-driven fields", "Likely needed"],
        ["Scans driven by the ScanServer", "-", "Needed before NeXus recording"],
        ["Live camera images", "20 widgets", "Camera screens show values only"],
        ["User access levels, script-driven interlocks", "-", "Replaced by read-only mode; to be decided"],
        ["Help screens without devices", "27 screens", "Contain useful operating values"],
        ["Widgets whose device is set at run time", "161", "Case by case"],
    ], [2.6, 1.4, 2.8]),

    # ------------------------------------------------------------------ 13
    ("h1", "Verification and tests"),
    ("table", ["Script / tool", "Checks", "What it proves"], [
        ["`tests/test_ui_panels.py`", "81", "Every window opens; readings released on close; parent closes children; memory stable over 12 rounds; layout rules of the beamline"],
        ["`tests/test_viewer.py`", "28", "Viewer with simulated Map, hv, SPEM scans and real-size images; clicks, colour scale, saved results, API cut"],
        ["`tests/test_presets_interlock.py`", "43", "Layout, HU60 / HU256 lock, one-key positions, emergency (read-only refusal, priority, abort), agent rules"],
        ["`tests/test_tango_backend.py`", "49", "Real PyTango with local devices: read, write, commands, conversion, both locks"],
        ["`tests/test_catalog.py`", "10", "MCP protocol and that `API.md` matches the code"],
        ["`tools/readonly_test.py`", "-", "Real system, read-only: names, servers, attributes, writability, commands"],
        ["`tools/atk_test.py`", "-", "TANGO_HOST, TangoRoot jars, Java, database port; ATKPanel / Jive / Astor started read-only"],
        ["`tools/acquisition_monitor.py`", "-", "Follows a running COOX measurement read-only and feeds the Data viewer"],
    ], [2.2, 0.6, 4.2]),
    ("p", "Screenshots in this document are produced by `python tests/test_ui_panels.py --shots` and "
          "`python tests/test_viewer.py --shots` (on Windows with `QT_QPA_PLATFORM=offscreen` and "
          "`QT_QPA_FONTDIR=C:\\Windows\\Fonts`)."),

    # ------------------------------------------------------------------ 14
    ("h1", "Open points and questions for SOLEIL IT"),
    ("h2", "Next steps on the beamline"),
    ("ul", [
        "Look at the new Data viewer during a COOX measurement (`Tests_done\\Run_Acquisition_Monitor.bat`).",
        "Enable writing step by step: a harmless write, a small motor move, a group STOP, then the emergency actions.",
        "First MBS acquisition started by this program (write `NoScans`, then one short test run).",
        "Decide how points are made (ScanServer as COOX, or one record per point) before switching recording on.",
        "Check on the beamline: one-key position targets, emergency list, pressure limits, polarisation command.",
    ]),
    ("h2", "Questions for the IT department"),
    ("table", ["Topic", "Question"], [
        ["Tango Access Control", "Can TAC give this PC / user a read-only profile, so the protection does not rely on this program alone?"],
        ["ScanServer", "Is driving the pre-configured scans of `i12-m-c00/ex/scan.1` from Python supported (attributes / commands of PreConfiguredScan)?"],
        ["Recording", "Does `recordingDevices` of the RecordingManager include `i12-m-cx1/ex/mbs` (Image32) for a step scan?"],
        ["Deployment", "Preferred way to install and update Python and packages on beamline PCs (offline kit used so far); where to host the code (Git)"],
        ["Encoding", "Is `ORBnativeCharCodeSet=UTF-8` the recommended setting for PyTango 10 with SOLEIL C++ servers?"],
        ["Local ports", "Are local ports 8765 / 8766 on 127.0.0.1 acceptable on beamline PCs?"],
    ], [1.5, 5]),

    # ------------------------------------------------------------------ A
    ("h1", "Appendix: configuration files and commands"),
    ("table", ["File", "Purpose"], [
        ["`config/settings.json`", "Backend, Tango host, read-only switch, unlock, agent control, API, poll period, timeouts, connection release"],
        ["`config/layout.json`", "Panels, groups, devices, STOP of each group, pop-ups, names, excluded devices"],
        ["`config/emergency.json`", "Front-end close command, list of stop commands, confirmation per action"],
        ["`config/presets.json`", "One-key positions: axes, targets, order, question before starting"],
        ["`config/vacuum.json`", "Pressure limits and colours"],
        ["`config/acquisition.json`", "Names used by the scans, motor limits, analyser, recording, live data sizes"],
        ["`config/homing.json`", "Homing instructions copied from COOX"],
        ["`config/tango_corrections.json`", "Corrections found on the real system"],
        ["`data/interface.json`", "Generated from COOX: sections, equipment, devices, screens, pictures"],
    ], [2.2, 4.6]),
    ("code", "python main.py --simulate                      # main panel with fake devices\n"
             "python main.py --module vacuum --tango --read-only\n"
             "python tests/test_ui_panels.py --shots         # tests + screenshots\n"
             "python tools/print_tree.py                     # docs/UI_TREE.md\n"
             "python tools/readonly_test.py                  # real system, sends nothing\n"
             "python -m mcp_server.catalog --write           # regenerate mcp_server/API.md\n"
             "python -m extract.build_model D:\\AntaresSupervision\\COOXVersion",
     "Useful commands"),
]
