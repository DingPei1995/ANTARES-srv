# Data acquisition 的两种模式：LabVIEW 结构分析、方案、待测清单

日期：2026-11-24。对应代码：`acquisition/modes.py`、`mbs_tcp.py`、`storage.py`、`scanserver.py`，`tango_access/backend_route.py`，配置 `config/acquisition.json`。
切换：`config/acquisition.json` 的 `"acquisition_mode": "tango"`（第一步）或 `"direct"`（第二步），然后重启 `Data_Acquisition.pyw`（GenAcqTE.vi 也要按下面的 A1 切换后重启）。

---

## 1. LabVIEW 程序结构（从 VI 文件本身读出，这台电脑没有 LabVIEW）

方法：直接解析 `D:\Codes\A1Soft\GenAcqTE.vi` 的 RSRC 资源（子 VI 依赖表 LIvi、block diagram 堆 BDHb、前面板数据），以及相关子 VI 和 `EpicsServer` 目录。**以下是从二进制里读到的名字和注释推出来的结构，不是在 LabVIEW 里看到的连线**。

### 1.1 GenAcqTE.vi 是什么

- A1Soft（MBS 的采集程序）的主 VI。依赖约 120 个 A1Soft 子 VI：采集循环（`AcqFixCnt`、`AcqSwept`、`AcqDither`、`AcqFixTrigd`…）、探测器/相机（`InitGeniCam`、`GetCamValues`…）、电源输出（`VoltsOut`、`SetSupps`）、标定文件读取（`FileRead*`）、全局数据 `GlobMegaArr`（含 Image32、信号量）。
- 程序里有若干并行循环（注释里的名字）：`GUI and Tango Event loop`、`Tango Event Loop`、`A1 Acquisition Loop`、`Data Loop`、`Live Loop`、`MonitorLoop`、`CommLoop`。
- **它同时带有两种远程接口，二选一**：
  1. **Tango 设备服务器**（SOLEIL Tango binding for LabVIEW 2015，`tango_vi.llb`）：`_DServerStart.vi`（Executable Name = `MBSAcquisition`，Instance Name = HardwareDefinitions 里的 `*TangoInstance`，现在是 `I12-M`）→ 设备 `i12-m-cx1/ex/mbs`；`_DServerEventHandler` 把客户端请求（`EXEC_CMD`、`READ_ATTR`、`WRITE_ATTR`）交给事件循环，属性 62 个、命令 Start/Stop/StartLD/DetectorOff/Init（`POGO\MBSAcquisition.xmi`）。COOX 就是通过它控制分析器。
  2. **TCP/JSON 服务器**（VI 里叫 "EPICS"）：`ReadTCPParams.vi`（读 `<CALIB>\EPICS\EpicsPar.txt`：Command Socket、Data Socket、Live View Socket、Live View Rate）、`TCP Listen.vi`、`EPICSIn.vi`（解析 JSON：`GET` / `SET` / `ACTION`）、`EPICSOut.vi`（`BuildRespJSONStr` 回复）、`ImageDataToByteString.vi`（图像打包）、`TCPConnHB.vi`（面板上的心跳灯 `EPICSComm/EPICSData/EPICSLive`）。和 `A1Soft\EpicsServer\mbsServer`（MBS 给别的光束线做的 EPICS 版 `GenAcqEpics.vi`，带 Python 测试客户端 `testClient.py`）是同一协议。
- **选择逻辑**（从 block diagram 里的常量和 case 名推出）：`*TangoInstance` 的值为 `"EPICS"` 时走 TCP 服务器，否则启动 Tango 设备服务器。现在操作电脑上是 `*TangoInstance I12-M`，所以只有 Tango 接口。**推测，需测试（D1）。**

### 1.2 TCP 协议（第二步用）

