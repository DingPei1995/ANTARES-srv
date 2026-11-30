# test_data/: local fallback folder of the NeXus files

Every real scan of Python Control's Data acquisition writes ONE NeXus file (.nxs, HDF5, the ANTARES layout ARPES viewer
reads) **on srv5, where the data storage always wrote**, without the SOLEIL recording chain (no RecordingManager /
TangoRecorder; their folder names are only read):

    /nfs/srv5/spool1/tangorecorder/<project>/<dataSubDirectory>/<rootFileName>_<YYYY-MM-DD_HH-MM-SS>.nxs

The points are written from a background thread (srv11 only sends them over NFS; the scan never waits for the disk),
one point at a time with the file closed in between: a stopped, failed or crashed scan keeps the points written.

**This folder is used only when srv5 cannot be written** (not mounted, not writable); the scan log says so with a
WARNING, and after every later scan these files are copied to srv5 (checksum-checked; `.sync_ledger.json` lists the
copies). The files of this program are also copied from srv5 to Ruche
(`/nfs/ruche-antares/antares-users/<project>/<dataSubDirectory>`, config `data_sync.to_ruche`).
Code: `programs/python_control/acquisition/nexus_file.py`, `acquisition/data_sync.py`. The `.nxs` files are not
committed. Test: `tests/scan_tests/Test_Data_sync.sh`.

中文：扫描数据直接写到 srv5（和以前数据存储链相同的路径），不经过 RecordingManager；只有 srv5 写不了时才临时存在这里，
之后自动补传到 srv5，再复制到 Ruche（校验和检查）。
