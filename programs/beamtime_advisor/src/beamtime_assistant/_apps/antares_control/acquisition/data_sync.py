# -*- coding: utf-8 -*-
"""
Where the NeXus files of the scans go (acquisition/nexus_file.py), WITHOUT the SOLEIL recording chain
(RecordingManager, TangoRecorder, FileTransfer are not used: config/acquisition.json "data_sync").

The folders are those the data storage has always used (RecordingManager, read on srv11, 2026-11-24):
    spoolProjectPath    /nfs/srv5/spool1/tangorecorder/<project>      on srv5: the files are written there
    storageProjectPath  /nfs/ruche-antares/antares-users/<project>    Ruche
    dataSubDirectory    e.g. 30TMG          rootFileName   e.g. S30TMG  ->  file S30TMG_2026-11-24_14-19-32.nxs
So a scan writes   <spool project>/<dataSubDirectory>/<rootFileName>_<YYYY-MM-DD_HH-MM-SS>.nxs   on srv5 directly
(this computer only sends the points over NFS, from a background thread: the scan never waits for the disk).

These names are READ from the RecordingManager at the start of every scan (read only: nothing is sent to it). It
crashes often: then the names it gave last time are used (~/.antares_data_paths.json), else the newest project
folder of spool_root with the configured sub_directory / root_file_name.

When srv5 is not reachable (not mounted, not writable) the file is written in the local fallback folder (test_data/
on the servers) and the scan log says so; after every scan these files are copied to srv5 (catch-up). With
"to_ruche", the files of this program are then copied from srv5 to <Ruche project>/<dataSubDirectory> as well.
Every copy goes through a temporary name and is checked (SHA-256 of the copy = of the original); a ledger in the
local fallback folder (.sync_ledger.json) remembers what was copied where. Only files written by this program
(file attribute creator) are copied; a file still being written is left for the next time.
"""
import hashlib
import json
import os
import re
import shutil
import threading
import time

DEFAULT = {"enabled": True, "spool_root": "/nfs/srv5/spool1/tangorecorder",
           "ruche_root": "/nfs/ruche-antares/antares-users",
           "recording_manager": "storage/management/recordingmanager.1", "sub_directory": "", "root_file_name": "",
           "to_ruche": True, "crash_age_s": 600}
LEDGER = ".sync_ledger.json"
CREATOR = "ANTARES Python Control"
PATHS_FILE = os.environ.get("ANTARES_DATA_PATHS_FILE") or os.path.join(os.path.expanduser("~"),
                                                                         ".antares_data_paths.json")
NAME = re.compile(r"^[A-Za-z0-9_.\-]+$")
_LOCK = threading.Lock()


def spec_of(config):
    return dict(DEFAULT, **(config.get("data_sync") or {}))


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ---- the folders of the data ---------------------------------------------------------------------------------
def _text(value):
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return str(value).strip() if value not in (None, "") else ""


def _name(value):
    """A folder / file name as the data storage gives it (letters, digits, _ . -), else ""."""
    value = _text(value)
    return value if NAME.match(value) and ".." not in value else ""


def read_paths(gateway, config):
    """{"project", "spool", "ruche", "sub_directory", "root_file_name", "source"} for the scan starting now."""
    spec = spec_of(config)
    out = {"project": "", "spool": "", "ruche": "", "sub_directory": _name(spec["sub_directory"]),
           "root_file_name": _name(spec["root_file_name"]), "source": ""}
    if gateway is not None:
        try:
            read = {name: _text(gateway.read_attribute(spec["recording_manager"], name))
                    for name in ("spoolProjectPath", "storageProjectPath", "dataSubDirectory", "rootFileName")}
            spool, ruche = [p if p.startswith("/") else "" for p in (read["spoolProjectPath"],
                                                                     read["storageProjectPath"])]
            if spool or ruche:                          # a path, not the [sim] text of the simulation
                out.update(spool=spool, ruche=ruche, project=os.path.basename((spool or ruche).rstrip("/")),
                           sub_directory=_name(read["dataSubDirectory"]) or out["sub_directory"],
                           root_file_name=_name(read["rootFileName"]) or out["root_file_name"],
                           source="RecordingManager %s (read now)" % spec["recording_manager"])
                if gateway.backend.name != "simulation":        # the snapshot's paths are not this computer's
                    remember(out)
                return out
        except Exception as exc:                        # noqa: BLE001 (it crashes often: the other sources)
            out["error"] = "RecordingManager not read: %s" % str(exc).strip().splitlines()[0][:200]
    saved = remembered()
    if str(saved.get("spool", "")).startswith("/") or str(saved.get("ruche", "")).startswith("/"):
        out.update({k: saved.get(k) or out.get(k, "") for k in ("project", "spool", "ruche", "sub_directory",
                                                                "root_file_name")},
                   source="remembered (%s, %s)" % (PATHS_FILE, saved.get("read", "?")))
        return out
    newest = newest_project(spec["spool_root"])
    if newest:
        out.update(project=newest, spool=os.path.join(spec["spool_root"], newest),
                   ruche=os.path.join(spec["ruche_root"], newest), source="newest folder of %s" % spec["spool_root"])
    return out


def data_folder(paths, where="spool"):
    """<spool or Ruche project>/<dataSubDirectory>, or "" when the project is unknown."""
    base = paths.get(where)
    if not base:
        return ""
    return os.path.join(base, paths["sub_directory"]) if paths.get("sub_directory") else base


