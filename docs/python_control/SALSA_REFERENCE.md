# Salsa (COOX scan configurations) - what Data acquisition can take from them

Salsa is the SOLEIL scan client used with COOX (ScanServer `i12-m-c00/ex/scan.1`). The owner copied its
configuration folder from the server into the Test-data repository (2026-12-16): 142 `.salsa` scan configurations,
2 `.bad` copies, `Configuration.dat` / `Default.dat` / `Scan.dat` (Java-serialised window layouts), `deviceconfig.xml`,
`uiconfig.xml` (the Salsa window settings, with the names of the scans of its database tree and of every attribute it
plotted) and 10 `historic.log` files (every scan started from 2026-11-14 to 2026-12-16: 822 starts).

This file keeps (1) the check of the Tango sources read by Data acquisition against what Salsa used, (2) the Salsa
features and scans that could be added later, (3) what is of no use. Nothing here changes the program.

How it was read: the `.salsa` files are XStream XML; the second dimension of a 2D scan is often an XStream
`reference` to a copy kept in a listener list, so it has to be resolved, not read in place. Ranges written below are
the ones saved in the files (many are templates copied from file to file: 20 -> 21 in 20 steps, 40.05 -> 40.5 in 45).

## 1. The Tango sources of Data acquisition, checked against Salsa

"Salsa" = used in a `.salsa` file, "history" = in `historic.log`, "ui" = plotted in Salsa (`uiconfig.xml`).
Tango attribute names are not case sensitive (`pi/x` = `pi/X`).

| Data acquisition (config/acquisition.json) | Tango source | Seen in Salsa |
|---|---|---|
| S-N, S-Z, S-T, S-Rn | `i12-m-cx1/ex/sample-mt_sn` / `_sz` / `_st` / `_srn` `/position` | Salsa (S-Z, S-T also history) |
| S-Rz | `i12-m-cx1/ex/sample-mt_srz/position` | ui |
| PI X, PI Y, PI Z | `i12-m-cx1/ex/pi/X`, `/Y`, `/Z` | Salsa, history, ui |
| ZP X, ZP Z, ZP S | `i12-m-cx1/op/zp-mt_zx` / `_zz` / `_zs` `/position` | Salsa (ZP X, ZP S also history) |
| OSA X, OSA Z, OSA S | `i12-m-cx1/op/osa-mt_ox` / `_oz` / `_os` `/position` | Salsa |
| Pinhole S, X, Z | `i12-m-cx1/op/pin-mt_ps` / `_px` / `_pz` `/position` | ui (S), Salsa (X, Z) |
| M1A | `i12-m-c02/op/mir1-mt_rz.2/position` | Salsa, history (ScanM1A_MotorStep), ui |
| M1 (A+B+C) | `i12-m-c02/op/mir1-mt_rz.1/position` | Salsa, ui |
| Mono energy | `i12-m-c04/op/mono1/energy` | Salsa, ui |
| Exit slit aperture | `i12-m-c04/op/mono1/exitSlitAperture` | ui |
| Grating Tx, V slit position | `i12-m-c04/op/mono1-mt_tx.1`, `fent_v.1-mt_tx.1` `/position` | ui |
| Wolter Rz | `i12-m-c08/op/wolt-mt_rz.1/position` | ui |
| Photon energy (hv) | `i12-m-c00/ex/beamlineenergy/energy` | Salsa, ui |
| Diode "C05" | `i12-m-c08/dt/dtc_diode.1/value` | Salsa (`M1_Scan_HU256_C05` uses this device: the C05 diode is read on the C08 card, as configured) |
| Diode CX0 | `i12-m-cx0/dt/dtc_diode.1/value` | Salsa, ui |
| Analyser image | `i12-m-cx1/ex/mbs/Image32` | ui |
| Analyser energy axis | `mbs/EScaleMin`, `EScaleMult` | ui (Salsa also plotted `EScaleMax` and `i12-m-cx1/ex/mbs-parser/escale`) |
| Analyser angle axis | `mbs/XScaleMin`, `XScaleMult` | ui (also `XScaleMax`, `mbs-parser/xscale`) |
| Analyser slices / first Y | `mbs/NoSlices`, `StartY` | ui |
| DeflX (Map/Cut) | `i12-m-cx1/ex/mbs/DeflX` | history (LineScan_FS_MBS_DeflX, 132 starts) |
| MCP image (SigRay vs MCP) | `i12-m-cx0/dt/vg.1-lima/image` | ui |
| ScanServer / RecordingManager | `i12-m-c00/ex/scan.1`, `storage/management/recordingmanager.1` | `deviceconfig.xml` |

