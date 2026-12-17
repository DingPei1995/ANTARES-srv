# -*- coding: utf-8 -*-
"""English text of the technical document of ANTARES-srv (Python Control and the Beamtime Assistant).
Blocks: see build_pdf.build(). Version 2.0 (2 December 2026) joins the former document of Python Control alone
(version 1.0, 17 November 2026, archive/) and the Beamtime Assistant. Keep it up to date when the architecture
changes: it is the reference for the people who maintain these programs."""

META = {
    "file": "ANTARES-srv_Technical_Document_EN.pdf",
    "title": "ANTARES-srv - Python Control and the Beamtime Assistant - Technical document",
    "author": "ANTARES beamline",
    "subject": "Architecture, user interface, Tango connection, safety, data, deployment and maintenance of the "
               "programs of the ANTARES beamline servers",
    "cover_kicker": "SYNCHROTRON SOLEIL  ·  ANTARES BEAMLINE",
    "cover_title": "ANTARES-srv – Python Control and the Beamtime Assistant",
    "cover_subtitle": "Technical document: how the programs are built, how they work together, and how to maintain them",
    "header": "ANTARES-srv – Technical document",
    "header_right": "Version 2.0 · 2 December 2026",
    "footer": "Repository ANTARES-srv · programs/python_control, programs/beamtime_assistant · docs/technical",
    "page": "Page",
    "toc": "Contents",
    "cover_blocks": [
        ("p", "This document describes the two programs of the ANTARES beamline servers (srv11, srv12), kept in one "
              "repository, ANTARES-srv: **ANTARES Python Control**, the hardware interface that replaces the COOX "
              "supervision project (panels, data acquisition, data viewer), and the **Beamtime Assistant**, the "
              "program a beamtime is run from (data connection, sample configuration, targets and positions, ARPES "
              "viewer, data acquisition). It is written for the people who will maintain them: how each part is "
              "built and where it is in the code, how the parts talk to each other, to Tango and to the data "
              "storage, how the beamline is protected, how the programs are deployed, and how to change and test "
              "them. Short excerpts of the real source code are given."),
        ("table", (["Item", "Value"], [
            ["Repository", "ANTARES-srv: `programs/python_control`, `programs/beamtime_assistant`, `docs/`, the "
                           "server files (`run.sh`, `install.sh`, `launchers/`, `site/`, `tools/`, `tests/`)"],
            ["Technology", "Python 3.12 (conda environment `antares` on srv11 / srv12), PyQt5 5.15, PyTango, numpy, "
                           "h5py, matplotlib, pyqtgraph"],
            ["Size", "Python Control about 25,000 lines in 96 files; the Beamtime Assistant about 10,200 lines in "
                     "60 files, plus its copies of QuickAlignment and ARPES viewer"],
            ["Runs on", "srv11 and srv12 (Linux, shared home folder); Python Control also on the Windows PC of the "
                        "analyser (`config/site.json`)"],
            ["State on 2 Dec 2026", "Python Control on Tango on both servers, writing allowed (access switch); motor "
                                    "moves and scans tested on srv12 (1 Dec 2026). The Beamtime Assistant of 2 Dec "
                                    "2026 (Data storage, Current optics, sample configurations, Targets & "
                                    "positions) not yet tried on the beamline"],
            ["Audience", "Beamline staff and developers maintaining the programs; SOLEIL IT"],
        ], [1, 3.2])),
        ("note", "**Conventions.** Paths are relative to the folder of the program concerned "
                 "(`programs/python_control` or `programs/beamtime_assistant`) unless they start with a top-level "
                 "folder of the repository. Code excerpts are copied from the sources and shortened; `...` marks "
                 "removed lines. Screenshots are taken off-screen with simulated devices. The former document of "
                 "Python Control alone (version 1.0, 17 Nov 2026, English and French) is in `docs/technical/archive/`."),
    ],
}

