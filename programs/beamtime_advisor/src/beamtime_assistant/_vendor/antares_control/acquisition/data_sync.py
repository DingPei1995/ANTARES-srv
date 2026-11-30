# -*- coding: utf-8 -*-
"""
Synchronisation of the NeXus files of the scans (acquisition/nexus_file.py) to the data storage of the beamline
(config/acquisition.json "data_sync").

Where the SOLEIL data storage writes (RecordingManager storage/management/recordingmanager.1, read on srv11,
2026-11-24, project 20262169):
    spoolProjectPath    /nfs/srv5/spool1/tangorecorder/<project>      the TangoRecorder writes its .nxs files here
    storageProjectPath  /nfs/ruche-antares/antares-users/<project>    the FileTransfer copies them here (Ruche)
The project changes with the beamtime: it is read from the RecordingManager (read only) when a scan ends, and
remembered in ~/.antares_data_paths.json (the ARPES viewer started by the Beamtime Assistant opens that folder).

What is done: every .nxs of the NeXus folder that is closed (state finished / stopped / failed, or "running" but
untouched for 10 minutes: a crash) and not yet synchronised with the same content is copied to
    <target project folder>/<subfolder>/<file name>        target "spool" (default) or "ruche"
through a temporary name, renamed when complete, and checked (SHA-256 of the copy = of the original). The file in
the NeXus folder stays. A ledger in the NeXus folder (.sync_ledger.json) remembers what was copied where.
Automatic after every scan of the Data acquisition program (a background thread; never stops a scan); also
tools/data_sync_test.py (the server test). Nothing is written to Tango.
"""
import hashlib
import json
import os
import shutil
import threading
import time

DEFAULT = {"enabled": True, "target": "spool", "subfolder": "python_control",
           "spool_root": "/nfs/srv5/spool1/tangorecorder", "ruche_root": "/nfs/ruche-antares/antares-users",
           "recording_manager": "storage/management/recordingmanager.1", "crash_age_s": 600}
LEDGER = ".sync_ledger.json"
PATHS_FILE = os.environ.get("ANTARES_DATA_PATHS_FILE") or os.path.join(os.path.expanduser("~"),
                                                                         ".antares_data_paths.json")
_LOCK = threading.Lock()


def spec_of(config):
    return dict(DEFAULT, **(config.get("data_sync") or {}))


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ---- the project folders ---------------------------------------------------------------------------------
def _text(value):
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return str(value).strip() if value not in (None, "") else ""


def read_paths(gateway, config):
    """{"project", "spool", "ruche", "source"} of the current project. From the RecordingManager (read only), else
    the remembered paths (~/.antares_data_paths.json), else the newest project folder of the spool root."""
    spec = spec_of(config)
    out = {"project": "", "spool": "", "ruche": "", "source": ""}
    if gateway is not None:
        try:
            spool = _text(gateway.read_attribute(spec["recording_manager"], "spoolProjectPath"))
            ruche = _text(gateway.read_attribute(spec["recording_manager"], "storageProjectPath"))
            spool, ruche = [p if p.startswith("/") else "" for p in (spool, ruche)]    # a path, not a [sim] text
            if spool or ruche:
                out.update(spool=spool, ruche=ruche, project=os.path.basename((spool or ruche).rstrip("/")),
                           source="RecordingManager %s (read now)" % spec["recording_manager"])
                if gateway.backend.name != "simulation":        # the snapshot's paths are not this computer's
                    remember(out)
                return out
        except Exception as exc:                        # noqa: BLE001 (then the other sources)
            out["error"] = "RecordingManager not read: %s" % str(exc).strip().splitlines()[0][:200]
    saved = remembered()
    if str(saved.get("spool", "")).startswith("/") or str(saved.get("ruche", "")).startswith("/"):
        out.update({k: saved.get(k, "") for k in ("project", "spool", "ruche")},
                   source="remembered (%s, %s)" % (PATHS_FILE, saved.get("read", "?")))
        return out
    newest = newest_project(spec["spool_root"])
    if newest:
        out.update(project=newest, spool=os.path.join(spec["spool_root"], newest),
                   ruche=os.path.join(spec["ruche_root"], newest), source="newest folder of %s" % spec["spool_root"])
    return out


def newest_project(root):
    try:
        names = [n for n in os.listdir(root) if n.isdigit() and os.path.isdir(os.path.join(root, n))]
    except OSError:
        return ""
    return max(names, key=lambda n: (os.path.getmtime(os.path.join(root, n)), n)) if names else ""


