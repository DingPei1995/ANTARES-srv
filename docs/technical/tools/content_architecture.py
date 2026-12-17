# -*- coding: utf-8 -*-
"""Part 1 of the technical documents of ANTARES-srv: architecture and hardware maintenance.

STABLE CONTENT (owner, 2026-12-17): how the programs reach the hardware (window -> Python -> Gateway -> PyTango),
how scans and data work underneath, safety, deployment, and what to change when the hardware changes (a motor
replaced, a device added). Update it only when the architecture or the deployment changes; the user interface and
the functions are Part 2 (content_ui.py), the AI assistant Part 3 (content_ai.py). Avoid here what changes often:
numbers of tests, dates of features, lists of scan options.
Blocks: see build_pdf.build()."""

META = {
    "file": "ANTARES-srv_Technical_1_Architecture_EN.pdf",
    "title": "ANTARES-srv - Technical document, Part 1: Architecture and hardware maintenance",
    "author": "ANTARES beamline",
    "subject": "How Python Control and the Beamtime Assistant reach the beamline hardware through Tango, how scans "
               "and data work underneath, safety, deployment, and what to change when the hardware changes",
    "cover_kicker": "SYNCHROTRON SOLEIL  ·  ANTARES BEAMLINE  ·  PART 1 OF 3",
    "cover_title": "Architecture and hardware maintenance",
    "cover_subtitle": "ANTARES-srv technical document: from the window to Tango and the motors, the scan engine, safety, "
                      "deployment, and hardware changes",
    "header": "ANTARES-srv – Part 1: Architecture and hardware maintenance",
    "header_right": "Version 3.0 · 17 December 2026",
    "footer": "Repository ANTARES-srv · docs/technical (Part 1 of 3)",
    "page": "Page",
    "toc": "Contents",
    "cover_blocks": [
        ("p", "The ANTARES beamline servers (srv11, srv12) run two programs kept in one repository, ANTARES-srv: "
              "**ANTARES Python Control**, the hardware interface that replaces the COOX supervision project "
              "(panels, data acquisition, data viewer), and the **Beamtime Assistant**, the program a beamtime is run "
              "from. This part describes the foundation they are built on: how a click in a window becomes a Tango "
              "call to a motor, how a scan runs and writes its file, how the beamline is protected, how the programs "
              "are deployed - and **what to change when the hardware changes** (a motor replaced, a device added)."),
        ("table", (["Document", "Content", "Changes"], [
            ["**Part 1 (this one)**: Architecture and hardware maintenance", "Layers, Tango, scan engine, data, "
             "safety, deployment, hardware changes", "Rarely: when the architecture, the deployment or the hardware "
             "changes"],
            ["Part 2: User interface and functions", "How the windows are described, how to change their layout, how "
             "to add or remove a function or a scan with the existing modules, without AI help; the current functions",
             "Often: with every new function"],
            ["Part 3: AI assistant and agent interfaces", "HTTP API, MCP servers, the Beamtime Assistant's agent, its "
             "safety, what SOLEIL must allow", "When the AI assistant is opened (waits for SOLEIL's permission)"],
            ["User guide (`docs/beamtime_assistant/USER_GUIDE.md`)", "How to use the programs during a beamtime",
             "With the windows"],
        ], [2.0, 3.0, 1.8])),
        ("note", "**Conventions.** Paths are relative to the folder of the program concerned "
                 "(`programs/python_control` or `programs/beamtime_assistant`) unless they start with a top-level "
                 "folder of the repository. Code excerpts are copied from the sources and shortened; `...` marks "
                 "removed lines. The source code and the configuration files are the reference: their comments (and "
                 "the `_comment` keys of the JSON files) explain each setting where it is. Former versions of the "
                 "technical document are in `docs/technical/archive/`."),
    ],
}

