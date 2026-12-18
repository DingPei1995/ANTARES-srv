# -*- coding: utf-8 -*-
"""
Background reading of device states and attributes.

Widgets never read Tango in the window thread (a dead device would freeze
the window for the whole timeout). They subscribe to a key here; a pool of
worker threads reads every subscribed key once per period and the result
comes back to the window thread through a Qt signal.

A device that fails is left alone for `retry_after` seconds, so a few dead
devices do not slow down the others.

Several speeds (owner, 2026-12-14): `slow_devices` gives the devices read at their own speed, a set (read every
`slow_period` seconds) or {device: period}: the vacuum gauges and pumps of the beamline every 10 s, those of the
main and preparation chambers every 3 s, the motors of the main chamber every 1 s (ui/app.py device_periods); the
others (other motors, valves...) every `period`. The loop turns at the shortest of these periods.
A slow device is read at once when a widget subscribes to it, and at refresh_now() (after a command).

Devices of one controller (`serial_groups`, settings poll_serial_groups: name patterns, * allowed, one group per
pattern; the PREVAC manipulator by default) are read one after the other by ONE worker, never at the same time
(stability check, 2026-12-15): their controller also serves COOX, and a burst of parallel requests from this program
on top of COOX's is what such a controller handles worst. The other devices are read in parallel as before.

Only what is subscribed is read: when a panel is closed its widgets
unsubscribe and its devices are not read any more. `release_after` seconds
later the backend drops their network connections (release_idle).
"""
import fnmatch
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from PyQt5.QtCore import QObject, pyqtSignal

from . import errors


def state_key(device):
    return "state|%s" % device


def attr_key(device, attribute):
    return "attr|%s|%s" % (device, attribute)


