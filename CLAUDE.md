# Notes for coding agents (ANTARES-srv)

One repository for the beamline servers srv11 / srv12 and the Windows PC of the analyser.

- `programs/python_control/`: ANTARES Python Control, **edited here** (its own README; `config/site.json` chooses the
  place: analyser_pc / srv / development). Its tests: `cd programs/python_control && QT_QPA_PLATFORM=offscreen python
  tests/test_ui_panels.py` (also test_acquisition_modes, test_presets_interlock, test_catalog, test_viewer, test_scan_window_fixes).
- `programs/beamtime_assistant/`: the Beamtime Assistant, **edited here**; its own `CLAUDE.md` applies inside it (never
  edit its `_vendor/` or `_apps/`). It uses Python Control where it is (no copy since 2026-12-01: no sync after a
  change of Python Control); `python -m pytest` there.
- `docs/`: the documentation of both programs (since 2026-12-02): `docs/technical/` the technical document (built from
  `docs/technical/tools/content_en.py` with `python build_pdf.py en`; update it when the architecture of either program
  changes), `docs/python_control/`, `docs/beamtime_assistant/` (the user guide).
- This repository's own files: `run.sh`, `install.sh`, `check.sh`, `launchers/`, `site/sitecustomize.py` (the Linux
  specifics, applied at start-up), `tools/` (server tests), `tests/` (`python -m pytest tests`).
- Owner's rules: after every update merge into `main` and push; only this repository (ANTARES-beamtime-advisor and
  ANTARES-beamtime-assistant are downstream, not updated each time). Every test on the servers is one double-click
  (`tools/server_test.sh`, icon "ANTARES server test"), reports in `reports/`. Numbers in the standard format
  (1234.5), English documentation (a short Chinese summary in README / HANDOFF is fine). See HANDOFF.md.