| socket | 默认端口 | 内容 |
|---|---|---|
| Command | 1234 | 每行一个 JSON，`\r\n` 结尾，一问一答：`{"cmd":"GET","id":n,"values":"*"}`（全部 51 个参数）、`{"cmd":"SET","id":n,"values":{"lensMode":"L4Ang0d8"}}`、`{"cmd":"ACTION","id":n,"values":"START"}` |
| Data | 1235 | `ACTION GET_IMAGE` 之后：二进制头（大端 4 字节字，首字 `0x0000F0F0`，含两组 宽/高/长度）+ 图像（4 字节整数）+ live 图像 |
| Live | 1236 | 服务器自己按 Live View Rate 推送的实时帧（本程序只读掉、不用） |

- 参数名（GenAcqTE.vi 里的列表）：`frames numSteps passEnergy lensMode numScans totSteps actScans dithSteps startKe stepSize endKe width centreKe firstEnergy deflX deflY acqMode startX endX startY numSlice endY … EScaleMin/Max/Mult XScale* YScale* state OverRange PEList LMList AcqModeList SlitNo MonitorOn`。
- 动作：`START STARTLD STOP DET_OFF GET_ACQ_STATS GET_IMAGE`。
- 错误码（`mbseaServer-errors.txt`）：5001 未知参数、5004 只读、5006 探测器窗口错误、5007 超限、5008 numSteps 只能在 Swept 改、**5010 采集时不能 SET**（TCP 接口自己有状态保护，Tango 接口没有）。
- `GetState.vi`：RUNNING = 1，STANDBY = 0，MOVING = 2。

### 1.3 COOX 怎么用（第一步要复制的）

- 分析器：COOX 的 Passerelle 序列通过 Tango 写 `i12-m-cx1/ex/mbs` 的设置、发 `Start`。
- **数据上传服务器**：SOLEIL 存储链。RecordingManager（`storage/management/recordingmanager.1`）的 `recordingDevices`（39 个）里**包含 `I12-M-CX1/EX/MBS`**；它触发 TangoRecorder 读这些设备，写 NeXus 文件到 spool（`/nfs/srv5/spool1/tangorecorder/…`），FileTransfer 再搬到 ruche。2026-11-12 监视 COOX 测量时看到：每张 cut 结束后 RecordingManager "Recording devices…" → 一个新 entry（`Phd_0001…`）→ `NewFile`。
- Map（Multi ARPES DeflX）里每一点由 **ScanServer `i12-m-c00/ex/scan.1`** 走：actuator `mbs/deflx`，sensors 9 个（`mbs/escale*`、`xscale*`、`mbs-parser/*`、`mbs/image32`），timebase `i12-m-cx1/ex/mbs`，ScanServer 自己把每点数据交给记录器。

---

## 2. 方案

### 2.1 总体

```
Data_Acquisition.pyw ─ ScanManager ─ ScanContext ─┬─ 分析器：TangoMbsAnalyser（两种模式同一个类）
                                                 │        └─ Gateway（只读开关、两道锁、actions.log）
                                                 │              └─ RoutingBackend
                                                 │                    ├─ i12-m-cx1/ex/mbs → Tango（tango 模式）
                                                 │                    └─ direct/mbs/genacqte → MbsTcpBackend → GenAcqTE.vi TCP（direct 模式）
                                                 ├─ 存储：ServerStorage（RecordingManager→NeXus）| LocalStorage（本机文件）
                                                 └─ 电机、光子能量：一直是 Tango
```

关键设计：**direct 模式下把 TCP 服务器包装成一个"伪 Tango 设备"**（`MbsTcpBackend`，属性名和 Tango 设备一样：LensMode、Frames、DeflX、Image32、State…，命令 Start/Stop）。所以扫描代码、Analyser now 面板、Set 确认框、只读开关、日志、API 全都不用分两套。差别只在两处：设备名路由到哪个后端，数据存到哪里。

### 2.2 第一步：tango 模式（和 COOX 一样）