BLOCKS = [
    # ------------------------------------------------------------------ 1
    ("h1", "Introduction"),
    ("h2", "The two programs"),
    ("table", ["Program", "What it is", "Started from"], [
        ["ANTARES Python Control (`programs/python_control`)", "The hardware interface of the beamline: one main "
         "window with a page per panel (vacuum, prep chamber, undulator, optics, main chamber, trend, homing), the "
         "Data acquisition program (scans, NeXus files) and the Data viewer",
         "desktop icon *ANTARES main panel* (`launchers/ANTARES.sh`)"],
        ["Beamtime Assistant (`programs/beamtime_assistant`)", "The program of a beamtime: Data storage (the "
         "proposal's folder on Ruche), Current optics, Samples & devices, Targets & positions (QuickAlignment), ARPES "
         "viewer, Data acquisition (Python Control's, in its process), Motor positions",
         "desktop icon *Beamtime Assistant* (`launchers/BeamtimeAssistant.sh`)"],
    ], [1.8, 3.8, 1.8]),
    ("p", "The Beamtime Assistant uses Python Control **where it is** (no copy): the Data acquisition it opens, its "
          "data connection and its gateway to Tango are Python Control's own code. Python Control does not depend "
          "on the Beamtime Assistant. Everything that reaches the hardware is therefore Python Control's code, and "
          "this part is mostly about it."),
    ("h2", "How to read this part"),
    ("ul", [
        "To understand the whole: sections 3 (architecture) and 4 (from the window to the hardware).",
        "To repair a connection or a device: sections 5 (Tango) and 11 (diagnosis).",
        "**To replace or add hardware (a motor, a detector, a Tango device): section 9.**",
        "To understand a scan underneath (not its window): section 7.",
        "To deploy or reinstall: section 2.",
    ]),
    ("h2", "Glossary"),
    ("table", ["Term", "Meaning"], [
        ["COOX", "The former supervision project of the beamline: screens made in a Java graphical editor, stored in binary files"],
        ["Device / attribute / command", "Tango notions: a device (e.g. `i12-m-cx1/ex/sample-mt_st`) has attributes (values, e.g. `position`) and commands (e.g. `Stop`)"],
        ["Gateway", "The single object through which a process reads and acts on Tango (`tango_access/gateway.py`)"],
        ["Backend", "What the Gateway uses underneath: PyTango (`backend_tango.py`) or fake devices (`backend_sim.py`)"],
        ["Axis", "A name used by the scans for one motor value, e.g. `S-T` = `i12-m-cx1/ex/sample-mt_st/position` (`config/acquisition.json`, `motors.axes`)"],
        ["Access switch", "READ ONLY / WRITE for every program started on the servers (`~/.antares_access`, `launchers/Access_switch.sh`)"],
        ["MBS", "The electron analyser; its LabVIEW program `GenAcqTE.vi` is the Tango device `i12-m-cx1/ex/mbs`"],
        ["Ruche", "SOLEIL's data storage; a proposal's folder is readable and writable by the proposal account only"],
        ["Data connection", "`acquisition/ruche_link.py`: the project (proposal or com-antares) and the folder of the new files"],
        ["Current optics", "The focusing optic in use, one setting for every program: zone plate + OSA, capillary, or macro mirror"],
        ["QuickAlignment", "The stage-alignment program of ANTARES (repository ANTARES-stage-alignment): plate, stage model, anti-collision"],
        ["PowerPMAC", "The motor controller of most stage axes; an axis is DISABLE for a while after a move"],
    ], [1.6, 5]),

    # ------------------------------------------------------------------ 2
    ("h1", "Repository and deployment"),
    ("h2", "What is where"),
    ("table", ["Path", "Content"], [
        ["`programs/python_control/`", "ANTARES Python Control (its `README.md`; one `README.md` per folder)"],
        ["`programs/beamtime_assistant/`", "The Beamtime Assistant (package `src/beamtime_assistant`, `configs/`, `tests/`)"],
        ["`docs/technical/`", "The three technical documents; `tools/` builds them"],
        ["`docs/python_control/`, `docs/beamtime_assistant/`", "Window tree, screenshots, acquisition modes; the user guide"],
        ["`run.sh`, `install.sh`, `check.sh`", "Start one program with the conda environment; install it and the desktop icons; check a server (read only)"],
        ["`launchers/`", "One script per thing to start (main panel, Beamtime Assistant, access switch, server test, single panels, viewers)"],
        ["`site/sitecustomize.py`", "What the servers need on top of the programs, applied at start-up"],
        ["`tools/`, `reports/`", "The server test of the moment (one double-click) and the reports"],
        ["`tests/`", "Tests of the repository's own files (`python -m pytest tests`)"],
        ["`CHANGELOG.md`, `HANDOFF.md`, `UPSTREAM.md`", "What was done, day by day; the state of the work and what is still to check; what is copied from other repositories"],
    ], [2.2, 4.6]),
    ("p", "Two other repositories are copied here and never edited here: **ANTARES-stage-alignment** "
          "(QuickAlignment: the stage model and its calibrations) and **ARPES-viewer**. A change goes upstream, "
          "then the copy is refreshed (`tools/sync_stage_model.py` of Python Control; `devtools/sync_upstream.py` of "
          "the Beamtime Assistant), which records the upstream commit."),
    ("fig", "srv_overview.png", 1.0, "What runs on the servers, what each process reaches, and where the data go."),
    ("h2", "Installation"),
    ("p", "`install.sh` (once, and again after a change of `environment.yml`) makes or updates the conda "
          "environment `antares` with the servers' conda (SOLEIL's mirror of conda-forge) in "
          "`~/miniforge3/envs/antares`, and writes **two desktop icons**: *ANTARES main panel* and *Beamtime "
          "Assistant*. The other launchers stay in `launchers/`. srv11 and srv12 share the home folder: one "
          "installation serves both. `check.sh` checks the environment and the connection, read only, and writes a report."),
    ("h2", "Starting a program: run.sh"),
    ("p", "Every launcher calls `run.sh <program>` (`control`, `viewer`, `assistant`, `arpes`). It is a login "
          "shell, so `TANGO_HOST` and the rest of the profile are set even for a double-click; it clears the "
          "profile's `PYTHONPATH` / `LD_LIBRARY_PATH` (old Python packages of `/usr/Local/pyroot` break the "
          "environment's numpy), puts `site/` first on the Python path, reads the access switch and the window "
          "scale, and detaches the program from the terminal (its messages go to `logs/launcher_errors.log`)."),
    ("code", "run_sh", "run.sh (shortened)"),
    ("h2", "The access switch"),
    ("p", "The word `read` or `write` in `~/.antares_access` (`launchers/Access_switch.sh` changes it; missing = "
          "WRITE) decides for every program started afterwards: on WRITE Python Control starts with control enabled "
          "(each action still confirmed and logged) and the Beamtime Assistant may act (each move through its safety "
          "checks); on READ nothing can be sent. A program takes the mode when it starts."),
    ("h2", "site/sitecustomize.py: the server specifics"),
    ("p", "Python imports `sitecustomize` at start-up; this one patches the programs in memory, without changing "
          "their code, when the modules concerned are imported:"),
    ("table", ["Module patched", "What changes on the servers"], [
        ["`config.settings` (Python Control)", "The access switch: WRITE on Tango -> `read_only` false with control enabled; otherwise locked read only; `--read-only` always wins"],
        ["`beamtime_assistant.settings`", "The same switch for the Assistant; Motor positions starts Python Control's own program; the AI assistant card hidden (`ui.ai_assistant` false)"],
        ["`tango_access.gateway`", "Every failed or refused write also to `error_logs/write_errors_<date>.log`; every action to `operation_logs/`"],
        ["`runtime.atk`, `runtime.tango_tools`", "ATKPanel, Jive, Astor started with the Linux scripts of TangoRoot"],
        ["NeXus folder", "`ANTARES_NEXUS_DIR`: the local fallback folder of the scans' files"],
    ], [2.2, 4.6]),
    ("h2", "Server tests"),
    ("p", "A test on the servers is one double-click: `launchers/Server_test.sh` runs `tools/lib/server_test.sh`, "
          "which runs the `.sh` test(s) at the top of `tools/` (only the current tests are there; a finished test "
          "goes to `tools/archive/`), asks what was seen and writes `reports/<test>_<server>_<time>.txt`."),
    ("h2", "The Windows PC of the analyser"),
    ("p", "Python Control also runs on the Windows PC where `GenAcqTE.vi` runs (`config/site.json` = "
          "`analyser_pc`): double-click `.pyw` launchers, Python from an offline kit (`Setup_Python.bat`), Java "
          "for ATKPanel / Jive / Astor. The PC must resolve the host names of the device servers and reach their "
          "ports, not only the database."),

    # ------------------------------------------------------------------ 3
    ("h1", "Overall architecture"),
    ("h2", "Design principles"),
    ("ul", [
        "**One door to the hardware.** Every read and every action goes through one object, the `Gateway`. No widget, "
        "scan or API call imports PyTango; only `tango_access/backend_tango.py` does.",
        "**Safe by default.** Every write asks for confirmation and is logged; the read-only switch and a second lock "
        "in the backend refuse before anything is sent.",
        "**Configuration, not code, describes the hardware and the panels.** Devices and their names "
        "(`data/interface.json`, `config/tango_corrections.json`), panels (`config/layout.json`), scan axes and "
        "detectors (`config/acquisition.json`), one-key positions, emergency list, limits: all JSON (Part 2).",
        "**Read only what is shown.** A page reads its values while it is shown; idle Tango connections are released.",
        "**Separate programs.** Control panels, data acquisition and data display run in separate processes and "
        "share no memory: a problem in one cannot freeze the others.",
        "**Closing never acts.** Stopping, closing or crashing a program sends nothing to the beamline.",
        "**Testable without a beamline.** A simulation backend with fake devices lets every window and scan be "
        "tested off-screen.",
    ]),
    ("h2", "Layers inside one program"),
    ("fig", "architecture.png", 0.9, "The layers of one process. Arrows show who calls whom; the red layers are where the read-only switch is enforced."),
    ("table", ["Layer", "Files", "Responsibility"], [
        ["UI", "`ui/*.py`, `widgets/*.py`", "Windows, pages, device tables, buttons. Never calls Tango, never blocks on the network."],
        ["Scope", "`widgets/base.py`", "Per page: subscriptions to values, enabling / disabling controls with the switch, confirmation boxes."],
        ["Poller", "`tango_access/poller.py`", "Background reading of every subscribed value; results go back to the window thread through a Qt signal."],
        ["Gateway", "`tango_access/gateway.py`", "The single door: read-only switch, exclusive groups (HU60 / HU256), audit log, read-error log."],
        ["Backend", "`tango_access/backend_tango.py`, `backend_sim.py`, `backend_route.py`", "PyTango (or fake devices): proxies, timeouts, type conversion, a second read-only lock."],
        ["Services", "`acquisition/`, `runtime/emergency.py`, `api/`", "Scans, one-key positions and homing, emergency actions, the HTTP API and MCP server. All go through the Gateway."],
        ["Data", "`data/interface.json`, `config/*.json`", "What exists (extracted once from COOX, corrected) and how it is shown and used (hand-written)."],
    ], [1, 2.1, 4]),
    ("h2", "The path of one action, end to end"),
    ("p", "A person types 1.5 in the S-T line of Main Chamber Positions and presses Set:"),
    ("ul", [
        "`SetEntry` (`widgets/controls.py`) asks its page's `Scope` to write `i12-m-cx1/ex/sample-mt_st/position` = \"1.5\";",
        "the Scope checks the staff motor limits, shows the confirmation box (current -> new) and, on Yes, calls the `Gateway`;",
        "the Gateway checks the read-only switch and the exclusive groups, writes `SENT` in `logs/actions.log` and calls the backend;",
        "`TangoBackend` checks its own lock, converts \"1.5\" to the attribute's Tango type and calls `DeviceProxy.write_attribute`;",
        "the answer (`OK` or `FAILED` with Tango's message) goes to the action log; the Poller reads the new value and state, which come back to the window through a Qt signal.",
    ]),
    ("p", "A scan follows the same path below the Scope: the scan engine calls the Gateway with the axis's device and "
          "attribute from `config/acquisition.json` (section 7)."),
    ("h2", "Process model"),
    ("fig", "processes.png", 0.92, "The programs of Python Control. Each has its own memory; they communicate through Tango and through files."),
    ("table", ["Program", "Started by", "Talks to Tango", "Local API"], [
        ["Main panel (`run.sh control`)", "desktop icon *ANTARES main panel*", "yes (own Gateway and Poller)", "127.0.0.1:8765 if enabled"],
        ["One panel alone (`apps/*.pyw`, `launchers/apps/`)", "launcher", "yes", "8765 if free"],
        ["Data acquisition", "the Beamtime Assistant (in its process); alone for tests", "yes (own Gateway, Poller, scan engine)", "8766 when alone"],
        ["Data viewer (`ui/viewer.py`)", "each scan window", "**never** (reads result files only)", "-"],
        ["MCP server (`python -m mcp_server`)", "an MCP client (Part 3)", "yes, through `api/service.py`", "stdio"],
        ["ATKPanel, Jive, Astor (Java)", "buttons of the panels", "directly (outside these programs)", "-"],
    ], [2.2, 1.7, 2.1, 1.2]),
    ("h2", "Source tree of Python Control"),
    ("table", ["Folder", "Content"], [
        ["`ui/`", "Windows and pages: start-up (`app.py`), window classes (`windows.py`, `shell.py`), panels (`pages.py`), vacuum, trend, acquisition, scan windows (`scan_page.py`), Data viewer (`viewer.py`)"],
        ["`widgets/`", "Building blocks: `Scope`, value fields, state chips, Set fields, STOP buttons, device table, style sheet, printing"],
        ["`tango_access/`", "The only code that talks to the control system: Gateway, backends, poller, interlock, error classification, units"],
        ["`acquisition/`", "Scan engine (`engine.py`), the generic scan (`generic.py`), the scan windows' plans (`scans.py`), analyser, NeXus writer, data connection, motion of one-key positions and homing"],
        ["`config/`", "Settings and descriptions (JSON) and their readers"],
        ["`data/`", "`interface.json` (devices extracted from COOX), the Tango library, the simulation snapshot"],
        ["`api/`, `mcp_server/`", "HTTP API and MCP server for agents (Part 3)"],
        ["`runtime/`", "Crash guard, launcher, single instance, emergency manager, ATK / Jive / Astor, alarms"],
        ["`stage_model/`", "Copy of QuickAlignment's core: the stage model of the anti-collision check and the rotation scans"],
        ["`extract/`", "Reader of the COOX binary files and builder of `data/interface.json` (run once)"],
        ["`tools/`, `tests/`", "Read-only connection tests and probes; automatic tests"],
    ], [1.3, 5]),
    ("h2", "Start-up sequence"),
    ("p", "Every launcher ends in the same function, `ui/app.py: run()`. The order matters: logging and the crash "
          "guard first, then the settings, then the single-instance check, and only then the Gateway, which decides "
          "read-only or not before any window exists."),
    ("code", "app_run", "ui/app.py (shortened)"),

    # ------------------------------------------------------------------ 4
    ("h1", "From the window to the hardware"),
    ("h2", "The Scope: what a page gives to its widgets"),
    ("p", "Each page (or dialog) owns a `Scope`. Widgets never hold a reference to Tango; they ask their Scope to watch "
          "a value or to send an action. The Scope keeps the list of its subscriptions and of its controls, so that "
          "everything a page started can be ended in one call when it closes."),
    ("code", "scope_subscribe", "widgets/base.py (shortened)"),
    ("h2", "Read path"),
    ("fig", "read_path.png", 0.92, "A value goes from Tango to a widget without the window thread ever waiting on the network."),
    ("p", "Values are identified by a key (`attr|device|attribute` or `state|device`). A background loop groups the "
          "subscribed keys by device and gives each device to a worker of a thread pool (`max_workers`). A device "
          "is never read twice at the same time, and a device that fails is left alone for `retry_failed_after_s` "
          "so that a few dead devices do not slow down the others. Devices that share one controller "
          "(`poll_serial_groups`, e.g. the PREVAC manipulator, whose controller also serves COOX) are read one after "
          "the other. Reading periods are set in `config/settings.json` (`poll_fast_period_s` for the main chamber "
          "motors, `poll_period_s` for the rest, `poll_slow_period_s` / `poll_chamber_period_s` for vacuum). The "
          "result comes back through a Qt signal, delivered in the window thread; only there are widgets touched."),
    ("code", "poller", "tango_access/poller.py (shortened)"),
    ("h2", "Write path"),
    ("fig", "write_path.png", 0.92, "A write passes a confirmation box and two independent locks; each refusal is logged and nothing is sent."),
    ("code", "scope_write", "widgets/base.py - Scope.write (shortened)"),
    ("h2", "Controls follow the read-only switch"),
    ("p", "Every widget that can act registers itself with its Scope. When the switch or an exclusive group changes, "
          "the Gateway notifies the Scopes, which enable or disable their controls and update the tooltip with the "
          "reason. A disabled button is only a convenience: if one slipped through, the Gateway would still refuse."),
    ("code", "register_control", "widgets/base.py (shortened)"),
    ("h2", "Threads"),
    ("table", ["Thread", "Created by", "Does"], [
        ["Window thread (Qt)", "`QApplication`", "All widgets; never waits for Tango"],
        ["Poller loop", "`Poller.__init__`", "Decides which devices to read each period, releases idle connections"],
        ["Poller pool", "`ThreadPoolExecutor`", "Reads devices; results sent by Qt signal"],
        ["Emergency worker", "`EmergencyManager`", "Serves the priority queue; sends the stop commands in parallel"],
        ["Scan worker", "`ScanManager`", "Runs one scan or one scan list; events to the window through a Qt signal"],
        ["NeXus writer", "`acquisition/nexus_file.py`", "Appends each point to the file; the scan never waits for the disk"],
        ["Trend sampler", "each `TrendWindow`", "Samples the curves of that window; stopped when it closes"],
        ["HTTP server", "`api/http_server.py`", "Serves the local API; goes through the same Gateway"],
    ], [1.6, 2.0, 3.6]),

    # ------------------------------------------------------------------ 5
    ("h1", "The Tango layer"),
    ("h2", "Two backends, one interface"),
    ("p", "The Gateway works with any object that offers the same methods. `TangoBackend` uses PyTango; `SimBackend` "
          "builds fake devices from `data/interface.json` (values that vary slowly, states that change after a "
          "command); `backend_route.py` sends the analyser to its TCP server in the `direct` acquisition mode and "
          "everything else to Tango. The choice is `\"backend\": \"tango\" | \"simulation\"` in the settings or "
          "`--tango` / `--simulate` on the command line."),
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
    ("p", "As the SOLEIL Java tools, the programs use `TANGO_HOST` (on the servers set by the login profile, which "
          "`run.sh` reads; on the Windows PC two redundant databases). A value in `settings.json` or `--tango-host` "
          "overrides it. The backend keeps one `DeviceProxy` per device, created on first use with the timeout "
          "`timeout_ms`; proxies of devices that no open window shows are dropped after "
          "`release_connections_after_s`, with their cached configurations."),
    ("code", "backend_proxy", "tango_access/backend_tango.py (shortened)"),
    ("h2", "Reading"),
    ("code", "read_attribute", "tango_access/backend_tango.py (shortened)"),
    ("p", "Values are converted to plain Python types (numpy arrays to lists, `DevState` to text), so the same dict "
          "serves the widgets, the scans, the API and the MCP server. A value of quality `INVALID` is shown as empty."),
    ("h2", "Writing and type conversion"),
    ("p", "The operator types text; Tango expects a type. The backend reads the attribute configuration (or the "
          "command's input type) and converts: boolean, integer (7.5 is refused for an integer), float, string, enum "
          "by label, arrays as `1, 2.5, 4`. A write to an attribute Tango declares read-only, an unknown command, or "
          "a missing argument are refused **before** anything is sent."),
    ("code", "convert", "tango_access/backend_tango.py (shortened)"),
    ("h2", "Error classification"),
    ("p", "Tango errors are sorted into causes with a hint (`tango_access/errors.py`), used by the read-error log, the "
          "status of the widgets and the read-only test:"),
    ("code", "errors_categories", "tango_access/errors.py - causes and hints"),
    ("h2", "What the programs know about the devices"),
    ("p", "`data/interface.json` was extracted once from the COOX project (`extract/`): every device with its "
          "attributes and commands, the equipment, the screens and pictures. It is **not edited by hand**: what the "
          "real system showed to be different (attributes removed, read-only, of another type, renamed commands, "
          "commands needing an argument, attributes to add) is in `config/tango_corrections.json`, applied when the "
          "file is loaded (`config/corrections.py`). A device that is not in it at all (new hardware) is added there "
          "too, in `add_devices` (section 9), so the extracted file stays as it was."),
    ("h2", "Encoding of units"),
    ("p", "The SOLEIL C++ device servers send texts such as `\u00b0C` and `\u00b5m` in latin-1, which PyTango "
          "decodes as strict UTF-8. The backend sets `ORBnativeCharCodeSet=UTF-8` before `tango` is imported, so that "
          "omniORB converts the strings; a fallback (`_FallbackConfig`) rebuilds a configuration from one read if it "
          "ever fails again."),
    ("h2", "The analyser: a LabVIEW program that is a Tango device"),
    ("p", "The MBS analyser is driven by the LabVIEW program `GenAcqTE.vi`, built with the SOLEIL Tango binding for "
          "LabVIEW: it *is* the Tango device `i12-m-cx1/ex/mbs` and exists only while the VI runs. The scans use only "
          "the methods of `acquisition/analyser.py` (`Analyser`); its attribute names are in `config/acquisition.json` "
          "(`analyser.attributes`, `readbacks`). Because the device has no state machine, the Python side refuses to "
          "write while it is RUNNING, FAULT or UNKNOWN, and checks lens mode and pass energy against the analyser's "
          "own lists. The other acquisition mode, `direct`, talks to the VI's TCP server (`acquisition/mbs_tcp.py`; "
          "`docs/python_control/ACQUISITION_MODES.md`)."),
    ("code", "analyser", "acquisition/analyser.py (shortened)"),

    # ------------------------------------------------------------------ 6
    ("h1", "Safety"),
    ("safe", "On srv11 / srv12 the access switch decides whether anything can be sent (section 2). Whatever the "
             "switch, every action from a window is confirmed and logged, and every scan is checked before anything "
             "moves. This section describes how."),
    ("h2", "The switch and its settings"),
    ("table", ["Setting in config/settings.json", "Meaning"], [
        ["`read_only`", "true: no command, no attribute write, no real scan, no emergency command"],
        ["`allow_unlock_in_ui`", "false: the \u201cRead-only\u201d box in the header cannot be unticked"],
        ["`agent_control_enabled`", "false: the HTTP API and the MCP server can read and dry-run, never act (Part 3)"],
    ], [2.2, 4.6]),
    ("p", "The command line can only add safety: `--read-only` forces read-only and forbids unlocking, whatever the "
          "file says. On the servers `site/sitecustomize.py` sets these from the access switch."),
    ("code", "settings_cli", "config/settings.py"),
    ("h2", "Two independent locks"),
    ("p", "**Lock 1** is the Gateway: `command()`, `write_attribute()` and `emergency_command()` raise `ReadOnlyError` "
          "before anything is sent. **Lock 2** is in the Tango backend: it refuses on its own unless a function installed "
          "by the Gateway says writes are allowed. A backend created without a Gateway - a test script, an interactive "
          "session - is therefore read-only by construction."),
    ("code", "gateway_guard", "tango_access/gateway.py (shortened)"),
    ("code", "backend_guard", "tango_access/backend_tango.py (shortened)"),
    ("h2", "Checks of values"),
    ("ul", [
        "**Motor limits of the panels** (staff card *Motor limits*, `config/motor_limits.py`): every value typed in a "
        "panel, keyed by device/attribute; when switched on, a value outside is refused before the confirmation box.",
        "**Scan limits** (`motors.axes.<axis>.limits` of `config/acquisition.json`): a scan with a value outside is "
        "refused before anything moves.",
        "**Anti-collision** (`acquisition/preflight.py` with `stage_model/`): every stage state of a scan or a Go to "
        "position against the analyser cone and the bodies of the optic in use (section 7).",
        "**No hand moves during a scan** (`acquisition/scan_guard.py`, `scan_guard` of `config/acquisition.json`): "
        "while a scan runs anywhere (this program, or the scan lock of srv11 / srv12 / the Assistant), a write or a "
        "command to a main chamber motor from a panel, a one-key position, a homing, the API or the Beamtime "
        "Assistant's moves is refused before anything is sent; STOP always passes.",
    ]),
    ("h2", "Confirmations"),
    ("table", ["Action", "Confirmation"], [
        ["Set a value, a command button", "Always (device, current and new value; default answer No); stop-like commands are sent at once"],
        ["STOP of a group, STOP ALL MOTORS", "None, sent at once"],
        ["One-key position, one-key homing", "A box lists every move or step"],
        ["CLOSE FRONT END", "Asked once"],
        ["Start a scan", "A box lists all settings; \u201cGo back\u201d is the default"],
    ], [2.2, 4.6]),
    ("h2", "Audit trail"),
    ("p", "Every attempt to act is written to `logs/actions.log`: `REFUSED` (by the switch, an interlock or the backend "
          "lock), or `SENT` followed by `OK` or `FAILED` with Tango's answer; emergency actions are marked `EMERGENCY`. "
          "Every failed read is written once to `logs/tango_read_errors.log` with `RECOVERED` when it works again. "
          "Log files rotate at 2 MB."),
    ("code", "actions_log", "logs/actions.log"),
    ("h2", "Exclusive groups (HU60 / HU256)"),
    ("p", "The control room chooses the undulator. The operator selects the undulator in use in the Undulator panel; "
          "the Gateway then refuses every command and write to the other one. The choice is kept in "
          "`config/state.json`. Emergency commands ignore this lock but not the read-only switch."),
    ("h2", "Emergency actions"),
    ("p", "`CLOSE FRONT END` has priority over `STOP ALL MOTORS`, and both over everything else. One worker thread "
          "serves a priority queue; before the first command leaves, the one-key position and the scan running in "
          "this process are ended, so they cannot send a new move after the stop. The targets are in "
          "`config/emergency.json` (section 9 when a motor changes)."),
    ("code", "emergency", "runtime/emergency.py (shortened)"),
    ("h2", "What this protection does not cover"),
    ("safe", "The protection covers **these programs** only. ATKPanel, Jive and Astor are separate Java programs that "
             "talk to Tango directly (opened with their read-only options while the program is read-only), and COOX "
             "and other clients remain able to write. **An independent guarantee needs Tango Access Control (TAC) on "
             "the control system side; this is a question for the SOLEIL IT department.**"),

    # ------------------------------------------------------------------ 7
    ("h1", "The scan engine"),
    ("p", "This section describes how a scan runs underneath, the same for every scan window. How to change a scan "
          "window, or make a new scan from these pieces, is Part 2."),
    ("h2", "Three levels"),
    ("table", ["Level", "File", "Does"], [
        ["Scan window form", "`acquisition/scans.py` (a `Scan` class per window)", "Fields of the form (schema), "
         "their check, and `plan()`: turns the form into a `Plan`"],
        ["The generic scan", "`acquisition/generic.py` (`Plan`, `check`, `execute`, `_Runner`)", "As the SOLEIL "
         "ScanServer: 0-2 axes x a sensor, an optional outer loop; one loop and one set of checks for every scan"],
        ["The engine", "`acquisition/engine.py` (`ScanManager`, `ScanContext`)", "One scan at a time in a worker "
         "thread: moves (with DISABLE / OFF handling), the analyser, the data writers, pause / stop, events to the "
         "windows and the Data viewer"],
    ], [1.4, 2.4, 3.2]),
    ("p", "A `Plan` holds: the axes (any axis of `motors.axes`, the deflector `DeflX`, the photon energy `hv`); the "
          "sensor (`mbs` the analyser, `mcp` the CX0 camera, `attributes` Tango attributes read after a dwell time, "
          "`detectors` extras only); the analyser regions; an outer loop (sample positions, photon energies); "
          "`before` moves; extras read at every point; a `post` function giving a one-line result."),
    ("h2", "What happens when Start is pressed"),
    ("ul", [
        "`Scan.clean` fills the defaults, converts the types and checks the form;",
        "`preflight` reads the positions now and runs `generic.check`: scan limits, anti-collision on every stage "
        "state, size of a 2D file, the data connection, the scan lock (one scan across srv11, srv12 and the Assistant);",
        "the start box lists the settings; VS.10 (the beam shutter) is asked about for a scan measuring the beam;",
        "`ScanManager` runs `Scan.run` -> `generic.execute` in its worker thread; each point: moves "
        "(`ScanContext.move`), measure, write the point (NeXus writer, live data for the Data viewer);",
        "between two points the runner calls `ScanContext.between_points` (pause, beam loss watch, automatic corrections);",
        "at the end (finished, stopped or failed) the file is closed with its state, the result written, the lock released.",
    ]),
    ("h2", "Moves and motors that are not ready"),
    ("p", "A move writes the axis's attribute and waits until the device state leaves `motors.moving_states` (at most "
          "`move_timeout_s`; still moving after it: `stop_command` is sent). Before each move the engine reads the "
          "state. A PowerPMAC axis is **DISABLE** for a while after a move and refuses a position: the scan waits "
          "(`disable_wait_s`) and retries. An axis left disabled too long can switch itself **OFF**: the scan sends "
          "`on_command` and goes on (`switch_on_when_off`). An axis already at its position (`tolerance`) is not "
          "written. The one-key positions and homing use the same rules (`acquisition/motion.py`)."),
    ("code", "engine_ready", "acquisition/engine.py (shortened)"),
    ("h2", "Failures during a scan"),
    ("p", "**A device that stops answering for a while** (timeout, server unreachable, busy): a motor state, a write or "
          "the analyser state failing with a connection error is tried again for `communication.grace_s` / "
          "`analyser.comm_grace_s` (`acquisition/comm.py`); the log says CONTACT LOST and contact back; STOP SCAN works "
          "meanwhile. A motor reading UNKNOWN or INIT is not taken as the end of its move. Lost for longer: the scan "
          "stops, the analyser is stopped, the points measured are in the file."),
    ("p", "**The data disk lost**: before each point the NeXus writer checks its folder in a helper thread "
          "(`probe_timeout_s`). A folder that does not answer, or a write that fails, continues the file in a "
          "**rescue file** on this computer (`<name>_rescue.nxs`). A disk that hangs inside an HDF5 write cannot be "
          "rescued in HDF5: after `stall_s` the scan stops and the points in memory are saved as `.npy` + `.jsonl`."),
    ("p", "**A beam loss** (the box *Restart after beam loss*, `acquisition/beam_watch.py`): the front end closed or the "
          "ring current low closes VS.10 and pauses; when the beam is back the scan goes back a few points "
          "(`ScanRewind`; the points are removed from the file and the viewer) and goes on."),
    ("h2", "The NeXus file"),
    ("p", "Every real scan writes **one NeXus file** (`acquisition/nexus_file.py`) in the ANTARES (COOX) layout that "
          "ARPES viewer's reader opens. The file is opened, one point appended and closed at every point, from a "
          "background writer thread, so a scan stopped, failed or crashed keeps its points (attribute `state`). What "
          "it records about the beamline at the start of each step and at every point is set in the card Data "
          "format (`acquisition/data_format.py`). The file name is `<prefix>_<YYYY-MM-DD_HH-MM-SS>.nxs`, in the folder "
          "of the data connection. The SOLEIL data recorder (RecordingManager, TangoRecorder) is not used."),
    ("h2", "Live data and the Data viewer"),
    ("p", "Scan windows hold no data. The engine writes live records to `scan_results/_live/` (`acquisition/livedata.py`): "
          "`live.jsonl` with one line per point, the analyser cut binned (at most a few hundred kB per point) in "
          ".npy files written under a temporary name and renamed, so the viewer never reads half a file. The Data "
          "viewer is a separate program that only reads these files; its requests to move (*Go to*), to stop, or to "
          "fill a scan form are short messages to Data acquisition, which checks and runs them as any scan step."),
    ("code", "livedata", "acquisition/livedata.py (shortened)"),
    ("h2", "The data connection (Data storage)"),
    ("p", "`acquisition/ruche_link.py` keeps the data only in the project folder on Ruche. A proposal's folder is "
          "readable and writable by the proposal account only: at *Connect* the password goes once into the "
          "terminal of `su <proposal>` (never stored), which starts a small **helper** as the proposal account "
          "talking to the program over two pipes. Every access to the project folder goes through it. A proposal's "
          "scan is written in a private staging folder of the srv5 spool and moved to Ruche by the helper after "
          "the scan; com-antares needs no password and is written directly. The state is in "
          "`~/.antares_ruche_link.json`, the last project in `~/.antares_last_project.json` (both 0600)."),
    ("code", "ruche_link", "acquisition/ruche_link.py (shortened)"),
    ("h2", "Current optics and the anti-collision model"),
    ("p", "The optic in use is one global setting, `~/.antares_current_optics.json`, written and read by "
          "`config/current_optics.py` (both programs). The anti-collision check (`acquisition/preflight.py`) builds "
          "QuickAlignment's stage model (`stage_model/`, the newest calibration of `config/stage_alignment/`) for "
          "that optic with the positions read now, and tests every stage state of the scan against the analyser "
          "cone and the optic's bodies (none for the macro mirror). Rotation scans use the same model to keep the "
          "sample point on the beam (`generic.Tracking`)."),
    ("code", "current_optics", "config/current_optics.py and acquisition/preflight.py (shortened)"),

    # ------------------------------------------------------------------ 8
    ("h1", "Resources and robustness"),
    ("h2", "Read only what is shown"),
    ("fig", "memory.png", 0.95, "A page reads its devices only while it is shown; its Tango connections are released a minute after."),
    ("p", "A page subscribes to its values when it is shown and pauses them when another page is shown "
          "(`Scope.set_active`). A slower device is read at once when its page is shown and after a command "
          "(`refresh_now`). The main panel's status bar shows the live count: pages, values, devices, connections."),
    ("h2", "Window life cycle"),
    ("p", "Windows are created with `WA_DeleteOnClose`, so Qt frees the C++ objects when they close. Before that, "
          "the window closes its child windows and releases its page: every subscription and every read-only listener "
          "is removed. A test opens and closes every panel many times and checks that widgets and memory do not grow."),
    ("code", "window_close", "ui/windows.py (shortened)"),
    ("h2", "Separate processes and single copies"),
    ("p", "Each program runs only once per user and server: a second start finds the first one through a local named "
          "pipe, brings it to the front and exits. The same pipe carries short messages, e.g. \"open:<panel>\" to "
          "the main panel, \"stop\", \"goto:{moves}\" and \"range:{...}\" from the Data viewer to Data acquisition. "
          "Each message carries the virtual desktop of the asker, and a window opened for it goes there."),
    ("code", "single_instance", "runtime/single_instance.py (shortened)"),
    ("h2", "The program must not crash easily"),
    ("p", "By default PyQt5 ends the process on an unhandled exception in a slot. The crash guard replaces the "
          "exception hooks of the window thread and of the worker threads: the error is logged and shown in the status "
          "bar, and the program keeps running. Hard crashes are written to `logs/fatal.log` by `faulthandler`. The "
          "program never sends a command when it stops, whether closed, crashed or killed."),
    ("code", "crash_guard", "runtime/crash_guard.py (shortened)"),
    ("h2", "Alarm emails"),
    ("p", "The beamline's alarm emails come from the Tango PANIC system (PyAlarm devices on srv10). The mail server "
          "accepts mail only from srv10, so every email of ANTARES-srv goes through PyAlarm's `SendMail` command "
          "(`runtime/alarms.py`, English and French). `runtime/alarm_notifier.py` (rules in "
          "`config/alarm_rules.json`) watches values with normal, warning and alarm limits."),

    # ------------------------------------------------------------------ 9
    ("h1", "Hardware changes: what to edit"),
    ("p", "The programs name every device in configuration files, never in code: a hardware change is a change of "
          "JSON files, then a check on the beamline. This section lists, for each kind of change, every place to "
          "look. **Search first**: the Tango name of the old device, in the whole repository, shows every use:"),
    ("code", "grep -rn \"i12-m-cx1/ex/sample-mt_st\" programs --include=*.json --include=*.py \\\n"
             "     | grep -v \"/tests/\\|_vendor\\|_apps\\|data/interface.json\\|data/sim_snapshot.json\"",
     "Every use of a device (from the top of ANTARES-srv)"),
    ("h2", "Where a device can appear"),
    ("table", ["File (programs/python_control/...)", "What it holds about a device", "Used by"], [
        ["`data/interface.json` (+ `config/tango_corrections.json`)", "The device itself: attributes, commands, kinds", "Panels, simulation, read-only test"],
        ["`config/layout.json`", "In which panel and group it is shown, its name (`labels`), the STOP of its group", "Main panel and its pages"],
        ["`config/acquisition.json` `motors.axes`", "The scan axis: device, attribute, limits, unit, tolerance, settle time", "Every scan, Go to position, the Beamtime Assistant"],
        ["`config/acquisition.json` other sections", "Detectors (`diodes`, `mcp`), analyser, beam shutter, front end (`beam_loss`), photon energy, polarisation, monitors", "Scans and their checks"],
        ["`config/presets.json`", "One-key positions: axes with device and attribute, targets, order", "Prep chamber, Main Chamber Positions"],
        ["`config/homing.json`", "One-key homing steps and the motors of each procedure", "Homing (staff)"],
        ["`config/emergency.json`", "STOP ALL MOTORS targets, CLOSE FRONT END", "Emergency buttons"],
        ["`config/motor_limits.json`", "Limits of the values typed in the panels (device/attribute)", "Panels (staff card Motor limits)"],
        ["`config/vacuum.json`", "Pressure colour limits per gauge", "Vacuum"],
        ["`config/alarm_names.json`, `alarm_rules.json`", "Readable names and alarm rules", "Alarm emails"],
        ["`stage_model/`, `config/stage_alignment/`", "The geometry of the stage and optics (QuickAlignment)", "Anti-collision, rotation scans, Beamtime Assistant"],
        ["Beamtime Assistant `control/beamline.py`", "`STAGE_AXES`, `OPTIC_AXES`: its short names -> the axes of `motors.axes`", "The Assistant's moves (no device names of its own)"],
    ], [2.4, 2.6, 1.8]),
    ("h2", "A motor replaced, same Tango name"),
    ("p", "When the new motor keeps the device name (only the controller or the motor behind it changed), nothing "
          "of the configuration needs to change. Check on the beamline: the state names during a move (still "
          "`MOVING`? `motors.moving_states`), DISABLE / OFF behaviour (`wait_states`, `off_states`, `on_command`), the "
          "unit and the travel (`limits` in `motors.axes`, `config/motor_limits.json`), the settle time if any "
          "(`motors.axes.<axis>.settle`), and the `Stop` command (STOP buttons, `config/emergency.json`). Run the "
          "read-only test (section 11), then a short Motor scan of that axis."),
    ("h2", "A motor replaced, new Tango name"),
    ("ul", [
        "**The device:** if it is not in `data/interface.json` (all COOX devices are), add it to `add_devices` in "
        "`config/tango_corrections.json`, usually `like` a motor of the same kind, whose attributes and commands are "
        "copied (example below); `data/interface.json` itself is never edited. Attributes missing or different: the "
        "`devices` corrections of the same file.",
        "**Panels:** in `config/layout.json` replace the old name in its group's `devices`, in `labels` (its "
        "displayed name) and, if the old device is gone, add it to `exclude` with a reason (else it appears in "
        "\u201cNot classified yet\u201d).",
        "**Scans:** in `config/acquisition.json` `motors.axes.<axis>` change `device` / `attribute` - the axis name "
        "(e.g. `S-T`) stays, so the scan windows, the Beamtime Assistant and the NeXus files keep working.",
        "**One-key positions and homing:** `config/presets.json` (`axes`), `config/homing.json` (steps, devices).",
        "**Stops and limits:** `config/emergency.json` (if the motor had its own Stop there, or its state composer "
        "changed), `config/motor_limits.json` (key `device/attribute`).",
        "**Check:** `python tools/print_tree.py` (the window tree shows where it is), the tests of Part 2's checklist, "
        "the read-only test on the beamline, then one move and one short scan.",
    ]),
    ("code", '"add_devices": {\n'
             '    "i12-m-cx1/ex/sample-mt_st2": {\n'
             '        "like": "i12-m-cx1/ex/sample-mt_st",      # copy its attributes and commands\n'
             '        "title": "SAMPLE-MT_ST2", "section": "CX1",\n'
             '        "attrs": {"velocity": "number", "offset": {"kind": "number", "editable": true}},\n'
             '        "commands": ["Stop", "On"]\n'
             '    }\n'
             '}',
     "config/tango_corrections.json - a new device (example; comments added here, JSON has none)"),
    ("p", "Without `like` the device has only the attributes and commands listed (`kind`: number, string or bool; "
          "read only unless `editable`). It then appears in \u201cNot classified yet\u201d until a group of "
          "`config/layout.json` names it. Test: `tests/test_tango_corrections.py`."),
    ("h2", "A new motor that scans should use"),
    ("p", "Add an entry to `motors.axes` in `config/acquisition.json` - the name the scans will use, then `device`, "
          "`attribute`, `limits`, `unit` (copy a similar axis). It is then offered in the Motor scan and the "
          "Beamline scan (axes marked `\"staff\": true` only in the staff scans) and recorded in every NeXus file. To "
          "show it in a panel, add it to `config/layout.json` too. A motor of the sample stage or of an optic that "
          "changes the geometry also needs the stage model (QuickAlignment upstream, then `tools/sync_stage_model.py`)."),
    ("code", '"motors": { "axes": {\n'
             '    "S-T":  {"device": "i12-m-cx1/ex/sample-mt_st", "attribute": "position",\n'
             '             "limits": [-7, 7], "unit": "mm"},\n'
             '    "PI X": {"device": "i12-m-cx1/ex/pi", "attribute": "X", "read_attribute": "Xmao",\n'
             '             "limits": [0, 300], "unit": "um", "settle": {...}},\n'
             '    "V slit gap": {"device": "i12-m-c04/op/fent_v.1-mt_ec", "attribute": "position",\n'
             '                   "staff": true, "group": "Beamline optics"}\n'
             '} }',
     "config/acquisition.json - motors.axes (shape; see the file for the real values)"),
    ("h2", "A new detector, diode or Tango value"),
    ("ul", [
        "**Read at every point of a scan** (e.g. a new diode, a temperature): the card *Data format* adds it to the "
        "NeXus file without any file edit; the Beamline scan (staff) reads any Tango attribute as a detector.",
        "**A photodiode used by Beamline Alignment / the M1A correction:** `diodes` in `config/acquisition.json` "
        "(`{label: {device, attribute, label}}`).",
        "**The MCP camera:** `mcp` (camera device, exposure / image / frame attributes, commands, states).",
        "**Shown in a panel:** the device in `config/layout.json` (and in `add_devices` of "
        "`config/tango_corrections.json` if it is new).",
    ]),
    ("h2", "The analyser, the shutter, the front end, the photon energy"),
    ("table", ["Hardware", "Where (config/acquisition.json)"], [
        ["MBS analyser (device, attribute names, lists, settle times)", "`analyser` (`device`, `attributes`, `readbacks`, `choices_fallback`), `analyser_page`; the TCP server: `direct`"],
        ["Beam shutter VS.10 (CX0)", "`beam_shutter` (device, open command, open states)"],
        ["Front end, ring current (beam loss)", "`beam_loss.front_end`"],
        ["Photon energy, monochromator, polarisation", "`photon_energy`, `polarisation` (undulators), `monitors`, `energy_dependent_scans.exit_slit`"],
    ], [2.6, 4.2]),
    ("p", "A different analyser (not the MBS) would need a new class with the same methods as `Analyser` "
          "(`acquisition/analyser.py`, chosen by `analyser.type`): the scans use only those methods."),
    ("h2", "After a hardware change"),
    ("ul", [
        "On the beamline, read only: `python tools/readonly_test.py` (every device of the interface and of the scans: "
        "database, ping, attributes, writable, commands - including the STOP targets).",
        "In simulation (any computer): the tests of the area changed (Part 2, last section).",
        "On the beamline: one move from the panel, one short scan; then `verified: true` where a setting says it.",
        "Note the change in `CHANGELOG.md`; what is still to check in `HANDOFF.md`.",
    ]),

    # ------------------------------------------------------------------ 10
    ("h1", "The Beamtime Assistant: architecture"),
    ("h2", "What it is for"),
    ("p", "A beamtime follows the same path every time: connect the proposal's data folder, say which focusing "
          "optic is in use, load the plate prepared in QuickAlignment, bring each target onto the beam, look at the "
          "SPEM images and maps in ARPES viewer, and measure. The Beamtime Assistant puts these steps in one main "
          "panel, uses the programs the beamline already has for each of them, and adds what joins them: the next "
          "positions computed from what is seen and a safe way to go there."),
    ("fig", "assistant_modules.png", 1.0, "The modules of the Beamtime Assistant. Everything that moves goes through the safety plan."),
    ("h2", "Modules"),
    ("table", ["Folder / file (src/beamtime_assistant/)", "Responsibility"], [
        ["`app.py`, `assistant.py`, `settings.py`", "Start-up; one `Assistant` object per session; settings with defaults (`configs/assistant.json`)"],
        ["`ui/main_panel.py`", "The main panel: Data storage, Current optics, the cards"],
        ["`ui/acquisition_host.py`", "Python Control's Data acquisition and its data connection in this process"],
        ["`ui/workbench.py`, `ui/targets.py`, `ui/move_measure.py`", "Samples & devices, Targets & positions (QuickAlignment's windows), the Go to panel"],
        ["`ui/chamber.py`", "Motor positions; the answers to ARPES viewer's buttons"],
        ["`viewer_app.py`, `viewer_side.py`, `ui/workbench_link.py`, `ui/viewer_link.py`", "ARPES viewer: its start, its adaptation in memory, the link with its windows"],
        ["`stage/`", "The stage model (QuickAlignment), targets, next positions from a SPEM cursor, a line on a map"],
        ["`control/beamline.py`, `control/safety.py`, `control/manual.py`", "Python Control's gateway and scan engine for the Assistant; the safety plan of every move; manual mode"],
        ["`loop/`, `agent/`, `ui/monitor.py`, `ui/assistant_window.py`", "The routine loop, approvals, the agent and its MCP server (Part 3)"],
        ["`python_control.py`", "Where Python Control is (`../python_control`), put on the Python path"],
        ["`_vendor/`, `_apps/`", "Copies of QuickAlignment and ARPES viewer, never edited here"],
        ["`twin/`", "The digital twin: a simulated beamline for tests and screenshots (hidden on the servers)"],
    ], [2.6, 4.2]),
    ("h2", "One process, many windows"),
    ("p", "The main panel is the only window the program opens by itself; every card opens a child window, and "
          "closing the main panel closes them all after a question, sending nothing to the beamline. ARPES viewer is "
          "a process of its own; everything else - QuickAlignment's windows, Data acquisition, Motor positions - "
          "runs in the Assistant's process, which is what lets them share the plate, the stage model and the data "
          "connection."),
    ("h2", "Moves of the Assistant"),
    ("p", "Every move of the Assistant (Go to position) is planned by `control/safety.py`: the axes ordered away "
          "from the analyser and the optic first, every value checked against Python Control's limits, and the plate "
          "checked against the analyser and the optic with QuickAlignment's model after every step. It then goes "
          "through Python Control's Gateway, so the access switch, the locks and the action log apply."),
    ("h2", "Backends"),
    ("table", ["Backend", "Used for", "What can act"], [
        ["`tango`", "The beamline (`--tango`)", "Nothing unless the access switch is on WRITE; then each move through the safety plan"],
        ["`twin`", "Tests and development: a simulated beamline (`twin/world.py`)", "The twin only"],
        ["`manual`", "A PC without Tango: the person moves and measures on the beamline PC", "Nothing: every action is shown, to be done by hand"],
    ], [1.0, 3.2, 2.6]),
    ("h2", "The links between the programs"),
    ("p", "A button of ARPES viewer sends one request to the Assistant (`ui/workbench_link.py`): one local TCP "
          "connection per request (127.0.0.1, a random port, a random token), one JSON line each way. The Assistant "
          "drives ARPES viewer through ARPES viewer's own agent bridge (`ui/viewer_link.py`). ARPES viewer reads the "
          "data connection's state file to list and fetch the project's files."),

    # ------------------------------------------------------------------ 11
    ("h1", "Diagnosis and maintenance"),
    ("h2", "Log files"),
    ("table", ["File", "Content"], [
        ["`logs/app.log`, `app_<program>.log`", "Program log (start, stop, errors)"],
        ["`logs/actions.log`", "Every attempt to act: REFUSED / SENT / OK / FAILED / EMERGENCY"],
        ["`logs/tango_read_errors.log`", "Reads that fail, once per cause, and their recovery"],
        ["`logs/fatal.log`, `logs/startup_error.log`", "Hard crashes; a start that failed before the window existed"],
        ["`scan_results/`", "The result of every scan (`.json`), the live data, the dry-run action lists"],
        ["(servers) `error_logs/`, `operation_logs/`, `logs/launcher_errors.log`, `reports/`", "Failed or refused writes with their traceback; every action; the launcher's messages; the reports of the server tests"],
    ], [2.6, 4]),
    ("h2", "Read-only test tools"),
    ("code", "readonly_test", "Test commands (send nothing)"),
    ("p", "For every device of the interface and of the scans, `tools/readonly_test.py` checks the database entry, "
          "ping, state, the attributes shown, whether the attributes set are writable in Tango and whether the commands "
          "exist (including the targets of the STOP and emergency buttons). It writes a short `error_log` with only "
          "what failed, grouped by cause, plus full text and JSON reports."),
    ("h2", "Automatic tests"),
    ("table", ["Where", "Command"], [
        ["Python Control", "`QT_QPA_PLATFORM=offscreen python tests/<test>.py` (the list is in `CLAUDE.md` and `tests/README.md`)"],
        ["Python Control with real PyTango", "`tests/test_tango_backend.py` (local Tango devices; on srv11 / srv12)"],
        ["Beamtime Assistant", "`python -m pytest` (in `programs/beamtime_assistant`)"],
        ["Repository", "`python -m pytest tests` (run.sh, launchers, install.sh, access switch, server tools)"],
        ["Servers", "`launchers/Server_test.sh`, `check.sh`: one double-click each; reports in `reports/`"],
    ], [2.0, 4.8]),
    ("p", "Long tests are run through `python devtools/timed.py <name> -- <command>`, which says the usual time and "
          "when a run is probably stuck."),
    ("h2", "The technical documents"),
    ("code", "cd docs/technical/tools\n"
             "python diagrams.py en                                   # figures/en/*.png (the diagrams)\n"
             "QT_QPA_PLATFORM=offscreen python assistant_shots.py     # figures/en/bta_*.png (the Assistant)\n"
             "(cd ../../../programs/python_control && QT_QPA_PLATFORM=offscreen python tests/test_ui_panels.py --shots)\n"
             "python build_pdf.py                  # the three parts (or: architecture | ui | ai)\n"
             "python preview.py ../ANTARES-srv_Technical_1_Architecture_EN.pdf /tmp/preview   # contact sheets",
     "Commands (reportlab, matplotlib; Liberation or Arial fonts)"),
    ("p", "Text: `content_architecture.py` (this part), `content_ui.py` (Part 2), `content_ai.py` (Part 3); code "
          "excerpts: `snippets.py`. Update this part only when the architecture, the deployment or a hardware "
          "procedure changes."),

    # ------------------------------------------------------------------ A
    ("h1", "Appendix: origin in COOX"),
    ("p", "The COOX project was a Java supervision application: equipment instances in an engine file, views placing "
          "visuals at absolute positions, each visual linking a model to a Java bean that talks to Tango; sequences "
          "(scans, homing, predefined positions) were Passerelle workflows. Python Control was built from it once: "
          "`extract/` decoded the binary files and wrote `data/interface.json` (every device with its attributes and "
          "commands, the screens and pictures)."),
    ("fig", "extraction.png", 0.95, "The one-time extraction: the chain instance -> visual -> bean gives every COOX widget its Tango device."),
    ("table", ["Aspect", "COOX project", "Python Control"], [
        ["Source format", "Binary files of a graphical editor", "Python text and JSON; readable, versioned"],
        ["Screen layout", "Absolute positions per screen", "Qt layouts built from `config/layout.json`"],
        ["Protection", "User access levels", "Access switch, two independent locks, confirmation of every write, audit log"],
        ["Scans", "Passerelle sequences + ScanServer", "One generic Python scan for every window, checks before the start"],
        ["Data", "RecordingManager / TangoRecorder", "One NeXus file per scan written by the program, point by point"],
        ["Testing", "On the beamline", "Simulation backend; automatic tests off-screen; read-only tests for the real system"],
    ], [1.3, 2.6, 3.1]),
]
