# ANTARES on the beamline servers (srv12, srv11)

The ANTARES programs, as they are (PyQt5), for the beamline servers. They run in the conda environment
`antares` (Python 3.12, from the servers' conda: `/usr/Local/miniforge3`, SOLEIL's mirror of conda-forge),
made once by `install.sh`. srv11 and srv12 share the home folder, so one installation serves both.

| Folder / file | What |
|---|---|
| `programs/python_control/` | ANTARES Python Control: main panel, every panel, Data acquisition, Data viewer |
| `programs/beamtime_assistant/` | The Beamtime Assistant (ANTARES Beamtime Advisor): Data storage (the data connection), Current optics, Samples & devices and Targets & positions (QuickAlignment), ARPES viewer, Data acquisition (the only place it is opened from), Motor positions |
| `docs/` | **Documentation of both programs** (since 2026-12-02): `docs/technical/ANTARES-srv_Technical_Document_EN.pdf` (the technical document, for maintenance; built by `docs/technical/tools/`), `docs/python_control/` (window tree, screenshots), `docs/beamtime_assistant/USER_GUIDE.md` (user guide) |
| `launchers/` | One `.sh` per program (double-click, or from a terminal) |
| `install.sh` | Makes / updates the conda environment, puts the icons on the desktop |
| `check.sh` | Read-only check of everything; writes a report to send |
| `run.sh` | Used by every launcher: the environment, the window scale, detached start |
| `site/sitecustomize.py` | What the servers need on top of the programs (see "Differences") |
| `error_logs/` | Errors of hardware write operations (failed or refused commands and writes), one file per day |
| `operation_logs/` | Every hardware operation, one file per day, the last week kept |
| `launchers/Server_test.sh` | **ANTARES server test** (desktop icon): the tests of the current development step one after the other, read only; each asks what was seen; a last box lists the reports in `reports/` to upload to GitHub |
| `tools/archive/test_vacuum_colours.sh` | Server test: how COOX colours the vacuum readings (green / orange): for every gauge and ion pump the reading, its Tango quality, the alarm limits of the attribute configuration, the device's own thresholds and properties; report in `reports/` |
| `tests/scan_tests/Test_*.sh` | **Scan tests**, one double-click per scan window (SPEM, Focus, Map/Cut, Photon energy, Scan sequence, Motor scan, SigRay): asks the setup, opens Data acquisition with that window, records every scan; after the program is closed, the report `reports/scan_test_<window>_<server>_<time>.txt` (tools/lib/scan_test.sh, tests/scan_tests/README.md) |
| `test_data/` | Local fallback of the NeXus files: every real scan of Data acquisition writes one .nxs (the ANTARES layout ARPES viewer reads), point by point from a background thread, on srv5 where the data storage always wrote (`/nfs/srv5/spool1/tangorecorder/<project>/<dataSubDirectory>/<rootFileName>_<time>.nxs`, without the RecordingManager); here only when srv5 cannot be written, copied to srv5 later; then copied to Ruche. Not in git (test_data/README.md) |
| `tests/scan_tests/Test_Resources.sh` | Measures only: srv11's memory / CPU, the hosts of the data devices, the writing speed to srv5, the cost of the NeXus writing, ssh to srv5 (moving the data work to srv5: HANDOFF.md); report `reports/resources_<server>_<time>.txt` |
| `tests/scan_tests/Test_srv5_environment.sh` | Read only: can a program of ours run on srv5 (the data recorder there, the Starter, ssh: Python / Java / Tango / h5py, rights); report `reports/srv5_environment_<server>_<time>.txt` |
| `tests/scan_tests/Test_Ruche_access.sh` | Can srv11 / srv12 write directly to Ruche, could a user's login open his project folder (NFS sec=, rights, LDAP / Kerberos; one probe file made and removed); report `reports/ruche_access_<server>_<time>.txt` |
| `tests/scan_tests/Test_Data_connection.sh` | Read only, after the scan tests: the data connection (project, files still on srv5, file list, fetched copies, com-antares files on Ruche checked, scan lock); report `reports/data_connection_<server>_<time>.txt` |
| `tools/archive/test_new_scans.sh` | The current server test: the new scans of Data acquisition (Rotation, Motor, SigRay vs MCP) as dry runs on the real positions, and a read-only look at the MCP camera; report in `reports/` |
| `tools/archive/find_tango_trend.sh` | Read-only test: finds the trend of the Tango Java tools (ATK `Trend`) and opens it on two values; report in `logs/tango_trend_test/` |
| `environment.yml` | The packages of the environment |
| `CHANGELOG.md` | What changed, day by day, and why |
| `HANDOFF.md` | State of the work and the servers' facts, for the next session |
| `UPSTREAM.md`, `CLAUDE.md` | Where the programs came from and who takes from here; the rules for coding agents |

