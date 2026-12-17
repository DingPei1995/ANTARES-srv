# Notes for coding agents (ANTARES-srv)

One repository for the beamline servers srv11 / srv12 and the Windows PC of the analyser.

- `programs/python_control/`: ANTARES Python Control, **edited here** (its own README; `config/site.json` chooses the
  place: analyser_pc / srv / development). Its tests: `cd programs/python_control && QT_QPA_PLATFORM=offscreen python
  tests/test_ui_panels.py` (also test_acquisition_modes, test_presets_interlock, test_catalog, test_viewer, test_scan_window_fixes,
  test_goto_and_lock, test_beam_loss, test_stability, test_position_lock, test_focus_finder, test_scan_inputs, test_time_budget, test_acquisition_window, test_tango_corrections, test_agent_acquisition, test_alarm_notifier, test_trend_library, test_printing).
- `programs/beamtime_assistant/`: the Beamtime Assistant, **edited here**; its own `CLAUDE.md` applies inside it (never
  edit its `_vendor/` or `_apps/`). Its digital twin is frozen: its loop tests are not run unless the owner asks
  (see its CLAUDE.md). It uses Python Control where it is (no copy since 2026-12-01: no sync after a
  change of Python Control); `python -m pytest` there.
- `programs/snip/`: ANTARES Snip, a standalone screenshot tool for the servers (owner, 2026-12-16): NOT connected to
  any other program (its own launcher, installer and test). Leave it alone in every update that does not mention it.
- `docs/`: the documentation of both programs (since 2026-12-02): `docs/technical/` the technical documents, three
  parts since 2026-12-17 (owner; `docs/technical/README.md`), built with `python build_pdf.py` in `docs/technical/tools/`:
  Part 1 architecture and hardware maintenance (`content_architecture.py`: update only when the architecture, the
  deployment or a hardware procedure changes), Part 2 user interface and functions, written so that a person without
  AI help can change the windows and add functions (`content_ui.py`: update its recipes and its catalogue of
  functions with every new, removed or moved function), Part 3 AI assistant and agent interfaces (`content_ai.py`), `docs/python_control/`, `docs/beamtime_assistant/` (the user guide).
- This repository's own files: `run.sh`, `install.sh`, `check.sh`, `launchers/`, `site/sitecustomize.py` (the Linux
  specifics, applied at start-up), `tools/` (server tests), `tests/` (`python -m pytest tests`).
- Upstream (owner, 2026-12-02; UPSTREAM.md): only two repositories, copied here and never edited here:
  **ARPES-viewer** (small fixes of ARPES viewer) and **ANTARES-stage-alignment** (QuickAlignment: algorithms and
  configs, e.g. the configurations at different photon energies needed before the photon-energy-dependent scans).
  Change them upstream, then copy (`devtools/sync_upstream.py` of beamtime_assistant; `tools/sync_stage_model.py` of
  python_control). ANTARES-beamtime-advisor and ANTARES-beamtime-assistant are outdated: no downstream any more.
  **A copy of QuickAlignment is complete** (owner, 2026-12-17): its algorithms and the windows the Assistant embeds,
  with every module they import (also inside functions); a module new upstream goes into the lists of
  `sync_upstream.py`. **Tests after a copy of QuickAlignment, only these** (owner, 2026-12-17: a few minutes, not the
  whole suites; QuickAlignment's own tests run upstream): beamtime_assistant `python -m pytest tests/test_vendor.py
  tests/test_ui_apps.py` (`timed.py` name `beamtime_assistant:test_ui_apps`, about 1.5 min; `test_vendor.py` checks
  that every imported module was copied), and python_control `tests/test_acquisition_modes.py` when `stage_model/`
  changed (`python_control:test_acquisition_modes`, about 1.5 min). Run them one after the other in the foreground
  through `devtools/timed.py`.
- **Changelog.** Every change goes into `CHANGELOG.md` (repository root), under the entry of the day (newest
  first; no version number, an entry is named by its date): what changed and why, in a few lines. HANDOFF.md
  keeps the state of the work and what is still to check; the changelog is the record of what was done.
- Owner's rules: after every update merge into `main` and push (this repository only). Every test on the servers is one double-click
  (`launchers/Server_test.sh` -> `tools/lib/server_test.sh`, which runs the `.sh` at the top of `tools/`), reports in
  `reports/`. **`tools/` holds only the file of the current test** (owner, 2026-12-07: no mis-click): when a test is
  done, move it (and its .py) to `tools/archive/`; helpers that are still used live in `tools/lib/`. Numbers in the standard format
  (1234.5), English only in the repository (owner, 2026-12-07: the repository is public; no Chinese summaries); exception (owner, 2026-12-16): the French of messages that are sent in English AND French (the alarm emails: `programs/python_control/runtime/alarms.py`, `runtime/alarm_notifier.py`, `config/alarm_names.json`, `config/alarm_rules.json`, `tools/alarm_review.py`). See HANDOFF.md.
- **How long the tests take (owner, 2026-12-07: "after 5 min I cannot tell stuck from normal").** Run every suite
  that takes more than a few seconds through `python devtools/timed.py <name> [--cwd DIR] -- <command>`: it prints
  the usual time (median of the last passing runs, kept in `devtools/test_times.json`, committed) and the time after
  which the run is probably stuck (2x the usual + 30 s), and records the duration when the run passes. When starting a
  test in the background, tell the owner its usual time; past the "probably stuck" time, look at what it waits on
  instead of waiting longer. `python devtools/timed.py --list` shows them all. Names: `srv:pytest tests`,
  `python_control:<test file>`, `beamtime_assistant:pytest` (or `:<test file>`), `arpes_viewer:pytest`.
- **Missing packages in a cloud (Claude Code) session:** every session starts in a FRESH container cloned from
  GitHub, and the environment has no setup script, so only what the image brings is there (Python 3.13, no PyQt5,
  h5py, matplotlib, scipy, pyqtgraph, colorama, PyTango). Nothing installed in an earlier session is kept. Install the
  test dependencies first, into the system site-packages (a plain `pip install` here lands in `~/.local`, which the
  tests that start a program with a temporary `HOME`, e.g. beamtime_assistant `tests/test_single_viewer.py`, do not
  see):
  `python -m pip install -q --target /usr/local/lib/python3.13/site-packages PyQt5 numpy h5py matplotlib scipy Pillow pyqtgraph colorama psutil pyyaml pytest`
  (the list of `environment.yml`; pyqtgraph 0.14 imports colorama). PyTango is not installed: `test_tango_backend.py`
  is skipped in the cloud and runs on srv11 / srv12 only. A "ModuleNotFoundError" in a test is then the container,
  not the code.
