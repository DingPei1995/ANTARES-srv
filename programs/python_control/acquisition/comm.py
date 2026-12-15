# -*- coding: utf-8 -*-
"""
Short losses of contact during a scan (stability check, 2026-12-15).

Before: one read that timed out (a busy device server, a network hiccup, COOX and this program reading the same
device at once) ended the whole scan. Now a read or a position write that fails with a CONNECTION error (timeout,
server unreachable, device not exported: tango_access/errors.py CONNECTION_CATEGORIES) is tried again for at most
`grace_s` seconds (config/acquisition.json "communication": {"grace_s": 30}); the scan log says when the contact was
lost and when it came back. Any other error (a refused value, a missing attribute) still ends the scan at once, and
a contact that stays lost longer than grace_s ends it with a clear message (ScanError, raised by the caller).

STOP SCAN works while waiting: `checkpoint` (ScanContext.checkpoint) is called between two tries.
"""
import time

from tango_access import errors

DEFAULT_GRACE_S = 30.0
DEFAULT_PAUSE_S = 1.0


def grace_of(config, default=DEFAULT_GRACE_S):
    """config/acquisition.json "communication": {"grace_s": ...}: how long a lost contact is waited for."""
    try:
        return max(0.0, float(((config or {}).get("communication") or {}).get("grace_s", default)))
    except (TypeError, ValueError):
        return default


def transient(exc):
    """True for an error that may go away by itself: timeout, server unreachable, device not exported..."""
    return errors.is_connection_error(exc)


class ContactLost(Exception):
    """The contact stayed lost longer than the grace time. `last` is the last error."""

    def __init__(self, what, seconds, last):
        self.what, self.seconds, self.last = what, seconds, last
        super(ContactLost, self).__init__("%s: no answer for %.0f s (%s)" % (what, seconds, errors.short(last)))


def patient(call, what, grace_s, say=None, checkpoint=None, pause_s=DEFAULT_PAUSE_S, retry=transient):
    """call() and return its result; while it fails with an error for which retry(exc) is true, try again every
    pause_s for at most grace_s seconds, then raise ContactLost. Other errors are raised at once.
    say(text): the scan log; checkpoint(): STOP / Pause of the scan, between two tries."""
    lost = None
    while True:
        try:
            result = call()
        except Exception as exc:                            # noqa: BLE001 (sorted just below)
            if not retry(exc):
                raise
            now = time.time()
            if lost is None:
                lost = now
                if say:
                    say("CONTACT LOST: %s (%s); trying again for up to %.0f s" % (what, errors.short(exc), grace_s))
            elif now - lost >= grace_s:
                raise ContactLost(what, now - lost, exc)
            if checkpoint:
                checkpoint()
            time.sleep(pause_s)
            continue
        if lost is not None and say:
            say("contact back: %s after %.1f s" % (what, time.time() - lost))
        return result
