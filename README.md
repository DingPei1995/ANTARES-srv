# ANTARES on the beamline servers (srv12, srv11)

The ANTARES programs for the beamline servers, which run **Python 3.6** and where nothing can be
installed: `/usr/Local/pyroot/PyTango3Root/bin/python3.6` (Python 3.6.13, 32 bit, PyTango 9.2, numpy
1.15, scipy 1.5, matplotlib 3.3, h5py 2.8, tkinter / Tk 8.5). Every window is Tk.

| Folder | What |
|---|---|
| [`python_version/`](python_version/README.md) | ANTARES Python Control: main panel, every panel, the Data acquisition program |
| [`beamtime_assistant/arpes_viewer/`](beamtime_assistant/arpes_viewer/README.md) | ARPES viewer: the Beamtime Assistant's ARPES viewer, converted (its readers and tools) with its windows in Tk; Tools column as in the Beamtime Assistant (also the live Data viewer of the Data acquisition program) |
| [`beamtime_assistant/`](beamtime_assistant/README.md) | The Beamtime Assistant: samples from a file prepared on another computer, Motor positions, Targets & positions, ARPES viewer with its buttons, Data acquisition (its AI assistant and digital twin are hidden until a local AI can be reached) |
| `devtools/port36.py` | Converts the upstream code (Python 3.10+) to Python 3.6; see its text |
| `srv12_check.py` | Read-only report of what a server offers (Python, Tango, display, data folder) |

## Start

```
git clone -b main https://github.com/DingPei1995/ANTARES-srv12-viewer.git
cd ANTARES-srv12-viewer
./install_desktop_icons.sh            # icons in ~/Desktop/ANTARES (double-click)
```

Or double-click the `.sh` files themselves in the file manager ("Run"), or start them from a terminal:

| Launcher | Opens |
|---|---|
| `python_version/ANTARES.sh` | Main panel, **reading** the beamline (the default: nothing can be sent) |
| `python_version/ANTARES_Operate.sh` | Main panel able to **act** on the beamline (asked first; the panels and the Data acquisition it opens act too) |
| `python_version/Data_Acquisition.sh` | Data acquisition, reading (dry runs and readings) |
| `python_version/Data_Acquisition_Operate.sh` | Data acquisition able to measure |
| `python_version/Data_Viewer.sh` | The live window of the running scan (alone; its *ARPES viewer...* button shows the ARPES viewer) |
| `python_version/apps/*.sh` | One panel alone, reading: Vacuum, Prep chamber sample stage, Undulator, Beamline optics, Main chamber positions, Homing |
| `beamtime_assistant/arpes_viewer/ARPES_viewer.sh` | ARPES viewer |
| `beamtime_assistant/BeamtimeAssistant.sh` | The Beamtime Assistant's main panel |

`python_version/run_python.sh` (used by every launcher) picks the Python: `$ANTARES_PYTHON` if set,
else the PyTango3Root Python, else `python3`; it runs as a login shell, so `TANGO_HOST` is set even
from a double-click.

**Tango only.** Every program works on the real Tango system (`TANGO_HOST`); there are no simulated devices
on the servers, whatever `config/settings.json` says. Reading is the default (read-only on and locked);
only the `*_Operate.sh` launchers (they set `ANTARES_OPERATE=1`) can act, and their read-only switch locks
them again. The Beamtime Assistant reads the beamline through Tango, read only.

The program is detached from the terminal: the launcher returns at once, and
closing the terminal (or a terminal the file manager opened for "Run in Terminal") leaves the program
running. Its messages: `python_version/logs/launcher_errors.log`. To keep a program in the terminal
(debugging): `ANTARES_FOREGROUND=1 python_version/ANTARES.sh`.

## Sharp windows (the display of the PC)

The servers draw their windows on the X server of the PC in front of you (`DISPLAY=<PC>:0`: VcXsrv,
Xming, MobaXterm ...). When Windows displays at more than 100 % (Settings > Display > Scale: 125 %, 150 %),
it enlarges the X server's whole picture by stretching it, and every window looks blurred. To fix it:

1. **On the PC, once**: let the X server draw at the screen's own pixels. Right-click the X server's program
   (e.g. `C:\Program Files\VcXsrv\vcxsrv.exe`, `Xming.exe`, or MobaXterm's) > Properties > Compatibility >
   *Change high DPI settings* > tick *Override high DPI scaling behavior*, *Scaling performed by:
   Application* > OK, then restart the X server. (MobaXterm: Settings > X11 also has a DPI choice.) The
   windows are now sharp, but smaller.
2. **On the server, once**: make the ANTARES windows bigger again, without blur, by the factor Windows used
   (1.25, 1.5 ...) -- fonts, windows, list rows and plots:

   ```
   echo 1.5 > ~/.antares_ui_scale
   ```

   Every program reads it at its next start (or `ANTARES_UI_SCALE=1.25 ./ANTARES.sh` for one start).

## Tests (on a development machine)

```
cd python_version && xvfb-run -a python3.6 -m pytest tests
cd beamtime_assistant && xvfb-run -a python3.6 -m pytest tests
cd beamtime_assistant/arpes_viewer && xvfb-run -a python3.6 -m pytest test
```

> **中文简要说明**：本仓库是 ANTARES 程序在 beamline 服务器（srv12、srv11，Python 3.6、不能安装任何包）上的版本，
> 界面全部为 tkinter。`python_version/` 是 Python Control（主面板、各 panel、Data acquisition）；
> 所有程序只连真实 Tango：默认只读（`ANTARES.sh`、`Data_Acquisition.sh`、`apps/*.sh`），要操作用 `*_Operate.sh`；
> 没有模拟设备。Data acquisition 的 Data viewer 只开实时窗口，需要时用其中的 "ARPES viewer..." 按钮打开 ARPES viewer。
> `beamtime_assistant/arpes_viewer/` 是 ARPES viewer：由 Beamtime Assistant 里的 ARPES viewer 转换而来（读取和工具代码直接转换，窗口用 Tk 重画，左边是同样的 Tools 栏），同时是 Data acquisition 的实时 Data viewer；
> `beamtime_assistant/` 是 Beamtime Assistant（样品文件需先在别的电脑上用 QuickAlignment 准备好，再在这里读入；
> AI assistant 和 digital twin 暂时隐藏，等可以接入 local AI 后再开放）。
> 运行 `./install_desktop_icons.sh` 后在桌面 `ANTARES` 文件夹里双击图标即可启动，也可以直接双击 `.sh` 文件。
> 界面发虚：是 Windows 显示缩放（125%/150%）把 PC 上的 X server 画面整体拉伸造成的。先在 PC 上把 X server 程序的
> 属性 > 兼容性 > 更改高 DPI 设置 > 替代高 DPI 缩放行为，设为“应用程序”；再在服务器上 `echo 1.5 > ~/.antares_ui_scale`
> 把字体和窗口放大（见上面 "Sharp windows"）。
