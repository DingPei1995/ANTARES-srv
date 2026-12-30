# stage_model/ - stage geometry (copy)

Upstream commit: DingPei1995/ANTARES-stage-alignment a159131 2026-12-30 Add ANTARES L4Ang0d8 angular-scale calibration support to BZ angle recommendations

Copy of the core of the ANTARES-stage-alignment project (`src/quickalignment/core/`), used by the stage drawing of
Main Chamber Positions. Only `DEFAULT_FOLDER` in `calibration.py` was changed. Re-copy when that project changes:
`python tools/sync_stage_model.py --stage <ANTARES-stage-alignment checkout>` (also copies its
`configs/calibration_*.json` into `config/stage_alignment/` and writes the commit above).

Part of the ANTARES interface, Python version. Overview of all folders: `../FOLDERS_AND_UPLOAD.md`; details of every file: `../PythonVersion-File-Guide-EN.md`; architecture: the technical document, `docs/technical/` at the top of ANTARES-srv (PDF).