BLOCKS = [
    # ------------------------------------------------------------------ 1
    ("h1", "Introduction"),
    ("h2", "Purpose of this document"),
    ("p", "The ANTARES beamline was operated through a COOX supervision project. Since November 2026 two Python "
          "programs take over on the beamline servers. **Python Control** keeps the functions of the COOX screens "
          "(vacuum, optics, undulator, main chamber, homing) and adds a data acquisition program of its own. The "
          "**Beamtime Assistant** brings together what a user needs during a beamtime: the connection to the data "
          "storage of the proposal, the sample configuration prepared in QuickAlignment, the positions of the "
          "targets, ARPES viewer, and Python Control's data acquisition."),
    ("p", "The document answers the questions of someone who has to understand, change or repair these programs:"),
    ("ul", [
        "What runs where, and how are the programs started and deployed on srv11 / srv12? (sections 2 and 3)",
        "How is Python Control built: layers, user interface, readings, memory, safety, Tango? (sections 4 to 9)",
        "How are scans made and where do the data go? (section 10)",
        "How is the Beamtime Assistant built, and how does each of its windows work? (sections 15 to 21)",
        "How is the beamline protected against a wrong move, from a person or from an agent? (sections 8 and 19)",
        "How are the programs tested, and what must be done after a change? (section 22)",
    ]),
    ("h2", "The two programs in one sentence each"),
    ("table", ["Program", "What it is", "Started from"], [
        ["ANTARES Python Control", "The hardware interface of the beamline: one main window with a page per panel "
                                   "(vacuum, prep chamber, undulator, optics, main chamber, trend, homing), the Data "
                                   "acquisition program (scans, NeXus files) and the Data viewer",
         "desktop icon *ANTARES main panel* (`launchers/ANTARES.sh`)"],
        ["Beamtime Assistant", "The program of a beamtime: Data storage (the proposal's folder on Ruche), Current "
                               "optics, Samples & devices, Targets & positions (QuickAlignment), ARPES viewer, Data "
                               "acquisition (Python Control's, in its process), Motor positions, an AI assistant",
         "desktop icon *Beamtime Assistant* (`launchers/BeamtimeAssistant.sh`)"],
    ], [1.5, 3.9, 1.8]),
    ("p", "The Beamtime Assistant uses Python Control **where it is** (`programs/python_control`, no copy): the "
          "Data acquisition it opens, its data connection and its gateway to Tango are Python Control's own code. "
          "Python Control does not depend on the Beamtime Assistant."),
    ("h2", "Current status"),
    ("table", ["Area", "Status", "Evidence"], [
        ["Python Control: all windows, panels and child windows", "Verified in simulation", "`tests/test_ui_panels.py`, 113 checks (off-screen)"],
        ["Python Control: reading the real ANTARES Tango system", "Verified (12 Nov, 27 Nov 2026)", "read-only test tools, reports in `reports/`"],
        ["Writing, commands, motor moves (access switch on WRITE)", "Verified on srv11 / srv12 (30 Nov 2026)", "a motor moved, the capillary stopped, valves opened / closed"],
        ["Scans: SPEM, Focus, Map/Cut, Photon energy, Scan sequence, Motor scan", "Tested on srv12 (1 Dec 2026)", "`tests/scan_tests/`, reports `scan_test_*`"],
        ["NeXus file per scan, data connection to Ruche", "Verified in tests; Ruche access steps verified on srv12", "`tests/test_ruche_link.py` (59 checks), `tools/ruche_access_test.py`"],
        ["Beamtime Assistant (state of 2 Dec 2026)", "Verified in simulation", "`python -m pytest` (84 tests) in `programs/beamtime_assistant`"],
        ["Beamtime Assistant on the beamline", "**Not yet**", "tests on srv11 / srv12 still to be done"],
    ], [2.4, 1.6, 2.6]),
    ("h2", "Key figures"),
    ("tiles", [("25 000", "lines of Python Control, 96 files"), ("10 200", "lines of the Beamtime Assistant, 60 files"),
               ("206", "Tango devices known to the interface"), ("2", "desktop icons (install.sh)"),
               ("1", "door to Tango per process: the Gateway"), ("1", "data connection: ruche_link"),
               ("1", "global optic in use: current_optics"), ("~500", "automatic checks and tests")]),
    ("h2", "Glossary"),
    ("table", ["Term", "Meaning in this document"], [
        ["COOX", "The former supervision project of the beamline: screens made in a Java graphical editor, stored in binary files"],
        ["Device / attribute / command", "Tango notions: a device (e.g. `i12-m-cx1/ex/pi`) has attributes (values) and commands"],
        ["Gateway", "The single object through which a process of Python Control reads and acts (`tango_access/gateway.py`)"],
        ["Access switch", "READ ONLY / WRITE for every program started on the servers (`~/.antares_access`, `launchers/Access_switch.sh`)"],
        ["MBS", "The electron analyser; its LabVIEW program `GenAcqTE.vi` is the Tango device `i12-m-cx1/ex/mbs`"],
        ["Ruche", "SOLEIL's data storage; a proposal's folder (`/nfs/ruche-antares/antares-users/<proposal>`) is readable and writable by the proposal account only"],
        ["srv5 spool", "`/nfs/srv5/spool1/tangorecorder/<project>/`: where a scan's file is written before it goes to Ruche, and the private work folder of the data connection (`.antares/`)"],
        ["Data connection", "Python Control's `acquisition/ruche_link.py`: the project (proposal number and password, or com-antares) and the folder of the new files"],
        ["com-antares", "The commissioning account and project; its folder on Ruche is reached directly (`antares-soleil/com-antares`)"],
        ["Current optics", "The focusing optic in use, one setting for every program: zone plate + OSA, capillary, or macro mirror (no optic at the sample)"],
        ["QuickAlignment", "The stage-alignment program of ANTARES (repository ANTARES-stage-alignment): plate, samples, stage model, anti-collision; its windows are used by the Beamtime Assistant"],
        ["Sample configuration", "A QuickAlignment session (`.json`): the plate, the samples and devices with their positions and heights"],
        ["Proposal (Assistant)", "A move or scan of the Beamtime Assistant waiting for a person's approval (`loop/proposals.py`)"],
        ["MCP", "Model Context Protocol: how an AI agent calls the tools of a program"],
        ["Digital twin", "The Beamtime Assistant's simulated beamline (`twin/`); brought up to the Assistant of 7 and 15 Dec 2026, hidden (not on the servers' desktops)"],
    ], [1.6, 5]),

    # ------------------------------------------------------------------ 2
    ("h1", "The repository ANTARES-srv"),
    ("h2", "What is where"),
    ("table", ["Path", "Content"], [
        ["`programs/python_control/`", "ANTARES Python Control (its `README.md`, `FOLDERS_AND_UPLOAD.md`, `PythonVersion-File-Guide-EN.md`)"],
        ["`programs/beamtime_assistant/`", "The Beamtime Assistant (package `src/beamtime_assistant`, `configs/`, `tests/`, its `CLAUDE.md`)"],
        ["`docs/technical/`", "This document; `tools/` builds it (`content_en.py`, `build_pdf.py`, `diagrams.py`, `assistant_shots.py`)"],
        ["`docs/python_control/`", "Window tree, screenshots, acquisition modes of Python Control"],
        ["`docs/beamtime_assistant/`", "The user guide of the Beamtime Assistant and its images"],
        ["`run.sh`, `install.sh`, `check.sh`", "Start one program with the conda environment; install it and the desktop icons; check a server (read only)"],
        ["`launchers/`", "One script per thing to start (main panel, Beamtime Assistant, access switch, server test, single panels, ARPES viewer, Data viewer)"],
        ["`site/sitecustomize.py`", "What the servers need on top of the programs, applied at start-up (section 3)"],
        ["`tools/`, `tests/scan_tests/`, `reports/`", "Server tests (one double-click each) and their reports"],
        ["`tests/`", "Tests of the repository's own files (`python -m pytest tests`)"],
        ["`HANDOFF.md`, `UPSTREAM.md`", "State of the work and next steps; where the programs came from and what is copied"],
    ], [2.2, 4.6]),
    ("h2", "Upstream and downstream"),
    ("p", "Since 30 Nov 2026 the two programs are **edited in this repository**; the former repositories "
          "(ANTARES-Python-Control, ANTARES-beamtime-advisor) are no longer the source. The Beamtime Assistant "
          "carries copies of two other programs, never edited by hand: parts of QuickAlignment "
          "(ANTARES-stage-alignment) in `src/beamtime_assistant/_vendor/`, and ARPES viewer in "
          "`src/beamtime_assistant/_apps/`. They are refreshed with `devtools/sync_upstream.py`, which records "
          "the upstream commits in `UPSTREAM.md` (section 20)."),
    ("h2", "Rules of the owner"),
    ("ul", [
        "After every change: the tests, then merge into `main` and push.",
        "Every test on the servers is one double-click (icon *ANTARES server test*, now in `launchers/`), and writes a report in `reports/`.",
        "Numbers are always written and read in the standard format (`1234.5`), never in the locale of the system.",
        "English documentation; a short Chinese summary in `README.md` / `HANDOFF.md` is fine.",
        "The programs' own windows are used as they are (QuickAlignment, ARPES viewer, Python Control): they are adapted from outside, not redrawn.",
    ]),

    # ------------------------------------------------------------------ 3
    ("h1", "Deployment on srv11 and srv12"),
    ("fig", "srv_overview.png", 1.0, "Figure 1 - What runs on the servers, what each process reaches, and where the data go."),
    ("h2", "Installation"),
    ("p", "`install.sh` (once, and again after a change of `environment.yml`) makes or updates the conda "
          "environment `antares` with the servers' conda (`/usr/Local/miniforge3`, SOLEIL's mirror of conda-forge) in "
          "`~/miniforge3/envs/antares`, and writes **two desktop icons**: *ANTARES main panel* and *Beamtime "
          "Assistant* (2 Dec 2026). The other launchers stay in `launchers/` and are started from the file manager "
          "or a terminal. srv11 and srv12 share the home folder: one installation serves both. `check.sh` then "
          "checks the environment and the connection, read only, and writes a report."),
    ("h2", "Starting a program: run.sh"),
    ("p", "Every launcher calls `run.sh <program>` (`control`, `viewer`, `assistant`, `arpes`). It is a login "
          "shell, so `TANGO_HOST` and the rest of the profile are set even for a double-click; it clears the "
          "profile's `PYTHONPATH` / `LD_LIBRARY_PATH` (the Python 3.6 packages of `/usr/Local/pyroot` break the "
          "environment's numpy), puts `site/` first on the Python path, reads the access switch and the window "
          "scale, and detaches the program from the terminal (its messages go to `logs/launcher_errors.log`)."),
    ("code", "run_sh", "run.sh (shortened)"),
    ("h2", "The access switch"),
    ("p", "The word `read` or `write` in `~/.antares_access` (`launchers/Access_switch.sh` changes it; missing = "
          "WRITE, the default since 30 Nov 2026) decides for every program started afterwards: on WRITE Python "
          "Control starts with control enabled (each action still confirmed and logged), the Beamtime Assistant may "
          "act (each move through its safety checks and approved in its window); on READ nothing can be sent. A "
          "program takes the mode when it starts."),
    ("h2", "site/sitecustomize.py: the server specifics"),
    ("p", "Python imports `sitecustomize` at start-up; this one patches the programs in memory, without changing "
          "their code, when the modules concerned are imported:"),
    ("table", ["Module patched", "What changes on the servers"], [
        ["`config.settings` (Python Control)", "The access switch: WRITE on Tango -> `read_only` false with control enabled; otherwise locked read only; `--read-only` always wins"],
        ["`beamtime_assistant.settings`", "The same switch for the Assistant (`tango.read_only`, `allow_unlock`, `agent_control_enabled`); Motor positions starts Python Control's own program (`python_control.launch`); the AI assistant card hidden"],
        ["`tango_access.gateway`", "Every failed or refused write also to `error_logs/write_errors_<date>.log`; every action to `operation_logs/`"],
        ["`runtime.atk`, `runtime.tango_tools`", "ATKPanel, Jive, Astor started with the Linux scripts of TangoRoot"],
        ["NeXus folder", "`ANTARES_NEXUS_DIR`: the local fallback folder of the scans' files (`test_data/`)"],
    ], [2.2, 4.6]),
    ("h2", "Server tests"),
    ("p", "A test on the servers is one double-click: `launchers/Server_test.sh` runs `tools/server_test.sh` (the "
          "test of the current development step), asks what was seen and writes "
          "`reports/<test>_<server>_<time>.txt`; the scan tests (`tests/scan_tests/Test_<scan>.sh`) start Data "
          "acquisition alone on one scan window, record every scan, check the NeXus files and write "
          "`reports/scan_test_<window>_<server>_<time>.txt`. The owner sends the reports; the fixes follow."),
    ("h2", "The Windows PC of the analyser"),
    ("p", "Python Control also runs on the Windows PC where `GenAcqTE.vi` runs (`config/site.json` = "
          "`analyser_pc`): double-click `.pyw` launchers, Python from an offline kit (`Setup_Python.bat`), Java "
          "for ATKPanel / Jive / Astor. The rest of this document describes the servers unless it says otherwise."),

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
        "**Read only what is shown.** A page subscribes to its values when it is shown and pauses them when another "
        "page is shown or it closes; idle Tango connections are released. The main chamber motors are read every second, "
        "the other motors and the valves every 2 s, "
        "the vacuum gauges and pumps every 10 s (3 s in the main and preparation chambers).",
        "**Separate programs.** Control panels, data acquisition and data display run in separate processes and "
        "share no memory: a problem in one cannot freeze the others.",
        "**Closing never acts.** Stopping, closing or crashing the program sends nothing to the beamline.",
        "**Testable without a beamline.** A simulation backend with fake devices lets every window and scan be "
        "tested off-screen.",
    ]),
    ("h2", "Layers inside one program"),
    ("fig", "architecture.png", 0.9, "Figure 2 - The layers of one process. Arrows show who calls whom; the red layers are where the read-only switch is enforced."),
    ("table", ["Layer", "Files", "Responsibility"], [
        ["UI", "`ui/*.py`, `widgets/*.py`", "Windows, pages, device tables, buttons. Never calls Tango, never blocks on the network."],
        ["Scope", "`widgets/base.py`", "Per page: subscriptions to values, enabling / disabling controls with the switch, confirmation boxes."],
        ["Poller", "`tango_access/poller.py`", "Background reading of every subscribed value; results go back to the window thread through a Qt signal."],
        ["Gateway", "`tango_access/gateway.py`", "The single door: read-only switch, exclusive groups (HU60 / HU256), audit log, read-error log."],
        ["Backend", "`tango_access/backend_tango.py`, `backend_sim.py`", "PyTango (or fake devices): proxies, timeouts, type conversion, a second read-only lock."],
        ["Services", "`acquisition/`, `runtime/emergency.py`, `api/`", "Scans, one-key positions and one-key homing, emergency actions, the HTTP API and MCP server. All go through the Gateway."],
        ["Data", "`data/interface.json`, `config/*.json`", "What exists (from COOX) and how it is shown (hand-written)."],
    ], [1, 2.1, 4]),
    ("h2", "Process model"),
    ("fig", "processes.png", 0.92, "Figure 3 - The programs of Python Control. Each has its own memory; they communicate through Tango and through files."),
    ("table", ["Program", "Started by", "Talks to Tango", "Local API"], [
        ["Main panel (`run.sh control`, `ANTARES.pyw`)", "desktop icon *ANTARES main panel*", "yes (own Gateway and Poller)", "127.0.0.1:8765 if enabled"],
        ["One panel alone `apps/*.pyw`, `launchers/apps/`", "launcher", "yes", "8765 if free"],
        ["Data acquisition", "the Beamtime Assistant (in its process, section 21); alone for the scan tests", "yes (own Gateway, Poller, scan engine)", "8766 when alone"],
        ["Data viewer `Data_Viewer.pyw`", "each scan window", "**never** (reads result files only)", "-"],
        ["MCP server `python -m mcp_server`", "the MCP client (agent)", "yes, through `api/service.py`", "stdio"],
        ["ATKPanel, Jive, Astor (Java)", "buttons of the panels", "directly (outside this program)", "-"],
    ], [2.2, 1.7, 2.1, 1.2]),
    ("h2", "Source tree"),
    ("table", ["Folder", "Content"], [
        ["`ui/`", "Windows and pages: start-up (`app.py`), window classes (`windows.py`), panels (`pages.py`), vacuum, trend, acquisition, Data viewer"],
        ["`widgets/`", "Building blocks: `Scope`, value fields, state chips, Set fields, STOP buttons, device table, style sheet"],
        ["`tango_access/`", "The only code that talks to the control system: Gateway, backends, poller, interlock, error classification"],
        ["`acquisition/`", "Scan engine, the five scans, one-key positions (`presets.py`) and one-key homing (`homing.py`) on a common runner that waits for DISABLE axes (`motion.py`), analyser interface, live data for the viewer"],
        ["`config/`", "Settings, layout, emergency list, presets, homing texts and their one-key steps, acquisition names, pressure limits, Tango corrections"],
        ["`extract/`", "Reader of the COOX binary files and builder of `data/interface.json` (run once)"],
        ["`api/`, `mcp_server/`", "HTTP API and MCP server for agents, generated reference `mcp_server/API.md`"],
        ["`runtime/`", "Crash guard, launcher, single instance, emergency manager, ATK / Jive / Astor launchers"],
        ["`tools/`, `tests/`", "Read-only connection tests, ATK test, acquisition monitor; automatic test scripts"],
        ["`stage_model/`", "Copy of the core of ANTARES-stage-alignment: the stage model used by the anti-collision check and the rotation scans"],
        ["`config/current_optics.py`", "The global optic in use, shared with the Beamtime Assistant (section 16)"],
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
        "**One window, the pages on the left (as COOX; owner, 2026-12-14, before: one window per function).** The main "
        "panel and Data acquisition each show a list of pages on the left and the page on the right; the overview keeps "
        "the cards (3 a row, filling the width, a click on a card opens it). The pages are the former windows, embedded by `ui/shell.py` "
        "(`AppContext.open_window`); a window opened from a page is an entry below it and closes with it. The Analyser "
        "page, Data format and the Data viewer stay windows of their own. `\"ui_layout\": \"windows\"` gives one window "
        "per function again.",
        "**No long texts on the pages.** What the README and the user guide explain is in the tooltips of the titles "
        "and fields; only short warnings about the state stay on the page.",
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
    ("shot", "01_main_panel.png", 1.0, "Figure 4 - Main panel: beamline map (upstream to downstream; sector valves are clickable) and one card per panel. Header: data source, read-only state, emergency buttons."),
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
    ("shot", "06_chamber.png", 0.95, "Figure 5 - Main Chamber Positions: optics on the left, sample stage on the right. One STOP per group; read value and new value + Set on each line; ATK right after the buttons."),
    ("table", ["Widget", "File", "Behaviour"], [
        ["`StateChip`, `ValueField`, `PressureField`", "`widgets/indicators.py`", "Show state and values; long texts elided with the full value in the tooltip; pressures coloured by limits and Tango alarm quality"],
        ["`SetEntry`", "`widgets/controls.py`", "Input field + Set beside the read value. Enter or Set opens the confirmation box (current -> new)"],
        ["`CommandButton`", "`widgets/controls.py`", "One Tango command, after confirmation; stop-like commands are red and sent at once"],
        ["`StopButton`", "`widgets/controls.py`", "The one red STOP of a group: `StopAll` of the group and `Stop` of its devices, no confirmation"],
        ["`AtkButton`", "`widgets/controls.py`", "Opens ATKPanel for the device, read-only (`-ro`) while the program is read-only"],
        ["`DeviceTable`", "`widgets/device_table.py`", "Several devices as one grid: columns line up, one row per value"],
    ], [1.8, 1.6, 3.6]),
    ("h2", "Vacuum"),
    ("shot", "02_vacuum.png", 1.0, "Figure 6 - Vacuum synoptic, laid out after the COOX \u201cVacuum Synoptic\u201d: chambers in three rows, valves between them, pumps and gauges with coloured pressures."),
    ("p", "The vacuum panel is organised by chamber, not by device type. Each chamber box has the same height; "
          "\u201cDetails\u201d opens one chamber with every valve, pump and gauge. Pressure colours come from "
          "`config/vacuum.json` (green below `good_below`, yellow below `warn_below`, red above), per device, per type "
          "or by default; the Tango alarm quality also counts. COOX only used the Tango alarm quality; the numeric "
          "limits are new and are still starting values to be adjusted by the beamline."),
    ("shot", "12_valve_dialog.png", 0.45, "Figure 7 - Valve window: which two chambers the valve connects, its state, Open and Close (each asks for confirmation)."),
    ("h2", "Other panels"),
    ("table", ["Panel", "Content"], [
        ["Prep chamber sample stage", "PREVAC manipulator: COOX drawings of the axes and positions, X / Y / R1 / Z, one-key positions (one axis at a time, in a fixed order), each with an Edit button (staff) for its values"],
        ["Undulator", "Machine values (read only), beamline energy with the monochromator energy beside it, undulator in use (HU60 or HU256, only one shown and allowed)"],
        ["Beamline optics", "Mirror M1 (temperature and cooling in their own windows), slits, Wolter mirrors, monochromator"],
        ["Main Chamber Positions", "Zone plate, OSA, capillary, pinhole; sample stage with the one-key position Go To Remove Sample (SN first, as the COOX sequence), piezo stage, sample temperature; live stage drawing"],
        ["Trend", "A new window at each click; two Y axes with unit rules, log / linear, CSV and JSON export; its own reader thread"],
        ["Homing (staff only)", "One button per equipment: the COOX instructions word for word, a one-key homing that follows them (not the older COOX sequences; the differences are listed; none for the Wolter mirrors, which have no written procedure), and the motors concerned"],
        ["Jive, Astor", "The SOLEIL Java tools, started read-only while the program is read-only"],
        ["Motor limits (staff only)", "The limits of every value typed in the panels, keyed by device/attribute: the motors of the beamline optics (M1, slits, monochromator, Wolter), the main and prep chambers, the piezo, the beamline / monochromator / undulator set-points (`config/motor_limits.py`, `ui/motor_limits.py`). Off by default; switched on, they limit the values typed in the panels (`Scope.write`: refused before the confirmation box) and in Data acquisition's scan forms (`engine.load_config`). Defaults in `config/motor_limits.json`; the staff's values in `~/.antares_motor_limits.json`. The anti-collision check before a run is separate and does not use them"],
    ], [1.7, 5]),
    ("shot", "03_prep.png", 0.85, "Figure 8 - Prep chamber: the PREVAC drawings come from the COOX project; the one-key positions list every move and ask before starting."),
    ("h2", "Data acquisition and Data viewer"),
    ("p", "Data acquisition and the Data viewer are described in section 10. On the servers the main panel has no "
          "Data acquisition card: it is opened from the Beamtime Assistant, where the data connection is set."),

    # ------------------------------------------------------------------ 4
    ("h1", "Connection between the UI and the code"),
    ("h2", "The Scope: what a page gives to its widgets"),
    ("p", "Each page (or dialog) owns a `Scope`. Widgets never hold a reference to Tango; they ask their Scope to watch "
          "a value or to send an action. The Scope keeps the list of its subscriptions and of its controls, so that "
          "everything a page started can be ended in one call when the window closes."),
    ("code", "scope_subscribe", "widgets/base.py (shortened)"),
    ("h2", "Read path"),
    ("fig", "read_path.png", 0.92, "Figure 9 - A value goes from Tango to a widget without the window thread ever waiting on the network."),
    ("p", "Values are identified by a key (`attr|device|attribute` or `state|device`). A background loop groups the "
          "subscribed keys by device and gives each device to a worker of a thread pool (8 workers by default). A "
          "device is never read twice at the same time, and a device that fails is left alone for 20 s "
          "(`retry_failed_after_s`) so that a few dead devices do not slow down the others. Devices that share one "
          "controller (`poll_serial_groups`, the PREVAC manipulator by default) are read one after the other by one "
          "worker, never at the same time: their controller also serves COOX. The result comes back "
          "through a Qt signal, which Qt delivers in the window thread; only there are widgets touched."),
    ("code", "poller", "tango_access/poller.py (shortened)"),
    ("h2", "Write path"),
    ("fig", "write_path.png", 0.92, "Figure 10 - A write passes a confirmation box and two independent locks; each refusal is logged and nothing is sent."),
    ("code", "scope_write", "widgets/base.py - Scope.write (shortened)"),
    ("h2", "Controls follow the read-only switch"),
    ("p", "Every widget that can act registers itself with its Scope. When the switch or an exclusive group changes, "
          "the Gateway notifies the Scopes, which enable or disable their controls and update the tooltip with the "
          "reason. A disabled button is only a convenience: if one slipped through, the Gateway would still refuse."),
    ("code", "register_control", "widgets/base.py (shortened)"),
    ("h2", "Threads"),
    ("table", ["Thread", "Created by", "Does"], [
        ["Window thread (Qt)", "`QApplication`", "All widgets; never waits for Tango"],
        ["Poller loop", "`Poller.__init__`", "Every 1 s (the shortest period): decides which devices to read (vacuum gauges and pumps only every 10 s, 3 s in the main / prep chambers), releases idle connections"],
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
    ("fig", "memory.png", 0.95, "Figure 11 - A page reads its devices only while it is shown (a window: while it is open); its Tango connections are released a minute after."),
    ("p", "The program reads a value only while a page shows it. With the overview shown, the program reads the "
          "states of the sector valves of the beamline map; showing the vacuum page adds its pumps and gauges; showing "
          "another page pauses them (the page keeps its widgets, `Scope.set_active`). The main panel status bar shows "
          "the live count: pages, values, devices, connections."),
    ("p", "Reading speeds (owner, 2026-12-14): the motors of Main Chamber Positions every `poll_fast_period_s` = 1 s; "
          "the other motors, valves and the rest every `poll_period_s` = 2 s; the "
          "vacuum gauges and pumps of the beamline every `poll_slow_period_s` = 10 s and those of the main and "
          "preparation chambers every `poll_chamber_period_s` = 3 s, since pressures change slowly. A slower device is "
          "read at once when its page is shown and after a command (`refresh_now`). The vacuum page reads about 19 values a "
          "second instead of 29: 30 of its 58 devices are valves and front-end devices, read as the motors. Main "
          "Chamber Positions reads about 47 a second instead of 27; only the page shown is read."),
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
          "front and exits (Trend windows excepted). The same pipe carries short messages: \"open:<panel>\" to the main "
          "panel, \"bind:\" / \"close:\" to the Data viewer, \"stop\" and \"goto:{moves}\" from the Data viewer to Data "
          "acquisition. Each message carries the virtual desktop of the asker (srv11 / srv12 have five; "
          "`runtime/desktop.py`, EWMH through libX11), and a window opened for it goes to that desktop."),
    ("code", "single_instance", "runtime/single_instance.py (shortened)"),

    # ------------------------------------------------------------------ 6
    ("h1", "Read-only mode and safety"),
    ("safe", "**Status:** on srv11 / srv12 the access switch decides (section 3): on WRITE (the default since 30 Nov "
             "2026) the program starts with control enabled, and every action is still confirmed and logged; on READ "
             "it is locked read only. Elsewhere (development, the Windows PC) `config/settings.json` keeps read-only "
             "on by default. This section describes how the switch is enforced."),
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
    ("p", "Outside the servers, acting needs `allow_unlock_in_ui: true` in the file, the operator unticking "
          "\u201cRead-only\u201d (a warning box asks to confirm, naming the REAL beamline), and then a confirmation for each "
          "action. On the servers `site/sitecustomize.py` sets these from the access switch when the program starts: "
          "WRITE gives `read_only: false` (the header's box is then *Staff mode*), READ locks it; `--read-only` on the "
          "command line always wins."),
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
        ["STOP of a group", "None, sent at once", "Ends a running one-key position or homing first"],
        ["One-key position", "Box lists every move (current -> target)", "Moves one axis at a time; a DISABLE axis is waited for, an OFF axis switched on; Carroussel also asks if the manual valve is open"],
        ["One-key homing (staff)", "Box lists every step", "Steps of the written procedure; a value read after a reference that differs from the text is a warning; a wrong SN velocity stops it"],
        ["Edit beside a one-key button (staff)", "Staff question, then a window of numbers", "Saves new values in `config/presets.json` / `config/homing.json`; nothing moves; the line is marked not verified"],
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
             "system side; this is a question for the SOLEIL IT department.**"),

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
    ("p", "Like the SOLEIL Java tools, the program uses the `TANGO_HOST` variable (on the servers set by the login "
          "profile, which `run.sh` reads as a login shell; on the Windows PC `tangodb:20001,tangodb:20002`, two "
          "redundant databases). A value in `settings.json` or `--tango-host` overrides it. Without any address the "
          "program says so in a message box instead of failing silently."),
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

    # ------------------------------------------------------------------ 10
    ("h1", "Data acquisition"),
    ("h2", "The program and its windows"),
    ("p", "Data acquisition (`ui/acquisition.py`, `AcquisitionWindow`) has its own Gateway, Poller and scan engine. "
          "On the servers it is opened **from the Beamtime Assistant** (in the Assistant's process, section 21); "
          "started alone (`run.sh control --module acquisition`) it serves the scan tests. Its launcher has one card "
          "per window: Analyser (GenAcqTE.vi), SPEM, Focus Scan, Map/Cut Scan, Photon Energy Scan, Scan sequence, "
          "Beamline Alignment, Data viewer, and in staff mode Motor scan, SigRay vs MCP and Beamline scan. Only one analyser "
          "measurement window is open at a time; while a scan runs, the other measurement cards are locked."),
    ("shot", "20_acquisition.png", 0.9, "Figure 12 - Data acquisition's launcher: the acquisition mode, the Setup line, the Data storage line (the data connection, set in the Beamtime Assistant), the cards and STOP SCAN."),
    ("table", ["Line of the launcher", "Meaning"], [
        ["Acquisition mode", "`tango` (GenAcqTE.vi is the Tango device `i12-m-cx1/ex/mbs`) or `direct` (its TCP server); `config/acquisition.json`"],
        ["Current optics", "Zone plate + OSA, Capillary or Macro mirror: the Beamtime Assistant's choice, one setting for every program; it sets the scan setup (Macro mirror: beam, no optic). The test setup without beam only from the start (--setup)"],
        ["Data storage", "The data connection: connected folder and file names, or NOT connected (the measurements are locked on the servers). *Show in the Beamtime Assistant*, or alone *Connect the data ...*"],
    ], [1.6, 5]),
    ("h2", "One generic scan"),
    ("p", "Every scan is the same generic scan (`acquisition/generic.py`, as the SOLEIL ScanServer): zero to two axes "
          "(any motor of `config/acquisition.json`, the deflector DeflX, the photon energy hv) times a sensor (the "
          "analyser, the MCP camera, Tango attributes), with an optional outer loop (sample positions, photon "
          "energies). Each window only fills a `Plan` (`acquisition/scans.py`): one loop and one set of checks for "
          "all scans. The points are made by this program (Map/Cut included, since 1 Dec 2026): COOX's ScanServer is "
          "only watched - while it runs a scan not started here, the measurement windows are locked."),
    ("table", ["Window", "Plan"], [
        ["SPEM", "Rough: S-T (slow) x S-Z (fast), the piezo first at 150 / 150 µm; fine: PI X x PI Y; analyser in fixed mode, total and cut per point"],
        ["Focus", "ZP S or CAP S (slow) x S-Z, PI X or PI Y (fast)"],
        ["Map/Cut", "Per sample position (row of a table; *Rough*: move S-N, S-Z, S-T too) and energy region: DeflX from = to (a cut) or a range (a map)"],
        ["Photon Energy", "hv steps, the analyser cut at each energy; optional polarisation steps. Open per focusing optic (as the axis hv of the Motor scan): capillary (working distance unchanged with hv, nothing moves) and macro mirror; the zone plate is refused *Waiting for calibration*. At each energy the exit slit aperture of the monochromator (`mono1/exitSlitAperture`) follows hv, linear between values measured at a few energies; while none is given, the aperture read before the scan is kept (`energy_dependent_scans` of `config/acquisition.json`)"],
        ["Scan sequence", "The scans above combined, run one after the other"],
        ["Motor scan (staff)", "Any one or two axes; on S-Rn / S-Rz the sample point is kept on the beam (QuickAlignment model)"],
        ["Beamline Alignment, SigRay vs MCP", "M1A against two photodiodes; a raster read on the MCP camera"],
        ["Beamline scan (staff)", "As COOX's ScanServer, for the checks of the beamline optics: one or two axes - any motor of `motors.axes`, the beamline optics included (M1, slits, monochromator motors and energy / exit slit, Wolter mirrors, pinhole, Cap Rx: axes marked `staff`, offered only in the staff scans), DeflX, hv; not the undulators, which follow hv - against any detectors read at every point: the analyser (its regions), the MCP of the CX0 camera, the photodiodes C05 / CX0, any Tango attribute (`generic.Plan.extras`). Each detector is a curve in the Data viewer (a 2D scan: the image of the one chosen, *Image of* under it) and a `data_NN` of the NeXus file named by its Tango attribute (ARPES viewer titles them Grating Rx, Diode CX0, MCP (CX0)...). At the end: back to the start, stay, or to the maximum. Moving the beamline optics is said in the start box and the log"],
    ], [1.6, 5]),
    ("h2", "Checks before a scan starts"),
    ("ul", [
        "**Limits** of every value moved to (`motors.axes.<axis>.limits`); a scan outside is refused before anything moves.",
        "**Anti-collision** (`acquisition/preflight.py`): every stage state of the scan (the ends of translations, "
        "every angle of a rotation) against the analyser cone and the bodies of the optic in use, with "
        "QuickAlignment's model (`stage_model/`, the newest calibration in `config/stage_alignment/`). The optic is "
        "the **global optic in use** (`config/current_optics.py`, set in the Beamtime Assistant): zone plate + OSA, "
        "capillary, or none (macro mirror).",
        "**Size** of 2D scans keeping cuts: refused above `max_2d_file_mb` with the advice to save fewer slices (*Slices saved in the file*: combined when saved, the analyser unchanged). Every analyser scan first sets the whole detector (`detector_home`).",
        "**VS.10 (CX0)** asked before an analyser or MCP scan (open / start anyway / cancel), not in the test setup.",
        "**The data connection** on the servers: no real scan without it (section 10.6).",
        "**One scan at a time** across srv11, srv12 and the Assistant (section 10.7).",
    ]),
    ("code", "current_optics", "config/current_optics.py and acquisition/preflight.py (shortened)"),
    ("h2", "Motors that are not ready"),
    ("p", "Before each move the engine reads the axis state (`acquisition/engine.py`). A PowerPMAC axis is "
          "**DISABLE** for a while after a move (its motor cools down) and refuses a position: the scan waits until "
          "it is STANDBY (at most `motors.disable_wait_s`). An axis that stayed disabled too long can switch itself "
          "**OFF** (white in ATK): the scan sends it its `On` command, as in its ATK panel, waits until it leaves OFF "
          "(`on_wait_s`), and goes on; if it stays OFF the scan stops with a message. Every step is in the scan log, "
          "the command in the action log. An axis already at its position is not written."),
    ("code", "engine_ready", "acquisition/engine.py (shortened)"),
    ("h2", "The NeXus file of a scan"),
    ("p", "Every real scan writes **one NeXus file** (`acquisition/nexus_file.py`) in the ANTARES (COOX) layout that "
          "ARPES viewer's reader opens (2D scans: `scan_data/data_12` [y][x][angle][energy] with the trajectory; 1D "
          "scans: `actuator_1_1`, `data_04..09`, `data_11`; photon energy: one entry per hv). The file is opened, one "
          "point appended and closed at every point, from a background writer thread (the scan never waits for the "
          "disk), so a scan stopped, failed or crashed keeps its points (attribute `state`). The detector axis along "
          "the slit is the angle, or the position on the sample in mm in the spatial lens mode L4MSpat5 (A1Soft's lens "
          "table `Position(mm)`, +-2.5 mm; A1Soft keeps DeflX at 0 there): each entry with a cut records the "
          "analyser's `XScaleName` (`ANTARES/MBSAcquisition_1/xscale_name`) and its label (`slit_axis`), which the "
          "Data viewer shows (`livedata.slit_axis_label`); a DeflX map in a spatial mode is warned before it starts. The file name is "
          "`<prefix>_<YYYY-MM-DD_HH-MM-SS>.nxs`, in the folder of the data connection. The SOLEIL data recorder "
          "(RecordingManager, TangoRecorder) is not used. What it records about the beamline is set in the card **Data "
          "format** (`acquisition/data_format.py`): attributes read once at the start of each step (every motor "
          "always, plus a list; default `nexus_file.snapshot`) and attributes read at every point (default none), "
          "written as `scan_data/data_NN` with one value per point (attributes `long_name` = the Tango attribute, "
          "`recorded`), as the SOLEIL ScanServer recorded its sensors; the first value also goes into the ANTARES "
          "group when the start list lacks it, so readers of one value (Experiment info, the experiment log) are "
          "unchanged. Attributes are added from the usual list or from *Browse...*, a tree domain / family / member "
          "of every device (Tango database live, else the Tango library of `data/tango_lib/`), whose attributes are "
          "read only when a device is opened; *COOX's list* adds the SOLEIL recording chain's own list "
          "(`data/coox_recording.json`: RecordingManager.1's device lists and the TangoRecorder's schemas, read on "
          "srv12; its frame context `mbsdata` becomes the at-every-point list). ARPES viewer (1.4.0, `loader/beamlines/antares.py`) reads them into "
          "`scan.per_point`: rows `PerPoint.*` and a *Per-point values* table (CSV) in Experiment info; the "
          "experiment log's T /K gives first..last."),
    ("h2", "Sudden failures during a scan"),
    ("p", "Checked on 2026-12-15 (stability check). **A device that stops answering for a while** (a timeout, the "
          "server unreachable, a busy device server, COOX reading at the same time): a motor state, a position write "
          "or the analyser state that fails with a connection error is tried again for `communication.grace_s` / "
          "`analyser.comm_grace_s` (30 s; `acquisition/comm.py`), and the scan log says CONTACT LOST and contact back; "
          "STOP SCAN works meanwhile. A motor reading UNKNOWN or INIT is not taken as the end of its move (scans, and "
          "the one-key positions and homing, where the next axis waits: `acquisition/motion.py`). A position "
          "write that timed out is written again only when the motor is not moving (a position is absolute). The "
          "analyser image at the end of an acquisition is read again. Lost for longer: the scan stops with a message, "
          "the analyser is stopped and the points measured are in the file. A move still running after "
          "`move_timeout_s`: the axis is stopped first. Before the first acquisition, an analyser program that does "
          "not run is said at once."),
    ("p", "**The data disk lost** (srv5 staging, or Ruche for com-antares): before each point the NeXus writer "
          "checks its folder with `os.stat` in a helper thread (`probe_timeout_s`, 10 s), so a hanging network disk "
          "never blocks the scan. A folder that does not answer, or a write that fails, continues the file in a "
          "**rescue file** on this computer (`<name>_rescue.nxs`, attributes `rescue_of`, `rescue_from_point`): the scan "
          "goes on and its log names both files. h5py lets the other threads run during a write but no other h5py "
          "call (measured): a disk that hangs inside a write therefore cannot be rescued in HDF5; after `stall_s` "
          "(60 s) the scan stops and the points still in memory are saved as `.npy` + `.jsonl` without h5py."),
    ("h2", "The data connection (Data storage)"),
    ("p", "`acquisition/ruche_link.py` keeps the data **only** in the project folder on Ruche. A proposal's folder "
          "is readable and writable by the proposal account only: at *Connect* the password goes once into the "
          "terminal of `su <proposal>` (never stored, never on a command line), which starts a small **helper** as "
          "the proposal account (the system Python, standard library only) talking to the program over two pipes. "
          "Every access to the project folder goes through it: make a folder, list, look for files, save (checksum "
          "checked before the file gets its name), fetch. The project com-antares needs no password: the same "
          "operations are done directly."),
    ("table", ["Step", "What happens"], [
        ["Connect", "Project (proposal number + password, or com-antares). Nothing of the project is read yet (fast); the folder window gets the first level of folders"],
        ["Folder of the new files", "Chosen or made inside the project (and the file prefix); changed any time without reconnecting (not during a scan). Then only that folder is listed"],
        ["A scan", "Proposal: the .nxs is written in the private staging folder of the srv5 spool (`<project>/.antares/writing/`) and moved to Ruche by the helper after the scan; com-antares: written straight into the Ruche folder"],
        ["File list", "`.antares/file_list.json` on the spool: the files of the chosen folder; refreshed after each scan, at each folder change, and on request"],
        ["ARPES viewer", "Asks through `.antares/requests/`: a fresh list of a folder (Quick add) or a file to fetch into `.antares/viewer_cache/` (a proposal; com-antares files are opened where they are)"],
        ["Sample configurations", "`find_files(('.json',))`: the .json of the whole project, only those files looked at (the Beamtime Assistant's Samples & devices)"],
        ["Disconnect / close", "The helper stops; the fetched copies of the proposal are deleted. After a crash, they are deleted when the next connection is another project (only if their program ran on this server and is gone); never anything of com-antares"],
    ], [1.6, 5]),
    ("code", "ruche_link", "acquisition/ruche_link.py (shortened)"),
    ("p", "The state of the connection is in `~/.antares_ruche_link.json` (0600), which the ARPES viewers read. The "
          "card *Data connection (Ruche)* (`ui/acquisition.py`, `DataConnectionCard`) shows a status light: an error, "
          "the ScanServer or another program scanning, the work now (writing, moving to Ruche, fetching, listing), "
          "files waiting on srv5, connected and idle. The **last project** (project, folder of the new files, "
          "prefix) is kept in `~/.antares_last_project.json` (0600) until the person's *Disconnect*: at the next "
          "start the card connects again by itself to com-antares, or shows a proposal with its password field ready "
          "(`RucheLink.resume`: the password is never stored and the helper ends with its program), straight into "
          "the same folder."),
    ("h2", "One scan at a time"),
    ("p", "`acquisition/scan_lock.py` keeps a lock file in the shared home: srv11, srv12 and the Beamtime Assistant may "
          "all have Data acquisition open, but only one scans; the others show who scans, lock their measurement "
          "windows, and their STOP SCAN stops it. A lock left by a crashed program (old heartbeat, or its process "
          "gone) is taken over."),
    ("h2", "Data viewer"),
    ("p", "Scan windows hold no data. The Data viewer (`Data_Viewer.pyw`, `ui/viewer.py`) is a program of its own "
          "that only reads files: the engine writes the live records (`scan_results/_live/`, binned cuts, atomic "
          "writes) and the viewer follows them. It opens when a scan has its first data. Its pictures are drawn as ARPES "
          "viewer draws the same scans: the constant-energy map with the scanned value across and the angle up, a SPEM "
          "with ST / PIX across and SZ / PIY up, ST, SZ and PIX reversed (`spatial_orientation`), and the same colour "
          "maps. Its STOP SCAN and \"Go to ...\" (the motors of the chosen point: a Focus scan the optic, a SPEM both "
          "stages) are messages to Data acquisition, which asks and runs the step \"Go to position\" with the checks "
          "of every scan (limits, anti-collision, read-only switch, scan lock); the viewer itself never moves "
          "anything. While a scan runs every input of the Data acquisition windows is greyed out "
          "(`ui/scan_input_lock.py`); only STOP, Pause / Resume and the emergency buttons stay. With the check box "
          "\"Restart the scan after a beam loss\" ticked (off at every start), `acquisition/beam_watch.py` reads the "
          "front end during a scan measuring the beam: DISABLE (closed by the machine) or a ring current below 200 mA "
          "closes VS.10 and pauses; when both are back the front end (if closed) and VS.10 are opened and the scan goes back two points (`ScanRewind` in the "
          "loops of `generic._Runner`; `ScanContext.forget` takes the points out of the local data, the NeXus file "
          "(`NexusFile.drop`), the result and the Data viewer) and goes on. At the end of a Focus scan the viewer "
          "recommends the focus (`acquisition/focus_finder.py`): each optic step's profile across the beam is fitted "
          "(an edge: error function; a feature: Gaussian) for the spot width, the beam's width^2 against the optic "
          "position is fitted by a parabola, and the cursor goes to its minimum; \"Go to\" moves the optic there. "
          "A box or a straight line drawn with the viewer's own buttons (\"Next region (box)\", \"Focus line\"; "
          "without them a click is only the cursor) fills the SPEM or Focus window of Data acquisition (a \"range:\" "
          "message). The Photon Energy scan moves its energy window with hv (`Plan.region_at`): by hv - hv initial, "
          "or by the gold Fermi-edge calibration; its frames record `Energy_shift_eV` and `Fermi_level_KE`, which "
          "ARPES viewer takes as each frame's Fermi level (older files: an assumed work function, as before). "
          "Map/Cut and the PI SPEM have a time budget (`acquisition/time_budget.py`): the time asked sets the number "
          "of frames (never the step time) or the SPEM's points; every real scan step records its timing "
          "(`acquisition/scan_timing.py`: start in the file name, end at the file's close, measuring time, rough "
          "moves, DISABLE waits) so that a conversion for the scans moving the rough motors can be fitted before "
          "their budget is opened."),
    ("p", "One more check box under it (off at every start; the Start of a scan measuring longer than 4 h asks about "
          "it) gives automatic corrections during long scans, `acquisition/position_lock.py`. `generic._Runner` calls "
          "`ScanContext.between_points` before every point (between lines when the ScanServer makes them), after the "
          "NeXus writer has written the point before. M1A: the photodiode upstream of the main chamber, divided by the "
          "ring current, is kept at its value of the first point: a change of more than 5 % (read every 5 min) is "
          "corrected by a short M1A scan and M1A set where the diode gives the reference again. Drift (hidden since "
          "2026-12-17, `position_lock.drift.offered` false: beam damage may change the SPEM itself): a reference "
          "fine SPEM chosen by the user (`ui/position_lock_dialog.py`) and the point marked on it; `plan_region` tests "
          "on that image the smallest check area that still finds a 10 um drift; small SPEMs of that area, compared to "
          "the first one by normalised cross-correlation (`register`), move PI X / PI Y when the shift is reliable. "
          "Afterwards the loop sets the scan's own analyser region and DeflX again. Every correction is noted with the "
          "two points it falls between (log, the next point's record, NeXus attributes `corrections`, result). "
          "Before every check the front end is read there (ticked beam loss box or not): without beam nothing is "
          "checked or moved. The viewer also writes the point its cursor is on (`livedata.write_cursor`, "
          "`viewer_cursor.json`), from which Map/Cut adds a sample position (a SPEM's PI X / PI Y or S-T / S-Z)."),
    ("shot", "24_acquisition_map_cut.png", 0.95, "Figure 13 - Map/Cut scan window: run bar, the analyser now, the analyser settings of the scan, the sample positions (Rough switch per row) and the energy regions."),
    ("shot", "30_viewer_map.png", 0.95, "Figure 14 - Data viewer: the 2D cut of one point on the right, the constant-energy map on the left, progress and log below."),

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
        "The MCP server (`python -m mcp_server`) is a separate process over stdio with 55 tools; the 18 that act are "
        "marked `readOnlyHint: false`. The tools of Data acquisition (scans, scan lists, setup, restart after a beam "
        "loss, data connection, data format) are sent to the running Data acquisition program (`POST "
        "/api/tools/<tool>` of its API), so that they act on that program and show in its window.",
        "Acting needs `read_only: false` **and** `agent_control_enabled: true`, then still passes the Gateway. A value "
        "written to a set-point is checked as in the windows: the staff's motor limits, the axis limits and, for the "
        "axes of the stage model, the anti-collision check on the positions read now (a rotation on the way). The "
        "password of a proposal is never sent through an agent.",
        "Small local models: `interpret_request` (`mcp_server/intent.py`) turns the person's words into the call, or "
        "into numbered options when it is not sure, which the model shows to the person; "
        "`python -m mcp_server.local_chat` runs a model of a local OpenAI-compatible server (llama.cpp) with two "
        "tools, and the program asks the person before every call that acts.",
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
    ("h2", "Print / PDF"),
    ("p", "As COOX printed its screens, every page has Print / PDF... (`widgets/printing.py`): the picture of the page "
          "and what it shows, read from its widgets (values, states, valves, tables, logs), laid out on A4 pages with a "
          "header line (date, server, user, Tango, access) and sent to a printer (CUPS on the servers: one queue, the "
          "beamline's colour laser printer) or written as PDF. The Beamtime Assistant uses the same module; the API "
          "writes a panel's readings as PDF without a window."),
    ("h2", "Alarm emails (PANIC) and the ANTARES alarm notifier"),
    ("p", "The beamline's alarm emails come from the Tango PANIC system: PyAlarm devices on srv10 (`I12-M/CA/ALARM.*`) "
          "evaluate formulas and email the receivers of the PANIC PhoneBook. The mail server accepts mail only from srv10 "
          "(srv12 is refused: relay denied), so every email of ANTARES-srv goes through PyAlarm's `SendMail` command "
          "(plain text). `runtime/alarms.py` writes the alarms readably, in English and French (names in "
          "`config/alarm_names.json`, units from Tango). `runtime/alarm_notifier.py` (NOT started: "
          "`config/alarm_rules.json` is disabled and its rules are proposals) watches rules with a normal value, a "
          "warning and an alarm limit and sends one email per category and episode in a fixed format: chamber, device, "
          "the reading in red or yellow with its distance from normal, the normal value in green (HTML once IT allows "
          "srv11 / srv12 to send; plain text with markers through PyAlarm until then)."),
    ("h2", "Double-click launchers"),
    ("code", "pyw", "ANTARES.pyw and runtime/launcher.py (shortened)"),
    ("h2", "Installation on the Windows PC of the analyser"),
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
        ["(servers) `error_logs/`, `operation_logs/`, `logs/launcher_errors.log`, `reports/`", "Failed or refused writes with their traceback; every action; the launcher's messages; the reports of the server tests (top of ANTARES-srv)"],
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
    ("fig", "extraction.png", 0.95, "Figure 15 - The one-time extraction: the chain instance -> visual -> bean gives every COOX widget its Tango device."),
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
        ["Scans", "Passerelle sequences + ScanServer", "One generic Python scan for every window, dry run, checks before the start (limits, anti-collision, size); the ScanServer only watched (section 10)"],
        ["Data", "RecordingManager / TangoRecorder", "One NeXus file per scan written by the program, point by point, straight to the proposal's folder on Ruche (section 10)"],
        ["Data display", "Scan viewers inside the screens", "Separate Data viewer program, files only, binned 2D cuts"],
        ["Isolation", "One application", "Main panel, Data acquisition and Data viewer are separate processes"],
        ["Errors", "-", "Crash guard, error causes with hints, read-error log"],
        ["Testing", "On the beamline", "Simulation backend; several hundred automatic checks off-screen; read-only and scan tests for the real system"],
        ["Automation", "-", "Local HTTP API with token, MCP server for agents, generated reference"],
        ["Deployment", "COOX runtime on the beamline PC", "Conda environment on srv11 / srv12 (`install.sh`), two desktop icons; `.pyw` on the Windows PC"],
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
        ["Prep chamber sample stage", "`ui/pages.py`, `config/presets.json`, `acquisition/presets.py`", "`DevicesManipulatorPREVAC.view`, PREVAC drawings; predefined-position sequences (GoTo...)"],
        ["Undulator, beamline energy", "`config/layout.json` (`source`)", "Source / undulator screens (HU60, HU256), energy bar Beamline / Mono"],
        ["Beamline optics", "`config/layout.json` (`optics`)", "M1, slits, Wolter and monochromator screens (`MonoFunctions.view`...)"],
        ["Main Chamber Positions", "`config/layout.json` (`chamber`)", "Sample, ZP / OSA, capillary and pinhole screens"],
        ["Trend", "`ui/trend.py`", "\u201cATK Trend\u201d buttons and attribute charts"],
        ["Homing (staff only)", "`config/homing.json`, `acquisition/homing.py`, `ui/pages.py`, `ui/panels.py`", "Homing screens (`HomingPrevacManipulator.view`, `Manual_Homing_*`...), text copied word for word and made one-key (the sequences Homing*.moml of Test-data only compared); \u201cList of devices to init\u201d"],
        ["Map/Cut, Photon Energy, SPEM, Focus, Beamline Alignment", "`acquisition/scans.py`, `ui/scan_page.py`", "Multi ARPES DeflX, PhD, Image Acquisition, ZP OSA Alignment, M1A scan (Passerelle screens)"],
        ["Test run", "`ui/scan_page.py`", "`View_MBS` Start / Stop"],
        ["Data storage (the data connection)", "`acquisition/ruche_link.py`, `ui/acquisition.py` (`DataConnectionCard`), shown in the Beamtime Assistant", "Data Storage window (`storage/management/recordingmanager.1`); the recorder itself is not used"],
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
        ["Scans driven by the ScanServer", "-", "Not needed: the program writes its own NeXus files (decided 1 Dec 2026)"],
        ["Live camera images", "20 widgets", "Camera screens show values only"],
        ["User access levels, script-driven interlocks", "-", "Replaced by read-only mode; to be decided"],
        ["Help screens without devices", "27 screens", "Contain useful operating values"],
        ["Widgets whose device is set at run time", "161", "Case by case"],
    ], [2.6, 1.4, 2.8]),

    # ------------------------------------------------------------------ 15
    ("h1", "The Beamtime Assistant: architecture"),
    ("h2", "What it is for"),
    ("p", "A beamtime at ANTARES follows the same path every time: connect the proposal's data folder, say which "
          "focusing optic is in use, load the plate prepared in QuickAlignment, bring each target onto the beam, "
          "look at the SPEM images and maps in ARPES viewer, and measure. The Beamtime Assistant (package "
          "`beamtime_assistant`, `programs/beamtime_assistant/src`) puts these steps in one main panel, uses the "
          "programs the beamline already has for each of them - QuickAlignment's windows, ARPES viewer, Python "
          "Control's Data acquisition and panels - and adds what joins them: the next positions computed from what "
          "is seen, a safe way to go there, and optionally an AI agent that runs the routine loop."),
    ("fig", "assistant_modules.png", 1.0, "Figure 16 - The modules of the Beamtime Assistant. Everything that moves goes through the safety plan and the approval queue."),
    ("h2", "Modules"),
    ("table", ["Folder / file", "Responsibility"], [
        ["`app.py`, `__main__.py`", "Start-up: settings, the Assistant, the main panel (`python -m beamtime_assistant`, `run.sh assistant --tango --motors tango`)"],
        ["`assistant.py`", "`Assistant`: one object per session - settings, data folder, journal, stage service, beamline, proposals, experiment loop, questions to the person"],
        ["`settings.py`, `configs/assistant.json`", "Settings with defaults (backend twin / tango / manual, autonomy L0-L2, envelope, Tango read-only, the ARPES viewer tools ...)"],
        ["`ui/main_panel.py`", "The main panel: Data storage, Current optics, the cards, the gates (section 16)"],
        ["`ui/acquisition_host.py`", "Python Control's Data acquisition and its data connection in this process (section 21)"],
        ["`ui/workbench.py`", "Samples & devices: sample configurations, QuickAlignment's Samples tab as a display (section 17)"],
        ["`ui/targets.py`, `ui/move_measure.py`", "Targets & positions: QuickAlignment's Stage & Optics and Rotate sample; the Go to panel (section 18)"],
        ["`ui/chamber.py`", "Motor positions (Python Control's Main Chamber Positions, read only, or its own program on the servers); `PositionsWindow`: the answers to ARPES viewer's buttons"],
        ["`ui/workbench_link.py`, `viewer_app.py`, `viewer_side.py`, `ui/viewer_link.py`", "ARPES viewer: its start, its adaptation, the link with its windows (section 20)"],
        ["`ui/monitor.py`, `ui/assistant_window.py`", "The agent window (approvals, questions) and the AI assistant window"],
        ["`ui/look.py`", "Python Control's look for the Assistant's own windows (AI assistant, agent, twin): its style sheet, page title, cards, buttons"],
        ["`stage/service.py`, `stage/navigate.py`", "The stage model (QuickAlignment), targets, the next positions from a SPEM cursor, a line on a map, a map point"],
        ["`control/beamline.py`, `control/safety.py`, `control/manual.py`, `control/panels.py`", "Python Control's gateway and scan engine for the Assistant; the safety plan; manual mode; Undulator / optics panels"],
        ["`loop/experiment.py`, `loop/proposals.py`, `loop/journal.py`", "The routine loop (GOTO, LOCATE, FOCUS, ORIENT, MEASURE), the approval queue, the journal"],
        ["`data/`, `analysis/`", "Reading the data files (ANTARES NeXus, ARPES viewer's native files); judgments on images"],
        ["`agent/`", "The MCP server and its tools, the workflow text for the model"],
        ["`python_control.py`", "Where Python Control is (`../python_control`), put on the Python path; the command of its own program"],
        ["`_vendor/`, `_apps/`", "Copies of QuickAlignment and ARPES viewer, never edited here (section 20)"],
        ["`twin/`", "The digital twin, frozen (section 21)"],
    ], [2.4, 4.4]),
    ("h2", "One process, many windows"),
    ("p", "The main panel is the only window the program opens by itself; every card opens a window that is its "
          "child, and closing the main panel closes them all (ARPES viewer's process and Data acquisition included) "
          "after a question, sending nothing to the beamline. There is one main panel per user and server: a second "
          "start brings the open one to the front (`ui/single_instance.py`). ARPES viewer is a process of its own; "
          "everything else - QuickAlignment's windows, Data acquisition, Motor positions - runs in the Assistant's "
          "process, which is what lets them share the plate, the stage model and the data connection."),
    ("h2", "Backends"),
    ("table", ["Backend", "Used for", "What can act"], [
        ["`tango`", "The beamline (`--tango`); Motor positions read the beamline with `--motors tango`", "Nothing unless the access switch is on WRITE (`tango.read_only` false, `agent_control_enabled` true); then each move through the safety plan and an approval"],
        ["`twin`", "Tests and development: a simulated beamline (`twin/world.py`)", "The twin only"],
        ["`manual`", "A PC without Tango and without data acquisition: the person moves and measures on the beamline PC; the positions come from the files", "Nothing: every action is shown, to be done by hand"],
    ], [1.0, 3.2, 2.6]),

    # ------------------------------------------------------------------ 16
    ("h1", "Main panel, Data storage and Current optics"),
    ("fig", "bta_main_panel_config.png", 0.95, "Figure 17 - The main panel: Data storage at the top (here with the twin: no connection needed, a local data folder), the line of the new files with Change folder / prefix..., and the cards. The Targets & positions card names the sample configuration in blue."),
    ("h2", "The cards"),
    ("table", ["Card", "Opens", "Greyed until"], [
        ["Current optics", "no window: a choice (Zone plate + OSA, Capillary, Macro mirror)", "-"],
        ["Samples & devices", "a sample configuration of the project, shown (section 17)", "the project is connected"],
        ["Targets & positions", "QuickAlignment's Stage & Optics and Rotate sample (section 18); without a sample configuration its Quick sample rotation (without pre-setup) only", "always"],
        ["ARPES viewer", "the experimental version, its own process (section 20)", "the project is connected"],
        ["Data acquisition", "Python Control's Data acquisition, in this process (section 21)", "the project is connected (never in manual mode)"],
        ["Motor positions", "Python Control's Main Chamber Positions (on the servers its own program)", "-"],
        ["AI assistant", "the prompt for an AI app, the agent's steps, the journal (hidden on the servers)", "-"],
    ], [1.5, 3.6, 1.7]),
    ("p", "The gates are checked every second (`MainPanel.refresh`): the connection is required only where Ruche "
          "is mounted and the backend is not simulated (`ruche_link.required`); elsewhere a local data folder is "
          "used and the cards are open."),
    ("h2", "Data storage"),
    ("p", "The top of the main panel is Python Control's `DataConnectionCard`, made on the Assistant's own Data "
          "acquisition context (`AcquisitionHost.connection_card`), so the connection made there is the one "
          "Data acquisition's scans write to (`ruche_link.current()` is one per process). Its own *Choose the folder* "
          "and *Refresh* buttons are hidden here: *Change folder / prefix...* below it opens the same folder window "
          "without reconnecting (not while a scan runs), and the file lists are read when needed (Quick add, "
          "Samples & devices). When the project is connected the journal says so; com-antares' folder also becomes "
          "the Assistant's data folder. Closing the main panel with a project connected always asks (`ask_close`): "
          "*Close, keep the project* (the last project is resumed at the next start) or *Close and disconnect* "
          "(forgotten)."),
    ("code", "acq_host", "ui/acquisition_host.py (shortened)"),
    ("h2", "Current optics: one global setting"),
    ("p", "The optic in use is written to `~/.antares_current_optics.json` by `config/current_optics.py` of "
          "Python Control, which every program reads when it needs the optic. Changing it is refused while a scan "
          "runs."),
    ("table", ["Choice", "QuickAlignment model (Assistant)", "Anti-collision (both programs)", "Other"], [
        ["Zone plate + OSA", "zone plate + OSA", "ZP and OSA bodies", "Motor positions shows ZP S; Data acquisition setup Normal"],
        ["Capillary", "capillary", "capillary body", "Motor positions shows CAP S; setup Normal"],
        ["Macro mirror", "no model without optic: the zone plate's stage constants", "no optic body (ZP, OSA and capillary parked)", "Go to position moves no optic axis; setup Beam, no optic"],
    ], [1.3, 2.0, 1.8, 2.0]),

    # ------------------------------------------------------------------ 17
    ("h1", "Samples & devices"),
    ("p", "The samples and devices are prepared beforehand in QuickAlignment (plate photo, samples, devices, "
          "heights) and saved as a sample configuration in the project folder. Samples & devices (`ui/workbench.py`) "
          "does not edit them; it chooses one and shows it."),
    ("ul", [
        "**Choosing** (`choose_sample_config`): for a proposal, every `.json` of the whole project, with the sub "
        "folder it is in (`ruche_link.find_files`, through the helper); for com-antares, those of the folder of the "
        "new files; not connected, those of the local data folder. The chosen file is fetched when it is on Ruche "
        "and read as a QuickAlignment session; the main panel remembers `<sub folder>/<file>` for the Targets & "
        "positions card.",
        "**Showing** (`display_only`): QuickAlignment's own window with its Samples tab only; its buttons that add, "
        "delete, move or resize samples and devices, Default H, the toolbar (New, Open, Save, Change plate) and the "
        "editing of the tables are hidden or blocked; left clicks on the plate and the Delete key are swallowed by "
        "an event filter. **Set SN by eye** stays: the height correction.",
        "**Done** (*Samples and devices done*, in the Set SN by eye box): asks whether the heights H are accurate "
        "(else SN comes from the SN set by eye), saves the plate (`plate_session.json` in the work folder), gives "
        "the plate to the stage service (`StageService.adopt`), closes the window and opens Targets & positions.",
    ]),
    ("fig", "bta_samples.png", 1.0, "Figure 18 - Samples & devices: QuickAlignment's Samples tab as a display of the sample configuration; only Set SN by eye and Done."),

    # ------------------------------------------------------------------ 18
    ("h1", "Targets & positions"),
    ("p", "Targets & positions (`ui/targets.py`) is QuickAlignment's own window on the plate of Samples & devices (the "
          "same layout object as the stage service), with its **Stage & Optics** and **Rotate sample** tabs; its "
          "Samples tab and quick rotation are removed, its toolbar keeps *Configuration...* only, and its optic choice "
          "is locked to Current optics. It is made when a sample configuration is chosen (again after Done) and is "
          "hidden, not destroyed, when closed. Without a sample configuration (`quick_rotation_window`) it has only "
          "QuickAlignment's **Quick sample rotation (without pre-setup)** tab, with Read the motors now / From a "
          "previous scan... in its step 1 and the same Go to panel (`move_measure.quick_positions`: step 4, else step "
          "3); it is made again with the two tabs once a sample configuration is chosen. Its Read the motors now asks "
          "whether to save the sample found there (`MainPanel.save_found_sample`): a sample configuration of one "
          "sample at the point the optic focus gives, in `<work folder>/sample_configs` (and the folder of the new "
          "files when connected), then used as the configuration chosen (`use_configuration`)."),
    ("fig", "bta_targets.png", 1.0, "Figure 19 - Targets & positions: QuickAlignment's Stage & Optics; at the bottom the answers of ARPES viewer and the Go to panel (now / go to / change) with Go to position..."),
    ("h2", "Where the positions come from"),
    ("table", ["Source", "Goes to"], [
        ["QuickAlignment's own buttons (Bring target onto the beam, Centre the piezo, Correct SN, Fine tunings, typed values)", "the motor fields of Stage & Optics"],
        ["Rotate sample (Compute new position, steps 4 and 5)", "its new position"],
        ["ARPES viewer, SPEM window: Cursor -> Targets & positions", "the motor and optic fields of Stage & Optics"],
        ["ARPES viewer, map window: Line -> SRn, Cursor -> lens axis", "Rotate sample: current position = the positions of the file, wanted SRn / SRz = the answer (lens axis: SRn kept, SRz only), then Compute new position"],
        ["Read the motors now (in each tab)", "that tab's current position, read from the motors"],
    ], [3.6, 3.2]),
    ("p", "The answers of ARPES viewer arrive in `PositionsWindow.handle` (`ui/chamber.py`, a request over the "
          "workbench link, section 20), which computes them with `stage/navigate.py` and calls the main panel "
          "(`show_answer`) to put them in the tabs; nothing else (since 2026-12-03 not into the set-point fields of Motor "
          "positions, from where a Set moved a motor without the safety checks)."),
    ("h2", "Go to position"),
    ("p", "The Go to panel (`ui/move_measure.py`, `GotoPanel`) shows **where** the motors would go: the positions of "
          "the last operation of the tabs above (the motor fields of Stage & Optics as last changed, or the new "
          "position Rotate sample computed last), in three rows: *now* (green, the motors read every second in a "
          "thread), *go to* (white), *change* (no frame), with the source named above them. *Go to position...* "
          "plans the move with `control/safety.py` and shows it in a confirmation box (steps in order, now -> go "
          "to); it runs only on *Move* there, with *Stop* beside the button while it moves. It does not use the "
          "approval queue or the agent window (the AI assistant is hidden; owner, 2026-12-03). "
          "With the macro mirror no optic axis is moved; in manual mode the positions are only shown; while read "
          "only, nothing is proposed."),
    ("code", "goto", "ui/move_measure.py - MoveMeasure.move (shortened)"),

    # ------------------------------------------------------------------ 19
    ("h1", "Safety of the Assistant and the AI agent"),
    ("safe", "**Rule.** Every move and scan of the Beamtime Assistant - from a person in Targets & positions, from the "
             "routine loop or from an AI agent - goes through `control/safety.py` and the approval queue "
             "(`loop/proposals.py`). Only the window approves; no tool of an agent can. A plan with a problem is "
             "refused before anything is sent, and no approval can override it."),
    ("h2", "The safety plan"),
    ("p", "`plan_move(current, target, stage, beamline, settings)` orders the axes - away from the analyser and the "
          "optic first (SN up, the optic upstream), then the rotations, then the translations and the piezo, towards "
          "them last - checks every value against Python Control's limits and QuickAlignment's ranges, and checks the "
          "plate against the analyser and the optic with QuickAlignment's anti-collision model after **every** step "
          "(without optic bodies for the macro mirror). It also says which steps are outside the envelope "
          "(`envelope.max_step` per axis)."),
    ("code", "plan_move", "control/safety.py (shortened)"),
    ("h2", "Approvals and autonomy"),
    ("table", ["Autonomy", "Moves and scans of the loop / agent"], [
        ["L0", "Advice only: shown, never run"],
        ["L1 (default)", "Every one waits for the person's approval in the agent window"],
        ["L2", "Inside the envelope they run without approval; the others wait"],
    ], [1.3, 5.5]),
    ("p", "A move asked by a person from Targets & positions always waits for approval, whatever the autonomy. On the "
          "beamline (`tango`) nothing can act unless the access switch is on WRITE; the Assistant's gateway is Python "
          "Control's, so the read-only lock and the action log of section 8 apply too. STOP (agent window, MCP tool) "
          "stops the scan and sends Stop to every stage and optic axis."),
    ("h2", "The AI agent (optional)"),
    ("p", "An AI app (Claude, or a local model) can run the routine loop through the Assistant's MCP server "
          "(`python -m beamtime_assistant.agent`, protocol copied from ARPES viewer): `status`, `next_actions`, "
          "`run_step`, `wait_approval`, `ask_user`, `judgment`, `journal`, `stop`. The tools that act are listed in "
          "`agent/tools.py` `ACTING` (`readOnlyHint: false`); the reference `agent/API.md` is generated and checked "
          "by the tests. The server works on the Assistant open on screen through the link file; moves and "
          "questions wait for the person in its agent window. The AI assistant card is hidden on the servers until "
          "it is opened to the users. The agent has no path to Data acquisition's windows: scans there are started "
          "by the person, and while one runs, or Go to position moves, the agent's moves and scans are refused "
          "(`Assistant.busy_elsewhere`, set by the main panel; checked when proposed and again when sent). With "
          "the macro mirror (Current optics) the loop leaves out the focus steps and moves no optic axis."),

    # ------------------------------------------------------------------ 20
    ("h1", "ARPES viewer and the copied programs"),
    ("h2", "ARPES viewer, simplified for the beamtime"),
    ("p", "`viewer_app.py` starts the copy of ARPES viewer in `_apps/arpes_viewer` (unchanged) as a process of its "
          "own; `viewer_side.py` adapts it **in memory before its window is built**, never by editing the copy:"),
    ("ul", [
        "one *Tools* column with the tools used while measuring (`configs/assistant.json` `arpes_viewer.tools`);",
        "the Beamtime Assistant's buttons on the SPEM and map windows: *Cursor -> Targets & positions*, *Line -> SRn*, *Cursor -> lens axis*;",
        "**Quick add** follows the data connection: com-antares (or not connected): ARPES viewer's own file window, "
        "starting in the connected folder; a proposal: `ProjectFiles` - the list of the connected folder read again "
        "on Ruche (a `refresh` request with the folder), shown as a file window (folders, Up, Refresh, filter), the "
        "chosen files fetched and listed;",
        "no auto-saved copies; closing asks first and tells the main panel; one ARPES viewer per user and server;",
        "the fetched copies are deleted when it closes (and by the data connection, section 10.6).",
    ]),
    ("code", "quick_add", "viewer_side.py (shortened)"),
    ("h2", "The workbench link"),
    ("p", "A button of ARPES viewer sends one request to the Assistant (`ui/workbench_link.py`): one local TCP "
          "connection per request (127.0.0.1, a random port, a random token), one JSON line each way. The port and "
          "token reach ARPES viewer through `BTA_WORKBENCH`, and the MCP server through the link file. The Assistant "
          "drives ARPES viewer through ARPES viewer's own agent bridge (`ui/viewer_link.py`)."),
    ("h2", "Copied code"),
    ("table", ["Copy", "From", "Refreshed by"], [
        ["`_vendor/quickalignment/` (model, alignment, agent helpers, windows) and `configs/stage_alignment/`", "ANTARES-stage-alignment", "`python devtools/sync_upstream.py --only stage --stage <folder>`"],
        ["`_apps/arpes_viewer/` (the package, less the tools the experimental version leaves out), `_vendor/arpes_viewer/` (reader, bridge), `agent/protocol.py`", "ARPES-viewer", "`python devtools/sync_upstream.py --only viewer --viewer <folder>`"],
        ["Python Control", "- (used where it is, `programs/python_control`)", "nothing to do"],
    ], [3.0, 1.6, 2.2]),
    ("p", "`UPSTREAM.md` records the upstream commits; `tests/test_vendor.py` checks the copies. A copied file is "
          "never edited here: a change goes upstream, then the copy is refreshed. The Assistant adapts the copies "
          "from its own modules (e.g. `ui/targets.py` hides QuickAlignment's tabs and toolbar buttons; "
          "`viewer_side.py` replaces ARPES viewer's Quick add)."),

    # ------------------------------------------------------------------ 21
    ("h1", "Data acquisition inside the Assistant; the digital twin"),
    ("h2", "Data acquisition in the Assistant's process"),
    ("p", "The Data acquisition card opens Python Control's `AcquisitionWindow` in the Assistant's process "
          "(`ui/acquisition_host.py`), on a context of its own: its gateway is made as Python Control's program "
          "makes it (`config.settings.load` with `--tango`, read only unless the access switch says WRITE; "
          "`--simulate` with the twin), with its Poller and `ScanManager`. The single-instance key `acquisition` is "
          "claimed while its window is open (a Data acquisition started alone elsewhere is brought to the front "
          "instead); `ctx.data_storage_host` sends its data line back to the main panel; closing it stops its scan "
          "loop; closing the main panel closes it and the data connection. Python Control's main panel has no Data "
          "acquisition card any more: this is the only place it is opened from for a beamtime."),
    ("fig", "bta_data_acquisition.png", 0.8, "Figure 20 - Data acquisition opened from the Beamtime Assistant: its data line points back to the main panel's Data storage."),
    ("h2", "The digital twin"),
    ("p", "`twin/` holds the simulated beamline (`world.py`: plate, samples, stage, beam, a Python Control backend "
          "and analyser), its own program (`app.py`, `BeamtimeTwin.pyw`) and the script that makes the user guide's "
          "screenshots (`screenshots.py`). It is the backend of the Assistant's tests. Frozen from 2 to 7 Dec 2026, "
          "then brought up to the Assistant of that day as a whole (owner): Data acquisition opened from its main "
          "panel measures the twin's world (the gateway's backend is the twin's, every scan stepped by the engine); "
          "its window moves to the *go to* row of Targets & positions; it follows Current optics (the macro mirror: "
          "a large spot, no focus). It stays hidden: no icon on the servers. Brought up again on 15 Dec 2026 (owner): "
          "its window, the AI assistant's and the agent's have Python Control's look (`ui/look.py`); it moves to the "
          "*go to* row of the quick sample rotation too; a scan of another Data acquisition program (the scan lock "
          "of srv11 / srv12) holds the agent like a scan of this program (`MainPanel.other_scan`)."),

    # ------------------------------------------------------------------ 22
    ("h1", "Verification, tests and maintenance"),
    ("h2", "Tests"),
    ("table", ["Where", "Command", "Checks"], [
        ["Python Control", "`QT_QPA_PLATFORM=offscreen python tests/test_ui_panels.py`", "113: every window, release of readings, parent / child, memory, layout rules, launcher, data line"],
        ["", "`tests/test_acquisition_modes.py`", "109: modes tango / direct, plans, checks, recording order"],
        ["", "`tests/test_scan_window_fixes.py`", "36: DISABLE / OFF motors, positions read back, time left, Map/Cut, forms"],
        ["", "`tests/test_ruche_link.py`", "54: connect, password, folders, save with checksum, fetch, find, copies deleted, never com-antares"],
        ["", "`test_presets_interlock`, `test_scan_lock`, `test_viewer`, `test_catalog`, `test_current_optics`", "65, 13, 29, 10, 6"],
        ["", "`tests/test_tango_backend.py`", "49: real PyTango with local devices (needs PyTango)"],
        ["Beamtime Assistant", "`python -m pytest` (in `programs/beamtime_assistant`)", "84 tests: the loop on the twin, safety, windows, Quick add, copies, agent reference"],
        ["Repository", "`python -m pytest tests`", "68: run.sh, launchers, install.sh (two icons), access switch, the server tools"],
        ["Servers", "`launchers/Server_test.sh`, `tests/scan_tests/Test_*.sh`, `check.sh`", "one double-click each; reports in `reports/`"],
    ], [1.3, 3.0, 2.6]),
    ("h2", "After a change: the checklist"),
    ("table", ["Change", "Also do"], [
        ["A panel, group or device of Python Control", "`config/layout.json`; `python tools/print_tree.py` (writes `docs/python_control/UI_TREE.md`)"],
        ["A tool of Python Control's API / MCP", "`api/service.py`, `mcp_server/server.py` (`ACTING` if it acts); `python -m mcp_server.catalog --write`"],
        ["A tool, step or workflow text of the Assistant's agent", "`agent/tools.py` (`ACTING` if it acts); `python -m beamtime_assistant.agent.catalog --write` (with `src/` on the path)"],
        ["A window of the Assistant", "the user guide `docs/beamtime_assistant/USER_GUIDE.md` and its screenshots (`QT_QPA_PLATFORM=offscreen python src/beamtime_assistant/twin/screenshots.py`)"],
        ["QuickAlignment or ARPES viewer upstream", "`devtools/sync_upstream.py --only stage|viewer`; never edit `_vendor/` or `_apps/`"],
        ["The architecture of either program", "this document: `docs/technical/tools/content_en.py`, then `python build_pdf.py en`"],
        ["A server specific", "`site/sitecustomize.py` (patches at start-up), `run.sh`, `install.sh`; `python -m pytest tests`"],
        ["Any change", "the tests above; merge into `main` and push; a short note in `HANDOFF.md`"],
    ], [2.4, 4.4]),
    ("h2", "Building this document"),
    ("code", "cd docs/technical/tools\n"
             "python diagrams.py en                                   # figures/en/*.png\n"
             "QT_QPA_PLATFORM=offscreen python assistant_shots.py     # figures/en/bta_*.png (the Assistant)\n"
             "(cd ../../../programs/python_control && QT_QPA_PLATFORM=offscreen python tests/test_ui_panels.py --shots)\n"
             "python build_pdf.py en                                  # ../ANTARES-srv_Technical_Document_EN.pdf\n"
             "python preview.py ../ANTARES-srv_Technical_Document_EN.pdf /tmp/preview   # contact sheets",
     "Commands (reportlab, matplotlib; Liberation or Arial fonts)"),

    # ------------------------------------------------------------------ A
    ("h1", "Appendix: configuration files and commands"),
    ("h2", "Python Control"),
    ("table", ["File", "Purpose"], [
        ["`config/settings.json`, `config/site.json`", "Backend, Tango host, read-only switch, unlock, agent control, API, poll period, timeouts; the place (analyser_pc / srv / development)"],
        ["`config/layout.json`", "Panels, groups, devices, STOP of each group, pop-ups, names, excluded devices"],
        ["`config/acquisition.json`", "Motors (limits, moving / DISABLE / OFF states, On command), analyser, scans, NeXus file, data connection, collision check, sizes"],
        ["`config/current_optics.py` (+ `~/.antares_current_optics.json`)", "The global optic in use"],
        ["`config/emergency.json`, `presets.json`, `vacuum.json`, `homing.json`, `tango_corrections.json`", "Emergency list, one-key positions, pressure limits, homing texts and one-key homing steps, corrections found on the real system"],
        ["`config/stage_alignment/`", "QuickAlignment calibrations used by the anti-collision check"],
        ["`data/interface.json`", "Generated from COOX: sections, equipment, devices, screens, pictures"],
    ], [2.6, 4.2]),
    ("h2", "Beamtime Assistant"),
    ("table", ["File", "Purpose"], [
        ["`configs/assistant.json`", "Backend, data folder, plate, optic default, autonomy, envelope, Tango settings, ARPES viewer tools, Python Control (path, launch, positions_from), the model of the AI assistant"],
        ["`configs/stage_alignment/`", "QuickAlignment calibrations (copied)"],
        ["`~/.antares_beamtime_assistant/`", "ARPES viewer's settings of this version"],
        ["`mcp_settings.txt`, `opencode.json`, `agent_workflow.md`", "Written at start: the MCP entry for the AI app"],
    ], [2.6, 4.2]),
    ("h2", "Commands"),
    ("code", "./install.sh                         # conda environment 'antares' + the two desktop icons\n"
             "./check.sh                           # read-only check of a server, report\n"
             "./run.sh control --tango             # Python Control's main panel (launchers/ANTARES.sh)\n"
             "./run.sh assistant --tango --motors tango   # the Beamtime Assistant (launchers/BeamtimeAssistant.sh)\n"
             "./run.sh control --module acquisition --tango --open spem   # Data acquisition alone (scan tests)\n"
             "launchers/Access_switch.sh read|write             # the access switch\n"
             "cd programs/python_control && python main.py --simulate    # development, fake devices\n"
             "cd programs/beamtime_assistant && python -m beamtime_assistant   # the Assistant on the twin\n"
             "python -m pytest tests                              # the repository's own tests",
     "Useful commands (from the top of ANTARES-srv unless said otherwise)"),
]
