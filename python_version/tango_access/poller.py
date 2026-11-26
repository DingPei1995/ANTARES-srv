# -*- coding: utf-8 -*-
"""
Background reading of device states and attributes (srv12 version: Tk, no Qt).

Widgets never read Tango in the window thread (a dead device would freeze
the window for the whole timeout). They subscribe to a key here; a pool of
worker threads reads every subscribed key once per period and the result
comes back to the window thread through a queue that the window empties
(``pump()``, called every 50 ms once ``attach(tk_widget)`` was called).

A device that fails is left alone for `retry_after` seconds, so a few dead
devices do not slow down the others.

Only what is subscribed is read: when a panel is closed its widgets
unsubscribe and its devices are not read any more. `release_after` seconds
later the backend drops their network connections (release_idle).

Same reading logic as upstream (ANTARES Python Control, tango_access/poller.py);
only the hand-over to the window thread differs (Qt signal -> queue).
"""
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import errors


def state_key(device):
    return "state|%s" % device


def attr_key(device, attribute):
    return "attr|%s|%s" % (device, attribute)


class Poller(object):
    PUMP_MS = 50

    def __init__(self, gateway, period=2.0, workers=8, retry_after=20.0, release_after=60.0):
        self.gateway = gateway
        self.period = period
        self.retry_after = retry_after
        self.release_after = release_after
        self.released = 0                      # connections released since the start (for the tests)
        self._subs = {}                        # key -> list of callbacks
        self._lock = threading.Lock()
        self._failed = {}                      # device -> (time of failure, message)
        self._busy = set()
        self._queue = queue.Queue()            # (key, payload) or ("@cycle", (ok, failed))
        self._cycle_listeners = []
        self._pool = ThreadPoolExecutor(max_workers=workers)
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._widget = None
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    # ---- the window thread -------------------------------------------------
    def attach(self, widget):
        """Empty the queue every PUMP_MS from the Tk event loop of `widget`."""
        self._widget = widget
        self._schedule()

    def _schedule(self):
        if self._stop.is_set() or self._widget is None:
            return
        try:
            self._widget.after(self.PUMP_MS, self._tick)
        except Exception:                      # the widget was destroyed: the program is closing
            self._widget = None

    def _tick(self):
        try:
            self.pump()
        finally:
            self._schedule()

    def pump(self, limit=2000):
        """Deliver the results waiting in the queue (window thread). -> number delivered."""
        n = 0
        while n < limit:
            try:
                key, payload = self._queue.get_nowait()
            except queue.Empty:
                break
            n += 1
            if key == "@cycle":
                for callback in list(self._cycle_listeners):
                    try:
                        callback(*payload)
                    except Exception:
                        pass
            else:
                self._dispatch(key, payload)
        return n

    def on_cycle(self, callback):
        """callback(devices ok, devices failed) after each reading cycle (window thread)."""
        self._cycle_listeners.append(callback)

    # ---- subscriptions (window thread) -----------------------------------
    def subscribe(self, key, callback):
        with self._lock:
            self._subs.setdefault(key, []).append(callback)
        self._wake.set()

    def unsubscribe(self, key, callback):
        with self._lock:
            callbacks = self._subs.get(key, [])
            if callback in callbacks:
                callbacks.remove(callback)
            if not callbacks:
                self._subs.pop(key, None)

    def refresh_now(self):
        with self._lock:
            self._failed.clear()
        self._wake.set()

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
            except Exception as exc:           # widget already destroyed (TclError)
                if type(exc).__name__ == "TclError":
                    self.unsubscribe(key, callback)
                else:
                    raise

    def _emit(self, key, payload):
        self._queue.put((key, payload))

    # ---- reading (worker threads) ----------------------------------------
    def _loop(self):
        while not self._stop.is_set():
            with self._lock:
                keys = list(self._subs)
            by_device = {}
            for key in keys:
                by_device.setdefault(key.split("|")[1], []).append(key)
            now = time.time()
            failed = 0
            for device, device_keys in by_device.items():
                with self._lock:
                    fail = self._failed.get(device)
                if fail and now - fail[0] < self.retry_after:
                    failed += 1
                    for key in device_keys:    # keep new subscribers informed
                        self._emit(key, {"ok": False, "error": fail[1]})
                    continue
                with self._lock:
                    if device in self._busy:
                        continue
                    self._busy.add(device)
                try:
                    self._pool.submit(self._read_device, device, device_keys)
                except RuntimeError:           # pool already shut down (program closing)
                    return
            self._emit("@cycle", (len(by_device) - failed, failed))
            release = getattr(self.gateway.backend, "release_idle", None)
            if release is not None and self.release_after:
                try:
                    self.released += release(self.release_after, keep=by_device.keys()) or 0
                except Exception:
                    pass
            self._wake.wait(self.period)
            self._wake.clear()

    def _read_device(self, device, keys):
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
                            self._emit(other, payload)
                        return
                self._emit(key, payload)
        finally:
            with self._lock:
                self._busy.discard(device)


def _short(exc):
    """First useful line of a Tango DevFailed (or any exception)."""
    return errors.short(exc)


def _is_connection_error(exc):
    return errors.is_connection_error(exc)
