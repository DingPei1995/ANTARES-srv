# Data acquisition: the two acquisition modes, the LabVIEW program, the tests still to do

Brought up to date on 2026-12-02 (first written in Chinese on 2026-11-24, `ACQUISITION_MODES_CN.md`, replaced by this
file). Code: `acquisition/modes.py`, `mbs_tcp.py`, `storage.py`, `nexus_file.py`, `ruche_link.py`, `scanserver.py`,
`tango_access/backend_route.py`; settings: `config/acquisition.json`.

Switch: `"acquisition_mode": "tango"` (step 1, in use) or `"direct"` (step 2, not tried yet) in
`config/acquisition.json`, then restart Data acquisition (and GenAcqTE.vi, see 1.1).

## 1. The analyser's LabVIEW program (read from the VI files, without LabVIEW)

Read from the RSRC resources of `GenAcqTE.vi` (sub-VI table, block diagram heap, front panel data) and the
`EpicsServer` folder of A1Soft: **names and comments, not the wiring seen in LabVIEW.**

### 1.1 GenAcqTE.vi

- The main VI of A1Soft (MBS): about 120 sub-VIs (acquisition loops `AcqFixCnt`, `AcqSwept`, `AcqDither`,
  `AcqFixTrigd`; camera `InitGeniCam`, `GetCamValues`; supplies `VoltsOut`, `SetSupps`; calibration `FileRead*`;
  global data `GlobMegaArr` with Image32). Parallel loops: GUI and Tango Event loop, Tango Event Loop, A1 Acquisition
  Loop, Data Loop, Live Loop, MonitorLoop, CommLoop.
- **Two remote interfaces, one at a time:**
  1. **Tango device server** (SOLEIL Tango binding for LabVIEW 2015): executable `MBSAcquisition`, instance
     `*TangoInstance` of HardwareDefinitions.txt (`I12-M`) -> device `i12-m-cx1/ex/mbs` (62 attributes; commands
     Start / Stop / StartLD / DetectorOff / Init). COOX and this program (tango mode) use it.
  2. **TCP / JSON server** (called "EPICS" in the VI): `ReadTCPParams.vi` (`<CALIB>\EPICS\EpicsPar.txt`),
     `TCP Listen.vi`, `EPICSIn.vi` (GET / SET / ACTION), `EPICSOut.vi`, `ImageDataToByteString.vi`, heartbeat lights.
     The same protocol as MBS's `GenAcqEpics.vi` (with its `testClient.py`).
- Choice: `*TangoInstance` = `EPICS` starts the TCP server, anything else the Tango server. **Confirmed (D1,
  2026-11-24): with `I12-M` the TCP ports are not listening**; the direct mode needs HardwareDefinitions.txt changed
  and the VI restarted (COOX then cannot drive the analyser).

### 1.2 TCP protocol (direct mode)

| Socket | Port | Content |
|---|---|---|
| Command | 1234 | One JSON per line (`\r\n`), question / answer: `{"cmd":"GET","id":n,"values":"*"}` (all 51 parameters), `{"cmd":"SET","id":n,"values":{"lensMode":"L4Ang0d8"}}`, `{"cmd":"ACTION","id":n,"values":"START"}` |
| Data | 1235 | After `ACTION GET_IMAGE`: binary header (big-endian 4-byte words, first `0x0000F0F0`, two width / height / length groups) + image (4-byte integers) + live image |
| Live | 1236 | Live frames pushed by the server (read and dropped) |

- Actions: START STARTLD STOP DET_OFF GET_ACQ_STATS GET_IMAGE. States (GetState.vi): STANDBY 0, RUNNING 1, MOVING 2.
- Errors (`mbseaServer-errors.txt`): 5001 unknown parameter, 5004 read only, 5006 detector window, 5007 out of range,
  5008 numSteps only in Swept, **5010 no SET during an acquisition** (the TCP interface protects itself; Tango does not).

## 2. How the program uses them

```
Data acquisition - ScanManager - ScanContext -+- analyser: TangoMbsAnalyser (one class for both modes)
                                              |     Gateway (read-only switch, locks, actions log) - RoutingBackend
                                              |        i12-m-cx1/ex/mbs      -> Tango          (tango mode)
                                              |        direct/mbs/genacqte   -> MbsTcpBackend  (direct mode)
                                              +- data: NeXus file into the data connection (tango) | LocalStorage (direct)
                                              +- motors, photon energy: always Tango
```

In the direct mode the TCP server is wrapped as a **pseudo Tango device** (`MbsTcpBackend`, the same attribute and
command names), so the scans, the Analyser page, the confirmations, the read-only switch, the logs and the API are
the same in both modes; only the routing of the device and the place of the data differ.

### 2.1 tango mode (in use)

- The analyser through `i12-m-cx1/ex/mbs`, as COOX.
- **Points stepped by this program** (`scanserver.points_by = "python"`, also for Map/Cut; owner, 2026-12-01:
  independent of the COOX chain). The ScanServer way (`"scanserver"`, as COOX Map, chosen on 2026-11-25) stays in the
  code, never verified on the beamline.
- **Data: one NeXus file per scan written by this program** (`acquisition/nexus_file.py`, one entry per cut) into the
  folder of the data connection (`acquisition/ruche_link.py`: the proposal's project folder on Ruche, or
  com-antares). The SOLEIL RecordingManager / TangoRecorder chain is **not used since 2026-12-01**; it is only shown,
  read only, on the Data storage page ("Show the SOLEIL data recorder of COOX").
