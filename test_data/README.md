# test_data/: NeXus files of the scans (server tests)

Every real scan of Python Control's Data acquisition writes ONE NeXus file here (`<YYYYmmdd_HHMMSS>_<scan>.nxs`,
HDF5) in the ANTARES (COOX) layout that ARPES viewer reads (`scan_data/data_NN`, `actuator_N_1`,
`scan_config/trajectory`, one `Phd_NNNN` entry per photon energy), point by point: the file is opened, one point
written and closed again at every point, so a scan stopped, failed or cut by a crash keeps every point measured
(file attribute `state`: finished, stopped, failed, or running when the program could not close it). Layout:
`programs/python_control/acquisition/nexus_file.py`.

After every scan the closed files are copied, checksum-checked, to the data storage's spool
`/nfs/srv5/spool1/tangorecorder/<project>/python_control/` (project read from the RecordingManager;
`acquisition/data_sync.py`, config `data_sync`; `.sync_ledger.json` here lists what went where).

The folder is set by `site/sitecustomize.py` (`ANTARES_NEXUS_DIR`) for every program started through `run.sh`.
The scan tests (`tests/scan_tests/Test_*.sh`) list the files they made in their report.

The `.nxs` files are not committed (`.gitignore`). Test of the sync: `tests/scan_tests/Test_Data_sync.sh`.

中文：每次真实扫描都在这里生成一个 .nxs 文件（ARPES viewer 能直接打开的 ANTARES 格式），逐点写入；扫描中断时已测的点也保留。
扫描结束后自动同步到 /nfs/srv5/spool1/tangorecorder/<project>/python_control/（校验和检查）。