def remember(paths):
    try:
        with open(PATHS_FILE, "w", encoding="utf-8") as fh:
            json.dump(dict({k: paths.get(k, "") for k in ("project", "spool", "ruche")},
                           read=time.strftime("%Y-%m-%d %H:%M:%S")), fh, indent=1)
    except OSError:
        pass


def remembered():
    try:
        with open(PATHS_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def target_folder(paths, config):
    spec = spec_of(config)
    base = paths.get("ruche") if spec["target"] == "ruche" else paths.get("spool")
    return os.path.join(base, spec["subfolder"]) if base and spec["subfolder"] else base


# ---- the copies ------------------------------------------------------------------------------------------------
def _state(path):
    try:
        import h5py
        with h5py.File(path, "r") as fh:
            value = fh.attrs.get("state", "")
            return value.decode() if isinstance(value, bytes) else str(value)
    except Exception:                                   # noqa: BLE001 (being written, or not ours)
        return "unreadable"


def _ledger(folder):
    try:
        with open(os.path.join(folder, LEDGER), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _save_ledger(folder, ledger):
    tmp = os.path.join(folder, LEDGER + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(ledger, fh, indent=1)
    os.replace(tmp, os.path.join(folder, LEDGER))


def sync_folder(source, target, config=None, say=None):
    """Copy the closed .nxs files of `source` not yet in `target` with the same content. Returns
    [{"file", "result": copied / already / skipped / failed, "detail"}]. Never raises."""
    spec = spec_of(config or {})
    say = say or (lambda text: None)
    results = []
    if not target:
        return [{"file": "", "result": "failed", "detail": "no target folder (project of the data storage unknown)"}]
    parent = os.path.dirname(target.rstrip("/")) or target
    if not os.path.isdir(parent):
        return [{"file": "", "result": "failed", "detail": "%s does not exist on this computer (not mounted?)" % parent}]
    with _LOCK:
        try:
            os.makedirs(target, exist_ok=True)
        except OSError as exc:
            return [{"file": "", "result": "failed", "detail": "cannot make %s: %s" % (target, exc)}]
        ledger = _ledger(source)
        names = sorted(n for n in os.listdir(source) if n.endswith(".nxs")) if os.path.isdir(source) else []
        for name in names:
            path = os.path.join(source, name)
            state = _state(path)
            age = time.time() - os.path.getmtime(path)
            if state == "unreadable" or (state == "running" and age < float(spec["crash_age_s"])):
                results.append({"file": name, "result": "skipped", "detail": "still being written (%s)" % state})
                continue
            try:
                digest = sha256(path)
                done = ledger.get(name) or {}
                dest = os.path.join(target, name)
                if done.get("sha256") == digest and done.get("target") == dest and os.path.isfile(dest):
                    results.append({"file": name, "result": "already", "detail": dest})
                    continue
                part = os.path.join(target, "." + name + ".part")
                shutil.copyfile(path, part)
                if sha256(part) != digest:
                    os.remove(part)
                    raise OSError("the copy differs from the original (checksum)")
                os.replace(part, dest)
                ledger[name] = {"sha256": digest, "target": dest, "size": os.path.getsize(path), "state": state,
                                "time": time.strftime("%Y-%m-%d %H:%M:%S")}
                _save_ledger(source, ledger)
                results.append({"file": name, "result": "copied", "detail": "%s (%.1f MB, checksum OK)" % (
                    dest, os.path.getsize(dest) / 1e6)})
                say("data sync: %s -> %s (checksum OK)" % (name, dest))
            except Exception as exc:                    # noqa: BLE001 (the next file, the next sync)
                results.append({"file": name, "result": "failed", "detail": str(exc)})
                say("data sync: %s NOT copied (%s)" % (name, exc))
    return results


def sync_after_scan(gateway, config, source, say):
    """In a background thread: the project folders read now, then sync_folder. For the engine, after a scan."""
    spec = spec_of(config)
    if not spec["enabled"]:
        return None

    def run():
        try:
            paths = read_paths(gateway, config)
            target = target_folder(paths, config)
            results = sync_folder(source, target, config, say)
            failed = [r for r in results if r["result"] == "failed"]
            if failed and not failed[0]["file"]:
                say("data sync not done: %s" % failed[0]["detail"])
        except Exception as exc:                        # noqa: BLE001 (never in the way of the scans)
            say("data sync not done: %s" % exc)
    thread = threading.Thread(target=run, name="data-sync", daemon=True)
    thread.start()
    return thread
