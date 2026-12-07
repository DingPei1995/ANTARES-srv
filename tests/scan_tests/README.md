# tests/scan_tests/: scan tests on the beamline, one double-click each

| File | Opens |
|---|---|
| `Test_SPEM.sh` | SPEM |
| `Test_Focus_scan.sh` | Focus Scan |
| `Test_Map_Cut.sh` | Map/Cut Scan |
| `Test_Photon_energy.sh` | Photon Energy Scan |
| `Test_Scan_sequence.sh` | Scan sequence (combine scans) |
| `Test_Motor_scan.sh` | Motor scan (staff) |
| `Test_SigRay_MCP.sh` | SigRay vs MCP (staff) |
| `Test_Resources.sh` | (measures only) where the data work is done and what it costs srv11: memory and CPU, the hosts of the data devices (where the data recorder ran), the writing speed to srv5 (NFS) and to /tmp, the cost of the NeXus writing, can srv5 run programs (ssh); report `reports/resources_<server>_<time>.txt` |
| `Test_srv5_environment.sh` | (read only) can a program of ours run on srv5? The data recorder there (host, kind of server, its Starter, every server of that host) and srv5 through ssh with a key (system, memory, disks, Python / Java / Tango / h5py, the recorder's process, write rights) and its load (every device server there with its ping time; load, CPU, I/O
wait, swap, top processes, Java / Tango total, disks, NFS); nothing installed or started; report `reports/srv5_environment_<server>_<time>.txt` |
| `Test_Ruche_access.sh` | can srv11 / srv12 write the data directly to Ruche, and could a user's login open his project folder? NFS mounts (sec=sys or krb5), roots and project folders (owner, group, rights), the data storage's project (Tango, read only), identity services (LDAP, sssd, Kerberos), optionally one user's login (password in a window, never written). Only change: a probe folder + 4 MB file in the current Ruche project and in antares-soleil/com-antares, removed at once; report `reports/ruche_access_<server>_<time>.txt` |
| `Test_Data_connection.sh` | (after the scan tests; read only) the data connection: which project Data acquisition is connected to, what is still on srv5 (files not yet moved to Ruche, the file list, requests and fetched copies of the ARPES viewers), the newest com-antares files on Ruche checked, the scan lock; report `reports/data_connection_<server>_<time>.txt`. (Replaces Test_Data_sync.sh, the old srv5 -> Ruche copy, no longer used on the servers.) |

Each one (`tools/lib/scan_test.sh <window>`):

1. asks the setup: *Test: no beam, no ZP / capillary* (preselected), *Beam, ZP and capillary parked*, or *Normal*;
2. opens the Data acquisition program (on Tango; read or write as the access switch says: real scans need WRITE)
   with that window. Close any Data acquisition program that is already open first;
3. **connect the data first** (Data storage > Data connection: project `com-antares` for tests, no password, or a
   proposal number with its password; a sample folder): until then the scan windows are locked, and the window of
   the test opens by itself once connected. Then set the parameters and run the scan(s), as many as you want; each
   real scan writes one NeXus file, point by point (a scan stopped or cut keeps the points measured): com-antares
   straight into `/nfs/ruche-antares/antares-soleil/com-antares/<sample folder>`; a proposal in a srv5 staging
   folder, checked, then moved to `antares-users/<proposal>/<sample folder>`;
4. when you **close the Data acquisition program**, the report is written:
   `reports/scan_test_<window>_<server>_<time>.txt` with the setup, every line of every scan, the NeXus files of
   the test checked (state, points, data shapes, size) and the errors logged; a last box asks what was seen.

Every scan test also records srv11's load every 5 s (memory of Data acquisition and of the Data viewer, memory
available, load) in its report.

The files open in ARPES viewer (its ANTARES loader), which starts in the spool folder of the beamtime.

Upload the report to GitHub (ANTARES-srv, folder `reports/`) and tell Claude.

中文：双击对应的 Test_*.sh，选择 setup，在打开的窗口里设置参数并运行扫描，结束后关闭 Data acquisition；
每个扫描在 test_data/ 生成一个 .nxs 文件（中途中断也保留已测的点），报告在 reports/。
