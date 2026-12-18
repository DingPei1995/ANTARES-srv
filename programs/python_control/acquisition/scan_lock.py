# -*- coding: utf-8 -*-
"""
One scan at a time on the beamline, whichever Data acquisition program runs it (srv11 and srv12 may both have one
open, and the Beamtime Assistant may run another): a lock file in the home folder, which srv11 and srv12 share.

    ~/.antares_scan_lock.json   who scans: host, pid, program, scan, started, beat (refreshed every BEAT_S by the
                                scanning process; made with O_EXCL, so two programs cannot both take it)
    ~/.antares_scan_stop.json   "stop the scan <token>": written by the STOP SCAN button of ANY Data acquisition
                                program; the scanning one reads it at its next beat and stops (same as its own STOP)

A lock whose beat is older than STALE_S (a crashed program, a server switched off), or whose process is gone on this
same host, is taken over. Dry runs send nothing: they take no lock. Simulation: no lock (nothing moves).
ANTARES_SCAN_LOCK_DIR: another folder (tests).
"""
import json
import os
import socket
import time
import uuid

BEAT_S = 2.0
STALE_S = 30.0


def folder():
    return os.environ.get("ANTARES_SCAN_LOCK_DIR") or os.path.expanduser("~")


def lock_path():
    return os.path.join(folder(), ".antares_scan_lock.json")


def stop_path():
    return os.path.join(folder(), ".antares_scan_stop.json")


def host():
    return socket.gethostname().split(".")[0]


class LockHeld(Exception):
    def __init__(self, owner):
        self.owner = owner
        super(LockHeld, self).__init__(describe(owner))


def describe(owner):
    """'Map/Cut Scan in Data acquisition on srv12 (pid 1234) since 10:15:02' for a lock's owner."""
    if not owner:
        return "nobody"
    return "%s in %s on %s (pid %s) since %s" % (owner.get("scan") or "a scan", owner.get("program") or "a program",
                                               owner.get("host") or "?", owner.get("pid") or "?",
                                               str(owner.get("started") or "?")[-8:])


def _read(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _alive_here(owner):
    """False only when the owner is a process of THIS host that no longer exists."""
    if owner.get("host") != host():
        return True
    try:
        os.kill(int(owner.get("pid")), 0)
        return True
    except ProcessLookupError:
        return False
    except (PermissionError, ValueError, TypeError):
        return True


def stale(owner, now=None):
    if not owner:
        return True
    beat = float(owner.get("beat") or 0)
    return (now or time.time()) - beat > STALE_S or not _alive_here(owner)


def holder():
    """The owner of a valid lock ({"token", "host", "pid", "program", "scan", ...}), or None."""
    owner = _read(lock_path())
    return None if stale(owner) else owner


def acquire(scan, program="Data acquisition"):
    """Take the lock for a scan; returns its token. LockHeld when another program scans."""
    path = lock_path()
    info = {"token": uuid.uuid4().hex, "host": host(), "pid": os.getpid(), "program": program, "scan": scan,
            "started": time.strftime("%Y-%m-%d %H:%M:%S"), "beat": time.time()}
    for attempt in range(3):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            owner = _read(path)
            if owner is not None and not stale(owner):
                raise LockHeld(owner)
            if owner is None and attempt == 0:          # being written right now by its owner: look again
                time.sleep(0.2)
                continue
            try:                                        # stale: moved away (atomic), then taken
                os.rename(path, "%s.stale.%s.%d" % (path, host(), os.getpid()))
                os.remove("%s.stale.%s.%d" % (path, host(), os.getpid()))
            except OSError:
                pass
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(info, fh)
        _clear_stop(info["token"])
        return info["token"]
    raise LockHeld(_read(path) or {"scan": "?"})


def beat(token):
    """Refresh the lock (the scanning process, every BEAT_S). False when the lock is no longer ours."""
    path = lock_path()
    owner = _read(path)
    if not owner or owner.get("token") != token:
        return False
    owner["beat"] = time.time()
    tmp = path + ".%s.tmp" % token
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(owner, fh)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
    return True


def release(token):
    owner = _read(lock_path())
    if owner and owner.get("token") == token:
        try:
            os.remove(lock_path())
        except OSError:
            pass
    _clear_stop(token)


def request_stop(by=None):
    """STOP SCAN of a program that does not run the scan: asks the owner of the lock to stop. The owner, or None."""
    owner = holder()
    if owner is None:
        return None
    data = {"token": owner["token"], "by": by or "%s pid %d" % (host(), os.getpid()),
            "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    target = stop_path()
    tmp = "%s.%s.%d.tmp" % (target, host(), os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, target)
    return owner


def stop_requested(token):
    """Who asked to stop the scan of `token` (the request is consumed), or None."""
    data = _read(stop_path())
    if data and data.get("token") == token:
        _clear_stop(token)
        return data.get("by") or "another program"
    return None


def _clear_stop(token):
    data = _read(stop_path())
    if data and data.get("token") == token:
        try:
            os.remove(stop_path())
        except OSError:
            pass