- 分析器：Tango 设备 `i12-m-cx1/ex/mbs`（和以前一样，GenAcqTE.vi 保持 `*TangoInstance I12-M`）。
- 数据上传服务器（打开 Data storage 页的录制开关后），两种走点方式，`config` 选：
  - **`scanserver.points_by = "python"`（默认）+ `recording.per_point.enabled = true`**：本程序自己走 DeflX / 电机、发 Start；**每张 cut 结束后发 `RecordDefaultList` → 等 RecordingManager 回到 STANDBY → `NewFile`**，即每张 cut 是 NeXus 文件里的一个 entry（和监视到的 COOX hv 扫描相同的结构）。前后仍是 .moml 的顺序：expName/acqName/rootNode → StartRecording … mbsRegion … RecordPostAcqList → EndRecording。
  - **`scanserver.points_by = "scanserver"`**（只对 Map/Cut）：本程序按监视到的 COOX 配置写 ScanServer（actuators / sensors / timebases / trajectories / integrationTimes / runName），发 Start，跟随 pointNumber，期间只读 Image32 给 Data viewer；STOP 发 Abort。NeXus 结构和 COOX Map 完全一样。
- 本机仍保存摘要（`scan_results/*.json` + 分箱 cut `.npz`），完整数据在服务器上。

### 2.3 第二步：direct 模式（不经 Tango 控制 LabVIEW，数据存本机）