def newest_project(root):
    try:
        names = [n for n in os.listdir(root) if n.isdigit() and os.path.isdir(os.path.join(root, n))]
    except OSError:
        return ""
    return max(names, key=lambda n: (os.path.getmtime(os.path.join(root, n)), n)) if names else ""


def remember(paths):
    try:
        with open(PATHS_FILE, "w", encoding="utf-8") as fh:
            json.dump(dict({k: paths.get(k, "") for k in ("project", "spool", "ruche", "sub_directory",
                                                          "root_file_name")},
                           read=time.strftime("%Y-%m-%d %H:%M:%S")), fh, indent=1)
    except OSError:
        pass


def remembered():
    try:
        with open(PATHS_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def writable_folder(folder):
    """(True, "") when `folder` can be used now (made if its parent, the project folder, exists), else (False, why)."""
    if not folder:
        return False, "the project of the data storage is not known"
    parent = os.path.dirname(folder.rstrip("/"))
    if not os.path.isdir(folder) and not os.path.isdir(parent):
        return False, "%s does not exist on this computer (not mounted?)" % parent
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as exc:
        return False, "cannot make %s (%s)" % (folder, exc)
    if not os.access(folder, os.W_OK):
        return False, "%s is not writable by this account" % folder
    return True, ""


# ---- the copies ------------------------------------------------------------------------------------------------
def _attrs(path):
    try:
        from .nexus_file import h5open
        with h5open(path, "r") as fh:
            values = {k: fh.attrs.get(k, "") for k in ("state", "creator")}
            return {k: v.decode() if isinstance(v, bytes) else str(v) for k, v in values.items()}
    except Exception:                                   # noqa: BLE001 (being written, or not an HDF5 file)
        return {"state": "unreadable", "creator": ""}


def _ledger(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _save_ledger(path, ledger):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(ledger, fh, indent=1)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def sync_folder(source, target, config=None, say=None, ledger_path=None):
    """Copy the closed .nxs files of this program from `source` to `target` (not yet there with the same content).
    Returns [{"file", "result": copied / already / skipped / failed, "detail"}]. Never raises."""
    spec = spec_of(config or {})
    say = say or (lambda text: None)
    ok, why = writable_folder(target)
    if not ok:
        return [{"file": "", "result": "failed", "detail": why}]
    ledger_path = ledger_path or os.path.join(source, LEDGER)
    results = []
    with _LOCK:
        ledger = _ledger(ledger_path)
        names = sorted(n for n in os.listdir(source) if n.endswith(".nxs")) if os.path.isdir(source) else []
        for name in names:
            path = os.path.join(source, name)
            attrs = _attrs(path)
            if not attrs["creator"].startswith(CREATOR):
                continue                                # not ours (the data recorder's): left alone
            age = time.time() - os.path.getmtime(path)
            if attrs["state"] == "running" and age < float(spec["crash_age_s"]):
                results.append({"file": name, "result": "skipped", "detail": "still being written"})
                continue
            try:
                digest = sha256(path)
                dest = os.path.join(target, name)
                done = ledger.get(path) or {}
                if done.get("sha256") == digest and done.get("target") == dest and os.path.isfile(dest):
                    results.append({"file": name, "result": "already", "detail": dest})
                    continue
                part = os.path.join(target, "." + name + ".part")
                shutil.copyfile(path, part)
                if sha256(part) != digest:
                    os.remove(part)
                    raise OSError("the copy differs from the original (checksum)")
                os.replace(part, dest)
                ledger[path] = {"sha256": digest, "target": dest, "size": os.path.getsize(path),
                                "state": attrs["state"], "time": time.strftime("%Y-%m-%d %H:%M:%S")}
                _save_ledger(ledger_path, ledger)
                results.append({"file": name, "result": "copied", "detail": "%s (%.1f MB, checksum OK)" % (
                    dest, os.path.getsize(dest) / 1e6)})
                say("data sync: %s -> %s (checksum OK)" % (name, dest))
            except Exception as exc:                    # noqa: BLE001 (the next file, the next sync)
                results.append({"file": name, "result": "failed", "detail": str(exc)})
                say("data sync: %s NOT copied (%s)" % (name, exc))
    return results


def sync_after_scan(gateway, config, written, local, say):
    """After a scan, in a background thread: the files of the local fallback folder `local` to srv5 (catch-up),
    then, with to_ruche, the files of this program of the srv5 folder to Ruche. `written`: the folder of the file of
    the scan."""
    spec = spec_of(config)
    if not spec["enabled"]:
        return None

    def run():
        try:
            paths = read_paths(gateway, config)
            spool = data_folder(paths, "spool")
            ledger = os.path.join(local, LEDGER)
            if os.path.isdir(local) and any(n.endswith(".nxs") for n in os.listdir(local)) \
                    and os.path.abspath(local) != os.path.abspath(spool or "/"):
                results = sync_folder(local, spool, config, say, ledger)
                if results and results[0]["result"] == "failed" and not results[0]["file"]:
                    say("data sync to srv5 not done: %s (the files stay in %s)" % (results[0]["detail"], local))
            if spec["to_ruche"] and spool and os.path.isdir(spool):
                results = sync_folder(spool, data_folder(paths, "ruche"), config, say, ledger)
                if results and results[0]["result"] == "failed" and not results[0]["file"]:
                    say("data sync to Ruche not done: %s" % results[0]["detail"])
        except Exception as exc:                        # noqa: BLE001 (never in the way of the scans)
            say("data sync not done: %s" % exc)
    thread = threading.Thread(target=run, name="data-sync", daemon=True)
    thread.start()
    return thread
