# Handoff (2026-11-27)

State of the work for the next session. 中文摘要在最后。

## 1. What was done on 2026-11-27

### ANTARES-stage-alignment (main = `ef35d74`)
- Uploaded by the user that day: **plate tilted in the holder**, `StageConfig.plate_tilt_u / plate_tilt_v` (deg; the plate
  surface rises towards the analyzer along +u / +v, turns with SRn and the piezo), used by the stage model,
  `height_from_sn` / `sn_from_height` (now take the sample's `u, v`) and the starting normal of the Brillouin-zone
  tools (`plate_normal`). Five 2026-11-27 zone-plate configurations, all with tilt u -0.2634 deg, v +1.5952 deg;
  the 2026-10-24 configurations deleted, the 2026-11-17 ... 11-20 zone-plate ones moved to `configs/archive/`.
- Added by Claude (`ef35d74`): the three tests that reproduce the 2026-10-24 configurations read them from
  `tests/data/old_configs/`; the committed `__pycache__` files removed; BOM of `tests/test_bz_target.py` removed.
  281 tests pass. **The upstream docs do not describe the plate tilt yet.**

### ANTARES-beamtime-assistant (main = `0465b60`) and ANTARES-beamtime-advisor (main = `ec8fdad`)
- `sync_upstream.py --only stage` from stage-alignment `ef35d74`. `devtools/sync_upstream.py` now also removes a
  copied configuration whose upstream file is gone (`--check` names it), so `configs/stage_alignment/` has no
  2026-10-24 / archived files any more.
- `docs/USER_GUIDE.md` section 2: a paragraph on the plate tilt. Agent catalog regenerated (no change).
- Tests: assistant 63 passed, advisor 67 passed.
- Screenshots: assistant 00-13 and 16 renewed. **Open:** `devtools/screenshots.py` hangs at step 14 (AI
  assistant window, waits forever) in the assistant; in the advisor it stops at once (`a.world` is None: no twin
  since the "Manual mode" commit `c54665a`), so the advisor's screenshots were left unchanged.

### ANTARES-srv12-viewer (this repository, main = the commit with this file)
- The Python 3.6 + Tk version (`python_version/`, `beamtime_assistant/`, `devtools/port36*`, `srv12_check.py`,
  `install_desktop_icons.sh`) is **removed**. The programs now run unchanged (PyQt5) in a conda environment.
  See README.md for the layout: `programs/` (copies), `install.sh`, `check.sh`, `run.sh`, `launchers/`,
  `site/sitecustomize.py`, `environment.yml`, `devtools/sync_programs.py`, `tests/test_srv12.py`.
- Tested here only in simulation (no Tango, no conda in the development container): the six programs start
  through `run.sh`, launcher / Operate rules and the sitecustomize fixes pass `tests/` (22 tests).
  **Not yet run on srv12.**

## 2. Facts about srv11 / srv12 (from the user's reports, 2026-11-27)

- CentOS 7.9, glibc 2.17, 64 cores, 32 GB. Home `/home/experiences/antares/com-antares` on NFS, **shared by srv11
  and srv12** (one installation serves both; 15 GB free). `TANGO_HOST=tangodb:20001,tangodb:20002` (srv2).
- conda: `/usr/Local/miniforge3/bin/conda` (26.9.4, base read only), **not on the PATH** of a script. Channels
  from `/usr/Local/miniforge3/.condarc`: `https://condaforge.synchrotron-soleil.fr/get/{soleil,mini-conda-forge}`
  (conda-forge mapped to the mirror). envs_dirs / pkgs_dirs: `~/miniforge3/envs`, `~/miniforge3/pkgs`.
  A dry run of `python=3.12 numpy scipy matplotlib h5py pyqt pyqtgraph pytango pillow pytest` solves
  (pytango 10.3.2, pyqt 5.15.11, Qt 5.15.15, pyqtgraph 0.14.0).
- IT's environment `~/miniforge3/envs/taurus` (Python 3.14, taurus 5.5, pytango 10.3.2, PyQt5, no matplotlib):
  **do not touch it**.
- **The login profile sets** `PYTHONPATH=/usr/Local/pyroot/PyNeXus3Root/.../python3.6/site-packages:...PyScientific3Root...`
  and `LD_LIBRARY_PATH=/usr/Local/pyroot/...` (not in the user's dot files). They break numpy of any conda
  Python; with them cleared, taurus' Python imports numpy / tango and reads Tango (database srv2, 210 servers,
  MBS ping 134 us, state STANDBY). `run.sh`, `install.sh` and `check.sh` clear them for our programs only.
- Network: github.com reachable through `proxy:8080`; pypi.org and conda.anaconda.org refused (pip installs
  nothing: conda only). The ANTARES repositories other than stage-alignment are private.
- Display: X server of the PC (`DISPLAY=172.19.24.x:0`), 3840x1080, 96 dpi, GLX = llvmpipe (software, OpenGL 2.1);
  Qt windows open (the "qglx_findConfig" / "Session management" warnings are harmless).
- Old Tk version used `/usr/Local/pyroot/PyTango3Root/bin/python3.6` (Python 3.6.13, Tk 8.5): no longer used.

## 3. Next steps

1. The user runs on srv12 (repository probably `~/ANTARES-srv12-viewer`): `git pull`, `./install.sh`,
   `./check.sh`, and uploads `check_report_*.txt`. Read it:
   - `install.sh` failing: conda path, the mirror, a package name (e.g. `colorama` was added for pyqtgraph 0.14);
   - `check.sh` "FAILED" / "ERRORS" lines: the program's traceback is under it;
   - TangoRoot: `check.sh` prints the ATKPanel / Jive / Astor command lines (expects `/usr/Local/TangoRoot/bin/linux/`);
   - Python Control's read-only test: `programs/python_control/logs/tango_test/error_log_latest.log` (excerpt in the report).
2. Then the user tries the windows by hand (icons in `~/Desktop/ANTARES`), reading first, Operate later.
3. After an upstream change: in a development checkout with ANTARES-Python-Control and ANTARES-beamtime-advisor next
   to this repository, `python devtools/sync_programs.py`, `python -m pytest tests`, commit, merge into main.
4. Open items elsewhere: stage-alignment docs for the plate tilt; the two screenshot scripts (section 1).

## 4. Rules (from the repositories' CLAUDE.md and the user)

- Never edit `programs/` (nor `_vendor/`, `_apps/` of the assistant / advisor): change upstream and sync; adapt
  from own files (`site/sitecustomize.py`, `run.sh`).
- Numbers in the standard format (`1234.5`), never the system locale. Documentation in English.
- Safety: Tango read only by default; acting only through Python Control's own confirmations (Operate launchers
  only unlock its switch); the Beamtime Assistant stays read only with agent control off.
