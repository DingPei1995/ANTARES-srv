"""Server test of the data sync (tests/scan_tests/Test_Data_sync.sh -> tools/data_sync_test.sh), after the scan tests.

Run in programs/python_control. READ ONLY for Tango (the RecordingManager is read, nothing is sent). Files: the
closed .nxs of test_data/ are copied to the target folder of acquisition/data_sync.py (as after every scan), checked.

    0. the devices of the data storage (RecordingManager, ProjectManager, TangoRecorder, FileTransfer, NexusExtractor,
       FSMonitor): every attribute and every device property, read only - how the project is linked, which recording
       configurations (contexts) exist, where the FileTransfer copies from and to
    1. the RecordingManager: project, spool and storage (Ruche) paths, file names, counters
    2. the folders on this computer: exist, readable, writable (a probe file made and removed at once); the newest
       files of the data recorder there
    3. the NeXus files of this program in the srv5 folder and in the local fallback folder (test_data/)
    4. the sync now, as after every scan: local fallback -> srv5, then srv5 -> Ruche (to_ruche); SHA-256 checked
ANTARES_TEST_SIMULATE=1: the simulation backend (tests of this repository).
"""
import datetime
import os
import sys

sys.path.insert(0, os.getcwd())
SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"


def section(title):
    print("\n=== %s" % title, flush=True)