Not seen in Salsa (no evidence either way; their names come from the COOX screens): CAP S / X / RZ / RX
(`cap-mt-ts`, `cap-mt-tx`, `cap-mt-rz`, `cap_rx`), V slit gap, H slit gap, Grating Rx, Mirror Rx, Exit slit position,
M3Z / M4Z (`wolt-mt_tz.1` / `.2` `/position`; Salsa plotted `wolt-mt_tz.1/value`, an attribute name to check on the
server). Salsa has capillary scans (`root.GS.Microscopy.Cap.2D_MBS_PIX_vs_Cap_S`, ...) but only their names were copied.

Conclusion: every source that both Salsa and Data acquisition read has the same device and attribute: the values
and images come from the same place. The analyser energy / angle axes are computed here as `min + i x mult`, the
read-backs Salsa plotted; Salsa also had the device `i12-m-cx1/ex/mbs-parser` (`escale`, `xscale`) which gives the
axes ready-made and could serve as a cross-check.

### The scans used in the last month (historic.log, 2026-11-14 to 2026-12-16) and their Data acquisition scan

| Salsa scan (starts) | Data acquisition | Usual range |
|---|---|---|
| Scan2D_MBS_vs_PIX_PIY (363) | SPEM | PI X, PI Y 0 -> 300 step 10; fine scans step 1 |
| Analyser1D (151) | Analyser test run (Salsa stepped MAO channel 4 0 -> 1 as a dummy actuator) | |
| LineScan_FS_MBS_DeflX (132) | Map/Cut, DeflX from = to (one cut) | DeflX 0, 0.2, 0.4 ... |
| 2D_MBS_PIY_vs_ZP_S (63), 2D_MBS_PIX_vs_ZP_S (51) | Focus Scan (ZP) | ZP S about 53.5 - 54.3, step 0.01 - 0.02 |
| Scan2D_MBS_vs_SZ_ST (41) | SPEM rough image / Motor scan 2D | step 0.05 - 0.2 |
| ScanM1A_MotorStep (18) | Beamline Alignment | M1A -1000 -> 0 step 20 |
| LS_MBS_ZP_S, LS_MBS_ZP_X (3) | Motor scan 1D | |

These MBS scans are in the Salsa database tree (`root.GS...`), not among the copied `.salsa` files (an older
generation, Scienta / HEASON / XIA). Export them from Salsa if their exact settings are needed.

## 2. Worth keeping for later (not in Data acquisition today)

1. **A motor x a Tango attribute (diode, Io, counter).** The Motor scan records the analyser only.
   - `StenopeDiode/StenopeX_Diode`, `StenopeY_Diode`, `StenopeXY_Diode`: C03 pinhole `i12-m-c03/dt/stp.1-mt_tx.1` /
     `mt_tz.1` (49500 -> 69500, 25000 -> 55000) vs Io `i12-m-cx1/dt/dtc.1/value`. These two motors are not in
     `config/acquisition.json`.
   - `PinholeDiode/NewScan`, `Microscopy/TEST_Scan`, `Microscopy/Scan2D_XIA_vs_PinholeX_PinholeY`: Pinhole PZ / PX
     (1D, 2D) vs a diode.
   - `TEST/DiodeCX0_vs_MTDiode` (`i12-m-cx0/dt/xbpm_diode.1-mt_ts.1`), `ScanSlitV/tmotordetectorC5`
     (`i12-m-c05/dt/diode.1-mt_tz.1`): a diode's own motor vs its signal.
   - `ScanSlitV/M1_ScanMotor`: M1A vs Io and both diodes (Beamline Alignment covers it).
   Beamline Alignment and SigRay vs MCP already read Tango attributes per point (`sensor="attributes"`), so a
   "detector = Tango attributes" choice on the Motor scan would reuse that.
