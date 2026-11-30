# test_data/: NeXus files of the scans (server tests)

Every real scan of Python Control's Data acquisition writes ONE NeXus file here (`<YYYYmmdd_HHMMSS>_<scan>.nxs`,
HDF5), point by point: the file is opened, one point appended and closed again at every point, so a scan stopped,
failed or cut by a crash keeps every point measured (`entry/state`: finished, stopped, failed, or running when the
program could not close it). Layout: `programs/python_control/acquisition/nexus_file.py`.

The folder is set by `site/sitecustomize.py` (`ANTARES_NEXUS_DIR`) for every program started through `run.sh`.
The scan tests (`tests/scan_tests/Test_*.sh`) list the files they made in their report.

The `.nxs` files are not committed (`.gitignore`). Next step: the transfer to Ruche (not done yet).

中文：每次真实扫描都在这里生成一个 .nxs 文件，逐点写入；扫描中断时已测的点也保留。