def listing(folder, limit=12):
    try:
        entries = []
        for root, _dirs, files in os.walk(folder):
            for name in files:
                path = os.path.join(root, name)
                try:
                    entries.append((os.path.getmtime(path), os.path.getsize(path), os.path.relpath(path, folder)))
                except OSError:
                    pass
            if len(entries) > 5000:
                break
        entries.sort(reverse=True)
        return ["   %s  %10.1f MB  %s" % (datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M"), s / 1e6, n)
                for t, s, n in entries[:limit]] or ["   (no file)"]
    except OSError as exc:
        return ["   not listed: %s" % exc]


CHAIN = ["storage/management/recordingmanager.1", "storage/management/projectmanager.1",
         "storage/recorder/tangorecorder.1", "storage/postacq/filetransfer.1", "storage/postacq/nexusextractor.1",
         "storage/management/fsmonitor.1"]


def dump_device(name):
    """Every attribute (values cut to 400 characters) and every device property of a Tango device. Read only."""
    import tango
    proxy = tango.DeviceProxy(name)
    proxy.set_timeout_millis(5000)
    lines = ["## %s   state %s" % (name, proxy.state())]
    for attribute in sorted(proxy.get_attribute_list(), key=str.lower):
        if name.endswith("projectmanager.1") and attribute.lower().startswith("mu"):
            lines.append("  attr %-32s (personal data of the main proposer: not printed)" % attribute)
            continue
        try:
            value = proxy.read_attribute(attribute).value
            if hasattr(value, "tolist"):
                value = value.tolist()
            text = str(value)
        except Exception as exc:                        # noqa: BLE001
            text = "NOT READ (%s)" % str(exc).strip().splitlines()[0][:120]
        lines.append("  attr %-32s %s" % (attribute, text[:400] + (" ..." if len(text) > 400 else "")))
    try:
        db = tango.Database()
        names = list(db.get_device_property_list(name, "*"))
        props = db.get_device_property(name, names) if names else {}
        for key in sorted(props, key=str.lower):
            text = " | ".join(str(v) for v in props[key])
            lines.append("  prop %-32s %s" % (key, text[:600] + (" ..." if len(text) > 600 else "")))
    except Exception as exc:                            # noqa: BLE001
        lines.append("  properties NOT READ (%s)" % str(exc).strip().splitlines()[0][:160])
    return lines


def probe_write(path):
    """Can this account write in `path`? A probe file is made and removed at once."""
    if not path or not os.path.isdir(path):
        return "not reachable"
    probe = os.path.join(path, "._antares_write_probe_%d" % os.getpid())
    try:
        with open(probe, "w") as fh:
            fh.write("probe")
        os.remove(probe)
        return "YES (a probe file was written and removed)"
    except OSError as exc:
        return "NO (%s)" % exc


def folder_line(label, path):
    if not path:
        return "%-26s (unknown)" % label
    return "%-26s %s   exists %s, readable %s, writable %s" % (
        label, path, os.path.isdir(path), os.access(path, os.R_OK | os.X_OK), os.access(path, os.W_OK))


def main():
    from acquisition import data_sync, engine, nexus_file
    from config import settings as settings_module
    from tango_access.gateway import make_gateway
    from ui.app import _load_data
    settings = settings_module.load(["--simulate" if SIMULATE else "--tango", "--read-only"])
    gateway = make_gateway(settings, _load_data())
    config = engine.ScanManager(gateway).config
    spec = data_sync.spec_of(config)
    local = nexus_file.local_folder(config)
    print("backend %s, READ ONLY %s; local fallback folder %s; copy to Ruche: %s" % (
        gateway.backend.name, gateway.read_only, local, spec["to_ruche"]))

    section("0. The devices of the data storage (read only: every attribute and property)")
    if SIMULATE:
        print("(simulation: not read)")
    else:
        for device in CHAIN:
            try:
                print("\n".join(dump_device(device)))
            except Exception as exc:                    # noqa: BLE001 (a device of another name: say so)
                print("## %s NOT READ: %s" % (device, str(exc).strip().splitlines()[0][:200]))

    section("1. RecordingManager %s (read only)" % spec["recording_manager"])
    for name in ("projectCode", "spoolProjectPath", "storageProjectPath", "dataSubDirectory", "rootFileName",
                 "currentFileName", "lastFileName", "fileCounter", "recording"):
        try:
            value = gateway.read_attribute(spec["recording_manager"], name)
            value = value.get("value") if isinstance(value, dict) else value
        except Exception as exc:                        # noqa: BLE001
            value = "NOT READ: %s" % str(exc).strip().splitlines()[0][:200]
        print("  %-20s %s" % (name, value))
    paths = data_sync.read_paths(gateway, config)
    print("project %s, sub directory %s, root file name %s   (from: %s)%s" % (
        paths.get("project") or "?", paths.get("sub_directory") or "-", paths.get("root_file_name") or "-",
        paths.get("source") or "nothing", ("\n  " + paths["error"]) if paths.get("error") else ""))
    spool, ruche = data_sync.data_folder(paths, "spool"), data_sync.data_folder(paths, "ruche")
    folder, where = nexus_file.choose_folder(config, paths)
    print("a scan starting now writes in: %s   [%s]" % (folder, where))

    section("2. Folders on this computer (%s)" % (os.uname().nodename if hasattr(os, "uname") else ""))
    for label, path in (("spool root", spec["spool_root"]), ("spool project", paths.get("spool")),
                        ("srv5 data folder", spool), ("Ruche root", spec["ruche_root"]),
                        ("Ruche project", paths.get("ruche")), ("Ruche data folder", ruche),
                        ("local fallback", local)):
        print(folder_line(label, path))
    for label, path in (("spool project", paths.get("spool")), ("Ruche project", paths.get("ruche"))):
        print("can this account write in the %s? %s" % (label, probe_write(path)))
    for label, path in (("srv5 data folder", spool), ("Ruche data folder", ruche)):
        if path and os.path.isdir(path):
            print("newest files in the %s (the data recorder's and ours):" % label)
            print("\n".join(listing(path)))

    section("3. NeXus files of this program")
    for label, path in (("srv5", spool), ("local fallback", local)):
        names = sorted(n for n in os.listdir(path) if n.endswith(".nxs")) if path and os.path.isdir(path) else []
        ours = [n for n in names if data_sync._attrs(os.path.join(path, n))["creator"].startswith(data_sync.CREATOR)]
        print("%s (%s): %d file(s) of this program, %d other(s)" % (label, path or "?", len(ours), len(names) - len(ours)))
        for name in ours[-20:]:
            print("  " + nexus_file.summary(os.path.join(path, name))[0])

    section("4. Sync now (as after every scan)")
    ledger = os.path.join(local, data_sync.LEDGER)
    failed = 0
    steps = [("local fallback -> srv5", local, spool)]
    if spec["to_ruche"]:
        steps.append(("srv5 -> Ruche", spool, ruche))
    for label, source, target in steps:
        print("%s: %s -> %s" % (label, source or "?", target or "?"))
        if not source or not os.path.isdir(source):
            print("  (no source folder)")
            continue
        results = data_sync.sync_folder(source, target, config, say=lambda text: None, ledger_path=ledger)
        for r in results:
            print("  %-8s %s  %s" % (r["result"].upper(), r["file"], r["detail"]))
            if r["result"] in ("copied", "already") and r["file"]:
                copy = os.path.join(target, r["file"])
                same = os.path.isfile(copy) and data_sync.sha256(copy) == data_sync.sha256(os.path.join(source,
                                                                                                         r["file"]))
                print("           check: copy %s, checksum %s" % ("present" if os.path.isfile(copy) else "MISSING",
                                                                  "OK" if same else "DIFFERENT"))
        failed += sum(1 for r in results if r["result"] == "failed")
        print("  copied %d, already there %d, skipped %d, FAILED %d" % tuple(
            sum(1 for r in results if r["result"] == k) for k in ("copied", "already", "skipped", "failed")))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