- First real scans: srv12, 2026-12-01 (SPEM, Map/Cut, Focus; HANDOFF.md).

### 2.2 direct mode (step 2, not tried)

- GenAcqTE.vi with its TCP server (`*TangoInstance EPICS`, VI restarted); this program connects to 1234 / 1235 / 1236
  on the analyser PC. SET for the settings, `ACTION START`, `state` / `actScans`, `ACTION GET_IMAGE` on the Data
  socket; the header layout is recognised automatically (or set in `direct.data_header`).
- Data on that PC: `local_storage.folder` (relative = inside `programs/python_control`)
  `/<date>/<scan>_<time>/`: `scan.json`, `points.jsonl`, `cut_00001.npy` (full resolution, raw integers
  [angle][energy]); or `format: "hdf5"`, one `scan.h5`. Written point by point.
- Motors and photon energy stay Tango devices; only Map/Cut (DeflX is in the analyser) needs no Tango.

### 2.3 Windows, API, checks

- Data acquisition shows the mode and where the data go; a red warning when A1Soft's HardwareDefinitions.txt (when
  readable) does not match the mode. Every Start box names the mode and the place of the data.
- **Analyser page** (`ui/analyser_page.py`, card "Analyser (GenAcqTE.vi)", one window): the groups of the VI's front
  panel, values in full (up to 10 significant digits), Region / Deflectors / Detector window settable with a
  confirmation, nothing sent but Stop while a scan runs; E vs K image (Image32, energy vertical, angle horizontal;
  right-click: the integrated EDC and back); *Save readings*. API `GET /api/analyser?image=1`, MCP `read_analyser`; `GET /api/scans/mode`,
  `get_acquisition_mode`.
- **One-click read-only check** on the analyser PC: `Tests_done\Run_Beamline_Check.bat` (`tools/beamline_check.py`):
  writes nothing, does not connect to the TCP server, reads slowly, then watches 5 minutes; a zip with the report,
  the data and a snapshot of the real readings (`tools/use_snapshot.py <zip>` -> `data/sim_snapshot.json`, used by
  the simulation; tests never use it).
- Deeper probes (when nobody measures): `tools/mbs_tcp_probe.py` (TCP GET, `--image`), `tools/scanserver_probe.py`.
- Tests without the beamline: `tests/test_acquisition_modes.py` (a fake GenAcqTE TCP server: protocol, both
  headers, the pseudo device through the Gateway, direct-mode Map/Cut / SPEM / STOP, the ScanServer way as a dry run).

## 3. Results of the read-only check of 2026-11-24 (COOX running a Map)

| Item | Result | Change made |
|---|---|---|
| D1 | `*TangoInstance I12-M`; 1234-1236 not listening: the two interfaces never run together | none (confirmed) |
| R1 | Every item of the Analyser page reads, except `Continue`, `YScaleNane`, `OverRArr` | these three removed (`analyser_readout.NOT_SERVED`); Tango errors show their reason |
| R4 | 62 attributes; every settable item writable | - |
| T1-T4 | ScanServer attributes as expected; COOX's RecordingManager does nothing per point during a Map; `pointNumber` = points done | used by the ScanServer way (kept, not in use) |
| Timing | a cut 30-32 s = Frames 100 ms x NoScans 300; 2 s between points; no slowing seen from our reads | - |
| Slits | `fent_v.1`, `fent_h.1` not in the Tango database, but STOP ALL still went to them | `config/emergency.json` uses the real slit motors |
| Units | `mono1/mirrorDeviationAngle` has a broken unit in its device configuration | shown as deg (`tango_access/units.py`); to fix in Jive |

## 4. Still to test on the beamline

Read only (any time, COOX not disturbed):

| # | What | How |
|---|---|---|
| R2 | Does GenAcqTE.vi slow down while the Analyser page is open (about 60 attributes + 1 image per second)? | page open, watch LabVIEW; if so raise `analyser_page.image_period_s` or untick Live |
| R3 | E vs K image: same orientation and scales as LabVIEW? | side by side with LabVIEW |

Direct mode (needs HardwareDefinitions.txt changed and the VI restarted, when nobody measures):

| # | What | How |
|---|---|---|
| D2 | JSON key `"cmd"` (testClient.py) or `"command"` (VI comment); reply format | probe GET * (`--key command` if refused) -> `direct.command_key` |
| D3 | Values of `state`; time to RUNNING after START; back to STANDBY by itself | probe; D6 -> `direct.state_values` |
| D4 | Data socket header; image rows / columns; pixel type | probe `--image` -> `direct.data_header` |
| D5 | Must the Live socket be read? | probe; `use_live_socket: false` |
| D6 | First direct acquisition: SET numScans, START a short Fixed acquisition, GET_IMAGE | test run; check the actions log and `local_data` |
| D7 | Direct Map/Cut 3 points, SPEM 2 x 2 | normal scans; npy or hdf5 for your analysis programs? |
| D8 | Back to Tango: `I12-M`, restart the VI, COOX drives the analyser again | a COOX test |

Owner to decide (direct mode): the format of the local data (npy folder or hdf5) and its folder; whether
HardwareDefinitions.txt is changed by hand or by a button with a confirmation.