**`programs/` holds the programs themselves** (since 2026-11-30, merged with their whole history): Python Control
(`programs/python_control/`, also for the Windows PC of the analyser: its `config/site.json`) and the Beamtime
Assistant (`programs/beamtime_assistant/`). They are edited here. Two upstream repositories are copied
in: ARPES-viewer (fixes of ARPES viewer) and ANTARES-stage-alignment (algorithms and configs); ANTARES-beamtime-advisor
and ANTARES-beamtime-assistant are outdated (UPSTREAM.md).

## The Windows PC of the analyser

Clone (or download) this repository on the PC and use `programs\python_control\`: `Setup_Python.bat` once, then
double-click `ANTARES.pyw`, `Data_Acquisition.pyw`, `Data_Viewer.pyw`. `config\site.json` says `"analyser_pc"` (the
default: Tango backend, the PC's TANGO_HOST); `config\sites\analyser_pc.json` holds what changes there (e.g.
`"acquisition_mode": "direct"` for the analyser's LabVIEW TCP server). On the servers `run.sh` sets the site `srv`.

## Install (once)

```
git clone -b main https://github.com/DingPei1995/ANTARES-srv.git
cd ANTARES-srv
./install.sh          # the conda environment "antares" (a few minutes, about 2 GB) and the desktop icons
./check.sh            # read only: every program started invisibly, Python Control's read-only test
```

`check.sh` writes `check_report_<server>_<date>.txt`: send it. After a `git pull`, run `./install.sh` again
when `environment.yml` changed (it brings the environment up to date). `./install.sh --icons-only` only
redoes the icons (e.g. after moving the folder).

## Start

Double-click an icon on the desktop (`/home/experiences/antares/com-antares/Desktop`, the `antares-*` icons), or a launcher in the file manager ("Run"), or from a terminal:

| Launcher | Opens |
|---|---|
| `launchers/Access_switch.sh` | **The access switch**: READ ONLY ⇄ WRITE for the launchers below (its icon's name shows the mode) |
| `launchers/ANTARES.sh` | Python Control's main panel (desktop icon); the panels it opens follow the same mode. No Data acquisition card since 2026-12-02 |
| `launchers/Data_Acquisition.sh` | Data acquisition alone (no icon; the scan tests): its data line has *Connect the data …*. For a beamtime it is opened from the Beamtime Assistant |
| `launchers/Data_Viewer.sh` | Python Control's Data viewer (result files only, never Tango) |
| `launchers/apps/*.sh` | One panel alone: Vacuum, Prep chamber sample stage, Undulator, Beamline optics, Main chamber positions, Homing, Trend (= the ATK Trend of TangoRoot, read only) |
| `launchers/BeamtimeAssistant.sh` | The Beamtime Assistant on Tango (desktop icon): Data storage at the top, Current optics, Samples & devices, Targets & positions, ARPES viewer, Data acquisition. On READ read only; on WRITE its moves (through its safety checks, approved in its window) and Data acquisition's scans can be sent |
| `launchers/ARPES_viewer.sh` | ARPES viewer |

### The access switch (read only / write)

Double-click **ANTARES access: ...** on the desktop (`launchers/Access_switch.sh`): it shows the current mode and
asks whether to change it; from a terminal, `launchers/Access_switch.sh read` or `... write` sets it without
asking. The mode is the word in `~/.antares_access` (**missing = WRITE**, the default since 2026-11-30), so it
holds for srv11 and srv12 (shared home).

- **WRITE** (default): write control of all the hardware. Python Control (main panel, panels, Data acquisition)
  starts with control enabled: set-points, commands, motor moves and scans are sent, each one still confirmed and
  logged by Python Control (`programs/python_control/logs/actions.log`). Its windows have no read-only switch any
  more: their check box is **Staff mode** (ticked, after the staff question: Homing, Jive and Astor appear on the
  main panel; Jive and Astor open with write access). The Beamtime Assistant may act (`tango.read_only` false,
  `allow_unlock` and `agent_control_enabled` true, whatever its `configs/assistant.json` says): every move and scan
  still goes through its safety checks (order, limits, anti-collision) and waits for approval in its window.
- **READ ONLY** (`launchers/Access_switch.sh read`): Python Control is locked; nothing can be sent to the beamline.

A window takes the mode when it starts: after switching, close the open windows and start them again. Every
change is written to `logs/access_switch.log`. The viewers read only in both modes. **One window for both
programs**: the Motor positions card of the Beamtime Assistant opens Python Control's own program (the same window
as its launcher; one copy, brought to the front when already open); Data acquisition, with the Data storage of the
Assistant's main panel, runs inside the Assistant (one per server); the AI assistant card is hidden. **Desktop
icons** (`install.sh`, 2026-12-02): only *ANTARES main panel* and *Beamtime Assistant*; the other launchers
(access switch, server test, panels, ARPES viewer, Data viewer) are started from `launchers/`. `check.sh` always reads only (`--read-only` always locks, and it ignores the switch).

### Errors of hardware write operations (error_logs/)

Every command or attribute write that **fails** (Tango answers with an error) or is **refused** (read-only
switch, exclusive group / interlock), from any program started here, is written to
`error_logs/write_errors_<YYYY-MM-DD>.log`: time, what was sent, the Tango reason, the Python traceback, the
code that asked for it, the server, program and access mode (`error_logs/README.md`). `check.sh` shows the last
lines of the last three files: send them with the report.

### Hardware operations (operation_logs/)

Every action sent to the beamline (SENT / OK / FAILED, REFUSED, EMERGENCY, the read-only switch, the undulator
in use) by any program started here: `operation_logs/operations_<YYYY-MM-DD>.log`, one line per action with the
server, process and program; a week is kept (older files are deleted at the first action of a day). Written by
Python Control's gateway; `site/sitecustomize.py` gathers every program's file here (`operation_logs/README.md`).

### In the windows

- A set-point: type the value, then **Go** (or Enter). The value stays in the field afterwards, so the last value
  asked for is always visible (its tooltip: when it was sent).
- Every confirmation: **Yes** on the left, **No** on the right ("No" is still the default button).

The program is detached from the terminal (the launcher returns at once; closing the terminal leaves the
program running). Messages of a program that cannot start: `logs/launcher_errors.log` (a box says so), and
the program's own `programs/<program>/logs/`. To keep it in the terminal: `ANTARES_FOREGROUND=1 launchers/ANTARES.sh`.

## Differences from the Windows PC (site/sitecustomize.py, run.sh)

- **Python**: the profile of the servers puts the Python 3.6 packages of `/usr/Local/pyroot` in `PYTHONPATH`
  and `LD_LIBRARY_PATH`; they break the environment's numpy, so `run.sh` clears both for the programs (nothing
  changes for the other programs of the servers).
- **Tango only, reading by default**: every launcher passes `--tango`; read or write comes from the access
  switch (`~/.antares_access` -> `ANTARES_ACCESS` in `run.sh` -> `site/sitecustomize.py`, for Python Control's
  `config/settings.json` and the Beamtime Assistant's `configs/assistant.json`); `--read-only` always wins.
- **Write errors**: the gateway of Python Control (and its two copies in the Beamtime Assistant) also writes
  every failed or refused command / write to `error_logs/` (`ANTARES_ERROR_LOGS`: another folder), and puts
  the day files of the operations of every program in `operation_logs/` (`ANTARES_OPERATION_LOGS`).
- **Tango Java tools**: ATKPanel, Jive and Astor are started with the Linux scripts of TangoRoot
  (`$TANGO_ROOT`, else `/usr/Local/TangoRoot`, `bin/linux/`), read only with their own option.
- **Python Control's read-only test** (`tools/readonly_test.py`, run by `check.sh`): `WARNING_CATEGORIES`,
  missing upstream, is defined, so the test no longer stops at its first problem.

## Sharp windows (the display of the PC)

The servers draw their windows on the X server of the PC in front of you (`DISPLAY=<PC>:0`: VcXsrv,
Xming, MobaXterm ...). When Windows displays at more than 100 % (Settings > Display > Scale: 125 %, 150 %),
it enlarges the X server's whole picture by stretching it, and every window looks blurred. To fix it:

1. **On the PC, once**: right-click the X server's program (e.g. `C:\Program Files\VcXsrv\vcxsrv.exe`) >
   Properties > Compatibility > *Change high DPI settings* > tick *Override high DPI scaling behavior*,
   *Scaling performed by: Application* > OK, then restart the X server. The windows are now sharp, but smaller.
2. **On the server, once**: make the ANTARES windows bigger again by the factor Windows used:

   ```
   echo 1.5 > ~/.antares_ui_scale
   ```

   Every program reads it at its next start (`QT_SCALE_FACTOR`; or `ANTARES_UI_SCALE=1.25 launchers/ANTARES.sh`
   for one start).

## Development machine

```
python -m pytest tests                    # this repository's own files
cd programs/beamtime_assistant && python -m pytest                                 # the Beamtime Assistant
cd programs/python_control && QT_QPA_PLATFORM=offscreen python tests/test_ui_panels.py   # Python Control (and the other tests/*.py)
```

> **服务器测试**：双击桌面上的 **ANTARES server test**（第一次先运行 `./install.sh --icons-only` 生成图标，或在文件管理器里双击
> `launchers/Server_test.sh` 选 Run）。测试结束时会弹窗问你看到了什么，报告存在 `reports/`，把它上传到 GitHub 的
> `reports/` 文件夹即可。
>
> **中文简要说明**：本仓库是 ANTARES 程序在 beamline 服务器（srv12、srv11）上的版本：直接运行原版程序（PyQt5），
> 用服务器的 conda（`/usr/Local/miniforge3`，SOLEIL 的 conda-forge 镜像）建的环境 `antares`（Python 3.12）。
> 第一次：`./install.sh`（建环境、桌面放图标），然后 `./check.sh`（只读检查，生成报告发给我）。
> `programs/` 里就是 Python Control 和 Beamtime Assistant（Advisor）本身（2026-11-30 起带历史并入本仓库，直接在这里改；
> advisor / assistant 两个仓库是下游）。Windows 分析器电脑：用 `programs\python_control`，`config\site.json` 选 analyser_pc。所有程序只连真实 Tango，默认只读；读/写由桌面上的 **ANTARES access** 图标切换
> （`launchers/Access_switch.sh`，双击即可；WRITE 时程序启动后直接可以动电机、扫描，每个操作仍会确认并记日志；
> 切换后要把已开的窗口关掉重开）。WRITE 时开放所有硬件的写入控制：Python Control 全部窗口，以及 Beamtime Assistant
> （它的移动和扫描仍经过安全检查并在窗口里批准）。硬件写入操作的报错（失败或被拒绝的命令/写入，含 Tango 原因和
> traceback）记录在 `error_logs/write_errors_<日期>.log`，`check.sh` 会显示最近的内容。
> Data acquisition 新增 Motor scan（任意 1–2 个电机 / DeflX / hv × MBS）、Rotation scan（SRn / SRz，自动修正样品位置，
> 保持同一个样品点）和 SigRay vs MCP（capillary 对准，PI X × PI Z 的 MCP 强度）；每个扫描开始前检查限位、防碰撞和 2D 文件大小
> （太大时提示 combine slices to 20）。
> Trend 图标（以及主面板的 Trend）现在打开 TangoRoot 自带的 ATK Trend（只读）；打不开时退回 Python Control 自己的趋势窗口。
> 所有硬件操作按天记录在 `operation_logs/operations_<日期>.log`，保留一周。设定值输入后按 **Go**，输入的值保留在框里；
> 确认框 Yes 在左、No 在右。服务器登录环境里的 `PYTHONPATH`/`LD_LIBRARY_PATH` 指向旧的 Python 3.6 包，
> `run.sh` 只对这些程序清掉，不影响服务器上别的程序。界面发虚：PC 上 X server 程序设 "替代高 DPI 缩放行为 = 应用程序"，
> 服务器上 `echo 1.5 > ~/.antares_ui_scale`。以前的 Python 3.6 + Tk 版本已移除。