2. **Mono x undulator maps** (data for the photon-energy calibrations that hv scans wait for):
   `ScanSlitV/Scan2DMonoHU60` (mono energy 90 -> 1000 eV x HU60 gap 15.5 -> 70, CX0 diode),
   `Scan2DMonoHU256_BZP`, `Scan2DMonoHU256_BX1` (mono 10 -> 200 eV x HU256 currents BZP / BX1),
   `TEST/Scienta/ImageHU256HU60` (HU60 gap vs the C01 camera image `i12-m-c01/dt/vg.1/Image`).
3. **Gas cell** (mono energy calibration): `Gas_Chamber/ScanGas` (mono energy 90.85 -> 91.6, counter
   `i12-m-c00/ca/cpt.1/counter1`, a PRE_STEP hook running the command `i12-m-c00/ca/cpt.1/Start`, the only hook with
   content in all the files), `ScanGas_MonoTX` (+ `mono1/relativeGratingPosition`), `ScanGas_Mono_c`
   (+ `mono1/realConstraint`, cff).
4. **Salsa features not in Data acquisition:** several actuators moved together in one dimension (ScanGas: mono
   energy, beamline energy, HU60 gap, HU256 BZP, kept switched off); several ranges per dimension; on-the-fly
   (continuous) scans (3 TEST files); relative ranges (`TEST/scan/ScientaSweeps`); pre / post step hooks. The
   post-scan behaviour is NOOP everywhere.
5. **XIA fluorescence detector** `i12-m-cx1/dt/dtc-mca_xmap.1` (`roi00_01..04`, `channel00`, `eventsInRun00`;
   files named `_Bruker`, about 40 Microscopy files): not in Data acquisition. Only if the detector is still used.
6. **MCP (for SigRay vs MCP).** No SigRay or MCP scan configuration was copied; `uiconfig.xml` gives their names and
   the attributes Salsa plotted:
   - `i12-m-cx0/dt/vg.1-lima-roicounters` (`sum0`, `sum1`, `average0`, `average1`, `std1`): the Lima ROI counters
     of the CX0 camera, the sum in a ROI computed by the camera server.
   - `i12-m-cx0/dt/mcpparser/mcptotal`: an MCP parser device, the total MCP intensity.
   SigRay vs MCP reads the whole image and sums it (or a ROI) itself; either attribute could be offered as the
   per-point value (check first, read only, that the devices run and what ROI 0 covers).
   Scan names in the Salsa tree: `root.tests.KnifeMCP_PIXZ` (also in `root.` and `root.tests.MCP.`),
   `KnifeMCP_PIXY`, `KnifeMCP_MonoES_PIY`, `root.tests.MCP.MCP` (M1A vs MCP), `MCP_Pinhole`, `MCP_Pinhole2D`,
   `MCP2D`, `CameraMCP_BeamlineEnergy` (`_HU60`, `_HU256`), `CameraMCP_OSAZ`, `CameraMCP_M4Z`,
   `CameraMCP_RZWolter`, `CameraMCP_1D`. Export `root.tests.MCP` and the `KnifeMCP_*` scans from Salsa to compare
   ranges, exposure and sensor with SigRay vs MCP.

## 3. Of no use

- Every Scienta / HEASON configuration (the old analyser; HEASON support was removed, owner 2026-12-16): their axis
  pairs are covered by SPEM, Focus Scan and the Motor scan.
- Empty configurations (no actuator): `TEST/Scienta/NewScan`, `NewScan(1)`, `NewScan(2)`, `New 2D Scan`,
  `TEST/scan/NewScan`, `TEST/Scienta_sweeps`, `Microscopy/GS/Image/New 2D Scan`, `Microscopy/Imaging/NewScan`,
  `Microscopy/Imaging/LineScan_Sample_PI_Y`, `Microscopy/LineScan_Scienta_XIA_PI_X`, `ScanSlitV/ScanSlitsV`,
  `TESTScan`, `M1_Scan_HU60_C05`, `M1_Scan_HU60_Cx0`; `M1_Scan_HU256_C05` / `_CX0` have every sensor off.
- Tests: the `TEST/` scans on `i12-m-cx1/ex/spt_ec.1-mt_rs.1` / `mt_rz.1` (not in the configuration), the
  interferometer, pressure, machine current and `lds1000` scans.
- The `.bad` copies, the `.dat` window layouts, the Salsa window settings.