class Poller(QObject):
    updated = pyqtSignal(str, object)          # key, payload dict
    cycle_done = pyqtSignal(int, int)          # devices ok, devices failed

    def __init__(self, gateway, period=2.0, workers=8, retry_after=20.0, release_after=60.0, slow_period=None,
                 slow_devices=(), serial_groups=()):
        super(Poller, self).__init__()
        self.gateway = gateway
        self.period = period
        self.slow_period = float(slow_period) if slow_period else None
        if isinstance(slow_devices, dict):          # {device: its period}
            self.slow_devices = {str(d).lower(): float(p) for d, p in slow_devices.items() if p}
        else:
            self.slow_devices = {str(d).lower(): self.slow_period for d in slow_devices} if self.slow_period else {}
        self.serial_groups = [str(p).lower() for p in (serial_groups or ()) if str(p).strip()]
        self.max_parallel = {}                 # group -> most devices of the group read at the same time (tests)
        self._group_now = {}                   # group -> devices of the group being read now
        self._group_busy = set()               # groups with a batch being read
        self._last_read = {}                   # slow device -> time of its last read
        self._due = set()                      # slow devices to read at the next cycle (new subscriber, refresh_now)
        self.reads = 0                         # device reads started since the start (for the tests)
        self.tick = min([float(period)] + list(self.slow_devices.values()))     # the loop: the shortest period
        self.retry_after = retry_after
        self.release_after = release_after
        self.released = 0                      # connections released since the start (for the tests)
        self._subs = {}                        # key -> list of callbacks
        self._lock = threading.Lock()
        self._failed = {}                      # device -> (time of failure, message)
        self._busy = set()
        self._pool = ThreadPoolExecutor(max_workers=workers)
        self._stop = threading.Event()
        self._wake = threading.Event()
        self.updated.connect(self._dispatch)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    # ---- subscriptions (window thread) -----------------------------------
    def subscribe(self, key, callback):
        with self._lock:
            self._subs.setdefault(key, []).append(callback)
            self._due.add(key.split("|")[1].lower())
            if hasattr(self, "_failed_emitted"):
                self._failed_emitted.pop(key, None)
        self._wake.set()

    def unsubscribe(self, key, callback):
        with self._lock:
            callbacks = self._subs.get(key, [])
            if callback in callbacks:
                callbacks.remove(callback)
            if not callbacks:
                self._subs.pop(key, None)
                if hasattr(self, "_failed_emitted"):
                    self._failed_emitted.pop(key, None)

    def refresh_now(self):
        with self._lock:
            self._failed.clear()
            if hasattr(self, "_failed_emitted"):
                self._failed_emitted.clear()
            self._due.update(self._last_read)
        self._wake.set()

    def group_of(self, device):
        """The serial group (its pattern) of a device, or None."""
        low = str(device).lower()
        for pattern in self.serial_groups:
            if fnmatch.fnmatchcase(low, pattern):
                return pattern
        return None

    def is_slow(self, device):
        return str(device).lower() in self.slow_devices

    def period_of(self, device):
        """The reading period of a device, in seconds."""
        return self.slow_devices.get(str(device).lower(), self.period)

    def counts(self):
        """(subscribed keys, callbacks, devices) - used by the status bar and the tests."""
        with self._lock:
            keys = list(self._subs)
            callbacks = sum(len(v) for v in self._subs.values())
        return len(keys), callbacks, len({k.split("|")[1] for k in keys})

    def stop(self):
        self._stop.set()
        self._wake.set()
        self._pool.shutdown(wait=False)

    def _dispatch(self, key, payload):
        with self._lock:
            callbacks = list(self._subs.get(key, []))
        for callback in callbacks:
            try:
                callback(payload)
            except RuntimeError:               # widget already deleted
                self.unsubscribe(key, callback)

    # ---- reading (worker threads) ----------------------------------------
    def _loop(self):
        if not hasattr(self, "_failed_emitted"):
            self._failed_emitted = {}
        while not self._stop.is_set():
            self._wake.clear()
            with self._lock:
                keys = list(self._subs)
            by_device = {}
            for key in keys:
                by_device.setdefault(key.split("|")[1], []).append(key)
            now = time.time()
            failed = 0
            batches = {}                           # serial group -> [(device, keys)], read by one worker
            for device, device_keys in by_device.items():
                with self._lock:
                    fail = self._failed.get(device)
                if fail and now - fail[0] < self.retry_after:
                    failed += 1
                    for key in device_keys:    # emit only to new subscribers or when the error text changes
                        with self._lock:
                            if self._failed_emitted.get(key) == fail[1]:
                                continue
                            self._failed_emitted[key] = fail[1]
                        self.updated.emit(key, {"ok": False, "error": fail[1]})
                    continue
                with self._lock:
                    for key in device_keys:
                        self._failed_emitted.pop(key, None)
                group = self.group_of(device)
                with self._lock:
                    if device in self._busy or (group is not None and group in self._group_busy):
                        continue
                    low = device.lower()
                    period = self.period_of(low)
                    if period > self.tick + 1e-6:      # read at its own period (vacuum 10 s / 3 s, motors 2 s ...)
                        if low not in self._due and now - self._last_read.get(low, 0.0) < period - 0.05:
                            continue
                        self._due.discard(low)
                        self._last_read[low] = now
                    self._busy.add(device)
                    self.reads += 1
                if group is not None:
                    batches.setdefault(group, []).append((device, device_keys))
                    continue
                try:
                    self._pool.submit(self._read_device, device, device_keys)
                except RuntimeError:           # pool already shut down (program closing)
                    return
            for group, batch in batches.items():
                with self._lock:
                    self._group_busy.add(group)
                try:
                    self._pool.submit(self._read_batch, group, batch)
                except RuntimeError:
                    return
            self.cycle_done.emit(len(by_device) - failed, failed)
            release = getattr(self.gateway.backend, "release_idle", None)
            if release is not None and self.release_after:
                try:
                    self.released += release(self.release_after, keep=by_device.keys()) or 0
                except Exception:
                    pass
            self._wake.wait(self.tick)

    def _read_batch(self, group, batch):
        """The devices of one serial group, one after the other (the next batch of the group waits for this one)."""
        try:
            for device, keys in batch:
                self._read_device(device, keys, group)
        finally:
            with self._lock:
                self._group_busy.discard(group)

    def _read_device(self, device, keys, group=None):
        if group is not None:
            with self._lock:
                now = self._group_now.setdefault(group, set())
                now.add(device)
                self.max_parallel[group] = max(self.max_parallel.get(group, 0), len(now))
        try:
            for key in keys:
                parts = key.split("|")
                try:
                    if parts[0] == "state":
                        state, status = self.gateway.read_state(device)
                        payload = {"ok": True, "state": state, "status": status}
                    else:
                        payload = dict(self.gateway.read_attribute(device, parts[2]), ok=True)
                    with self._lock:
                        self._failed.pop(device, None)
                except Exception as exc:                       # DevFailed, timeouts, bad names
                    message = _short(exc)
                    payload = {"ok": False, "error": message}
                    if parts[0] == "state" or _is_connection_error(exc):
                        with self._lock:
                            self._failed[device] = (time.time(), message)
                        for other in keys:
                            self.updated.emit(other, payload)
                        return
                self.updated.emit(key, payload)
        finally:
            with self._lock:
                self._busy.discard(device)
                if group is not None:
                    self._group_now.get(group, set()).discard(device)


def _short(exc):
    """First useful line of a Tango DevFailed (or any exception)."""
    return errors.short(exc)


def _is_connection_error(exc):
    return errors.is_connection_error(exc)