- Work on branch `claude/beautiful-davinci-n5cgh5`, then merge into main (fast-forward so far) when the user asks.

## 中文摘要

- 2026-11-27：stage-alignment 新增"样品板在样品架里的倾斜"（plate_tilt_u/v）和 5 个新的 zone plate 配置；已同步到
  assistant 和 advisor（测试通过，User Guide 已加说明），全部 merge 进 main。上游文档还没写这个倾斜；两个截图脚本
  有问题（assistant 卡在第 14 步，advisor 一开始就报错），截图只更新了一部分。
- srv12 仓库：删掉了 Python 3.6 + Tk 版本，改为在 conda 环境 `antares`（Python 3.12）里直接运行原版程序。
  服务器上还没跑过。下一步：在 srv12 上 `git pull`、`./install.sh`、`./check.sh`，把 `check_report_*.txt` 发给新 session。
- 服务器要点：conda 在 `/usr/Local/miniforge3/bin/conda`（不在脚本的 PATH 里），用 SOLEIL 镜像；登录环境里的
  `PYTHONPATH`/`LD_LIBRARY_PATH` 指向旧 Python 3.6 包，会弄坏 numpy，我们的脚本只对自己的程序清掉；
  srv11 和 srv12 共用 home；IT 的 taurus 环境不要动；pip 不能用（pypi 被代理拒绝）。