- GenAcqTE.vi 用 TCP 接口启动（A1：`*TangoInstance EPICS`，重启 VI）。COOX 此时无法控制分析器。
- 本程序连 127.0.0.1:1234/1235/1236（同一台 antares-pc6）。设置用 SET、开始 `ACTION START`、状态读 `state`/`actScans`、图像 `ACTION GET_IMAGE` 从 Data socket 收。数据头的布局**自动识别**（找 0xF0F0 和满足 长度 = 宽×高×4 的两组三元组；testClient.py 的 36 字节布局和 GenAcqTE 的"消息 id 挪到 marker 后"的布局都能识别），也可在 config 里写死。
- 数据存本机：`local_storage.folder`（默认 `PythonVersion\local_data`）`\<日期>\<scan>_<时间>\`：`scan.json`（参数、模式、区域、状态）、`points.jsonl`（每点位置、区域、axes、文件名）、`cut_00001.npy`（**完整分辨率、整数原值** [angle][energy]）；或 `format: "hdf5"` 一个 `scan.h5`。逐点写入，崩溃最多丢正在测的一点。
- 电机（SPEM、Focus、样品位置）和光子能量仍是 Tango 设备；只有 Map/Cut（DeflX 在分析器里）和 test run 完全不需要 Tango。

### 2.4 界面 / API / MCP

- Data acquisition 主窗口顶部一行显示当前模式和数据去向；如果 A1Soft 的 HardwareDefinitions.txt（能读到时）和模式不一致，变红提示。
- 每个扫描窗口：Start 确认框写明模式和数据去向；direct 模式下控制条显示 "Data on this PC"，Analyser now 显示 TCP 地址、不显示 ATK。
- Data storage 页：direct 模式下录制开关禁用并红字说明。
- HTTP `GET /api/scans/mode`，MCP 工具 `get_acquisition_mode`（只读），`get_status` 多了 `acquisition_mode`；`mcp_server/API.md` 已重新生成。
- **一键只读检查 `Tests_done\Run_Beamline_Check.bat`**（`tools/beamline_check.py`，2026-11-25）：不干扰正在进行的测量——不写、不发命令、**不连 GenAcqTE.vi 的 TCP 服务器**（端口是否监听从本机 netstat 读）、不开窗口、图像只读一次、读取有间隔；然后被动观察 5 分钟。结果是一个文件 `logs\beamline_check\beamline_check_<时间>.zip`，里面有报告 `.log`（开头是 SUMMARY 和 ERRORS）、数据 `.json`、以及**真实读数快照** `_sim_snapshot.json`（界面显示的全部设备和属性约 145 个设备 / 400 个值，加 Analyser 页面全部项和分箱后的分析器图像，读一次约 20 s）。覆盖 D1、R1、R3、R4、T1、T2、T3、T4。
- 快照用于模拟：`python tools/use_snapshot.py <zip>` → `data/sim_snapshot.json`，之后 `--simulate` 显示真实读数（设定值不变，测量值在真实值附近小幅波动：压力 ±3 %、其他 ±0.2 %；束线上读不到的这里也读不到；快照里没有的设备仍按原来的方式模拟）。`python tools/use_snapshot.py --remove` 恢复。测试一律不用快照（`ANTARES_SIM_SNAPSHOT=off`）。
- 更细的探测（没人测量时再用）：`tools/mbs_tcp_probe.py`（会连 TCP 服务器、发 GET，`--image` 发 GET_IMAGE）、`tools/scanserver_probe.py`。

### 2.5 验证情况（本机，无束线）

`tests/test_acquisition_modes.py` 44 项：带一个假的 GenAcqTE TCP 服务器（三 socket、JSON、0xF0F0 数据头、采集时间 = frames × numScans、采集中拒绝 SET）。覆盖：协议解析、两种数据头、伪设备经 Gateway 的读写和两道只读锁、direct 模式完整 Map/Cut（npy 和 hdf5）、SPEM、STOP、服务器不在时的错误信息；tango 模式逐点录制的命令顺序（实跑）、按区域录制的顺序、ScanServer 方式的 dry run；模式切换、A1Soft 检查、窗口提示、API、MCP。其他测试仍全部通过（UI 81、viewer 28、presets 43、catalog 10）。`tests/test_tango_backend.py` 需要 PyTango，这台电脑没装，没跑。

---

## 2b. 2026-11-24 束线检查结果（`Tests_done\Run_Beamline_Check.bat`，COOX 正在跑 Map 时，只读）

报告：`logs\beamline_check\beamline_check_20261124_143659.log`（331 s，0 个错误，没有发送任何东西）。

| 项 | 结果 | 程序因此的改动 |
|---|---|---|
| D1 | `*TangoInstance I12-M`；1234/1235/1236 **没有在监听**（LabVIEW 只听 62444/62468/62474）→ Tango 模式下没有 TCP 服务器，**两个接口不同时存在**。第二步必须改 HardwareDefinitions.txt 并重启 VI；D2–D5 只能在那之后测 | 无（推测得到确认） |
| R1 | 页面上全部项都能读到，除了 `Continue`、`YScaleNane`、`OverRArr`（11-12 也读不到）。原来的报错只显示 "DevFailed["，看不出原因 | 这三项从 Analyser 页面删除（`analyser_readout.NOT_SERVED`）；报错改成显示 Tango 的原因和说明 |
| R4 | 设备 62 个属性，页面上的项都存在，可设置的项都可写 | — |
| T1 | ScanServer 属性全部存在且可写，类型符合（trajectories 是 DevDouble IMAGE，integrationTimes 是 SPECTRUM）；有 Start/Abort/Pause/Resume/Clean。COOX 每点写 integrationTimes = 1.0 | ScanServer 方式改为每点 1.0（`scanserver.scans.map_cut.integration_time_s`） |
| T2 | COOX Map 期间 RecordingManager **每点不做任何动作**（ScanServer 自己记录）。RecordDefaultList / RecordPostAcqList 在日志里不是 "Handle action"，而是 "Recording devices associated with context default / post_acq"，所以监视程序当时没认出来 | 监视程序能认出这两种日志；结论：Map 要和 COOX 完全一样就用 ScanServer 方式 |
| T3 | `I12-M-CX1/EX/MBS` **在** recordingDevices 里（39 个设备） | — |
| T4 | `pointNumber` 在每张 cut 结束的同一秒 +1，scanCompletion 29 % = 14/49 → **pointNumber = 已完成的点数**；下一张 cut 2 s 后开始（actuatorsDelay） | **修正了 ScanServer 方式的差一错误**（原来按 pointNumber − 1 算）；计数增加后先等 MBS 离开 RUNNING 再读图 |
| 时间 | 每张 cut 30–32 s = Frames 100 ms × NoScans 300，点与点间隔 2 s；监视期间 ActScans 每秒稳定 +10，没看到本程序读数造成的减慢 | — |
| 其他 | `i12-m-c04/op/fent_v.1`、`i12-m-c05/op/fent_h.1` 不在 Tango 数据库（11-12 也是），面板已排除，但 **STOP ALL MOTORS 还发给它们** | `config/emergency.json` 改为实际的狭缝电机 `fent_v.1-mt_ec`、`fent_v.1-mt_tx.1`、`fent_h.1-mt_ec`；检查程序新增一步核对所有 STOP / 急停目标 |
| 其他 | 操作电脑 `settings.json` 是 `backend = simulation`：双击 `Data_Acquisition.pyw` 打开的是模拟 | 新增 `Data_Acquisition_Tango_ReadOnly.pyw`（强制真实 Tango + 只读），用来和 LabVIEW 对比 Analyser 页面 |
| 其他 | `mono1/mirrorDeviationAngle` 的单位在设备配置里就是坏的（显示成乱码），同设备 alpha/beta 是正常的 "°" | 显示时把这种坏单位换成 "°"（角度）或 "?"（`tango_access/units.py`）；设备配置本身要由束线人员在 Jive 里改 |
| 快照 | 145 个设备，2 个不应答（上面两个狭缝），快照已装为 `data/sim_snapshot.json` | 模拟只让测量量（压力、电流、温度、电压、功率）小幅波动，设置值（如 Width、First Energy）保持原值；下拉框（如 PASS ENERGY）显示分析器当前值，不再显示列表第一项 |

**用户决定（2026-11-25）：Map/Cut 改用 ScanServer 走点**（`scanserver.scans.map_cut.points_by = "scanserver"`），和 COOX Map 完全一样：本程序写 actuators / sensors / timebases / trajectories / integrationTimes（每点 1.0）/ runName，发 Start，跟随 pointNumber，期间只读 Image32 给 Data viewer；STOP 发 Abort。另外：
- 只在 tango 模式、真实系统上用；direct 模式（MBS 不是 Tango timebase）和模拟（ScanServer 不模拟，日志会说明）里 Map/Cut 仍由本程序走点。
- `recordData` 每次都按 Data storage 页的录制开关写（关 = False），不沿用 COOX 留下的 True。
- Photon Energy、SPEM、Focus 仍由本程序走点，录制时每张 cut 一个 NeXus entry。
- 第一次真跑 = 测试项 T7（先 Dry run 看列出的写入，再用 3 个点的短 Map）。

**还没测的**：R2（页面一直开着时 LabVIEW 会不会变慢）、R3（E vs K 图和 LabVIEW 是否同向）——用 `Data_Acquisition_Tango_ReadOnly.pyw` 打开 Analyser 页面看。D2–D5、T5–T7、D6–D8 需要写入或切换接口，等没人测量时再做。

## 3. 需要你评估 / 在束线上单独测试的清单

按风险从低到高。**T = 第一步（tango），D = 第二步（direct）**。只读项可以随时做，不影响 COOX。

### 只读（不改任何东西）

| # | 测什么 | 怎么测 | 为什么要测 / 影响 |
|---|---|---|---|
| T1 | ScanServer 可写属性的名字和类型（`actuators`、`sensors`、`timebases`、`trajectories` 是不是二维、`integrationTimes`、`runName`、`actuatorsDelay`、`recordData`），命令 `Start` / `Abort` 是否存在 | `Tests_done\Run_Beamline_Check.bat` | `points_by = scanserver` 按 SOLEIL ScanServer 文档写，没在 scan.1 上读过；不对就改 `scanserver.attributes` |
| T2 | COOX 每张 cut 之后让 RecordingManager 记录的是哪个命令（`RecordDefaultList`？其他 Record… 命令？还是 ScanServer 触发） | COOX 跑 Photon Energy 扫描时运行 probe（看 log 末尾 "Handle action …"），或 `Run_Acquisition_Monitor.bat` | 决定 `recording.per_point.command`；用错会多一个空 entry 或不记录图像 |
| T3 | `recordingDevices` 里的 `I12-M-CX1/EX/MBS` 记录的是哪些属性（`@mbsdata` 配置里有没有 Image32） | probe 列出设备；在 COOX 的 Data Storage 窗口或 NeXus 文件里看一个 `Phd_000N` entry 的内容 | per-point 方式能否把 cut 写进 NeXus 的前提 |
| T4 | ScanServer 运行时 `pointNumber` 的含义（当前点从 1 还是 0 开始，结束时等于点数还是点数+1） | COOX 跑短 Map 时用 monitor 看 `pointNumber` 变化 | `scanserver.py` 用"运行中已完成 = pointNumber − 1"，差一会让 Data viewer 的点错位（NeXus 数据不受影响） |
| D1 | **GenAcqTE.vi 是否由 `*TangoInstance EPICS` 切到 TCP 接口**；Tango 模式下 1234 端口是否也开着（两个接口能否同时存在） | `Tests_done\Run_Beamline_Check.bat`（只看本机 netstat，不连接）；D2–D5 等没人测量时用 `tools/mbs_tcp_probe.py` | 这是第二步的入口。**如果 Tango 模式下端口已经开着，第二步不需要改 A1Soft 文件、也不需要重启 VI**（那时 COOX 和本程序可同时连，需要另定规则谁能写） |
| D2 | JSON 命令的键是 `"cmd"`（testClient.py）还是 `"command"`（VI 注释）；回复的格式 | D1 之后 probe 的 GET \*（失败时加 `--key command`） | 改 `direct.command_key`；回复解析已做成多种格式都接受 |
| D3 | `state` 参数的值（0/1/2 还是文字）；START 后多久变 RUNNING；NoScans 次结束后是否自动回 STANDBY（和 Tango 一样） | probe 的 GET \* 看 `state`；D6 的短采集 | `direct.state_values`；采集结束判断依赖它 |
| D4 | Data socket 的头布局；图像行列（height = slices、width = 能量步？）；像素类型（无符号 32 位？） | probe `--image`（GET_IMAGE 只复制当前图，不启动采集） | 自动识别失败时把打印出的布局写进 `direct.data_header`；行列反了要转置 |
| D5 | Live socket 是否必须连接；不读它会不会堵住 VI | probe 时看 VI 是否正常；可设 `use_live_socket: false` 再试 | 默认连接并在后台丢弃 |

### 写入 / 采集（按 2.4 节"打开写入"的步骤，先短后长）

| # | 测什么 | 怎么测 | 备注 |
|---|---|---|---|
| T5 | tango 模式 test run（不录制）：写设置、Start、Image32、Data viewer | Map/Cut 窗口的 "Start test"，Frames 小、NoScans 1 | 和以前计划的"MBS 第一次由本程序采集"相同 |
| T6 | tango 模式逐点录制：一个 3 点的 DeflX cut，录制开关打开 | 看 NeXus 文件里是否 3 个 entry、每个有 cut；RecordingManager 日志 | 依赖 T2、T3 |
| T7 | （可选）ScanServer 方式：同样 3 点，`points_by = scanserver` | 先 Dry run 看列出的写入，再真跑；和 COOX 同样参数的 NeXus 文件对比 | 依赖 T1、T4；不需要的话可以一直用 python 方式 |
| D6 | direct 模式第一次：SET 一个无害参数（numScans）、START 一次短 Fixed 采集、GET_IMAGE | 改 A1 文件 + 重启 VI（若 D1 需要），`acquisition_mode = direct`，test run | 看 actions.log、`local_data` 里的文件 |
| D7 | direct 模式 Map/Cut 3 点、SPEM 2×2 | 正常扫描 | 本机文件能否被你们的分析程序读（npy 还是 hdf5 更合适？） |
| D8 | 模式切回：A1 改回 `I12-M`、重启 VI、COOX 能否正常控制 | COOX 跑一次 test | 保证第二步测试后不影响用户 |

### Analyser 页面的读取测试（2026-11-25 新增，只读）

| # | 测什么 | 怎么测 |
|---|---|---|
| R1 | Analyser 页面每个读数和 GenAcqTE.vi 前面板一致（名字、数值、单位、精度） | COOX 正常运行时，Data acquisition → Analyser，按 "Save readings"，同时截 LabVIEW 前面板，逐项对比（`logs\analyser_readings\analyser_<时间>.txt`） |
| R2 | 页面打开时 GenAcqTE.vi 是否变慢（页面每秒读约 60 个属性 + 1 张图，都经过 VI 的 Tango 事件循环） | 页面开着时看 LabVIEW 是否卡顿、COOX 的 MBS 读数是否延迟；有问题就把 `analyser_page.image_period_s` 调大或关掉 Live |
| R3 | E vs K 图的方向和坐标：横轴角度（LScale = XScale*）、纵轴能量（EScale*），和 LabVIEW 的图是否同向 | 和 LabVIEW 的图并排看；反了告诉我改 |
| R4 | `AddFMS`、`CKE`、`NoESteps`、`SpinOffs`、`VoltStep`、`U485OPEN`、`Continue` 等前面板上没有直接对应的值是否有意义；前面板上有但页面没有的项 | 对比时记下来，改 `analyser_page.sections` |

---

## 4. Analyser 页面（2026-11-25）

- Data acquisition 主窗口第一张卡片 **Analyser (GenAcqTE.vi)**，单独窗口（`ui/analyser_page.py`），**只开一个**：再次点卡片或扫描窗口里的 "Open the Analyser page" 都调出已开的那个（最小化的也会恢复）。按 GenAcqTE.vi 前面板的分组：Acquisition（State、Act. scans、Tot. steps、AddFMS、OverRange + Start / Stop / Start LD / Detector off + 进度条）、Region parameters（RegionParam：AcqMode、Lens Mode、PASS ENERGY、Start/Center/End K.E.、Step Size、Width、No Steps、Frames、No Scans、First Energy）、Deflectors（DeflX、DeflY、SpinOffs）、Detector window（StartX、EndX、StartY、EndY、NoSlices）、Detector parameters（DetectorPar：Discr、ADCMask、PCntType、PcMask、SoftBinX/Y、ADCOffset、ADC MODE、RadCorr、PcntON、MaxCount、GlobParam、Continue）、Scales（EScale*、LScale = XScale*、YScale*）、Lists（LMList、PEList、OverRArr）。名字用前面板的写法，Tango 名在 tooltip。
- 数值**完整显示**（最多 10 位有效数字，不用 Tango 的显示格式），方便和 LabVIEW 逐位对比。
- 可改的项：Region parameters、Deflectors、Detector window（AcqMode / Lens Mode / PASS ENERGY 是下拉框，Lens Mode / PE 的列表来自 LMList / PEList）；DetectorPar、Scales 只显示（在 GenAcqTE.vi 里改；要放开改 config 的 `settable`）。每次 Set、每个命令都确认，只读模式全部拒绝；**本程序的扫描在运行时，这个页面除 Stop 外什么都不发**。
- 右边 **E vs K 图**：Image32，纵轴能量（EScaleMin + i × EScaleMult），横轴角度（XScaleMin + j × XScaleMult），窗口打开且 Live 勾选时约每秒读一次（只读，在后台线程），色标同 Data viewer（Min% / Max% / Gamma / Clip，颜色表）。
- **Save readings**：把页面上显示的全部数值写成 `logs\analyser_readings\analyser_<时间>.txt` / `.json`，图像存 `_image.npy`。
- 四个扫描窗口里原来的 "Analyser now" 面板改成一行只读读数 + "Open the Analyser page" 按钮；Deflector / Detector 的 Set 移到 Analyser 页面。扫描自己的能量区域表（"Analyser Setting"）留在扫描窗口：那是每个扫描要发送的参数，不是分析器的当前状态。
- direct 模式同样可用（伪设备）；TCP 接口里没有的项（AddFMS、CKE、ADC MODE…）显示为不可读并在 tooltip 里说明。
- API `GET /api/analyser?image=1`、MCP `read_analyser`（只读）：同样的分组和数值，加图像摘要（形状、坐标、总计数、EDC）。

### 需要你决定的

1. 第一步默认用哪种走点：python + 逐点录制（现在的默认）还是 ScanServer（和 COOX 的 NeXus 结构完全一样，但要先过 T1、T4）。
2. 本机数据格式：npy 文件夹（只需 numpy）还是 hdf5（一个文件，本机已有 h5py，操作电脑上没确认）；保存路径 `local_storage.folder`。
3. 如果 D1 发现两个接口可以同时开：direct 模式下是否允许 COOX 同时连着（建议不允许同时写）。
4. 修改 `HardwareDefinitions.txt` 由人手做（本程序只读不写），还是要一个带确认的切换按钮。
