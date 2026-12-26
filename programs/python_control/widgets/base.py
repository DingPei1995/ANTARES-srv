# -*- coding: utf-8 -*-
"""Shared helpers of the widgets: value formatting and the Scope
(subscriptions, read-only handling, sending commands with confirmation)."""
import re
import weakref

from PyQt5.QtWidgets import QMessageBox

from tango_access.gateway import ReadOnlyError
from tango_access.poller import attr_key, state_key


def humanize(name):
    """'actualSpeed' -> 'Actual speed'."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name.replace("_", " ")).strip()
    return text[:1].upper() + text[1:].lower() if text and not text.isupper() else text


def format_value(payload):
    value = payload.get("value")
    if value is None:
        return "-----"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        fmt = payload.get("format") or "%g"
        try:
            text = fmt % value
        except (TypeError, ValueError):
            text = "%g" % value
        return text.strip()
    if hasattr(value, "ndim"):
        if value.ndim >= 2:
            return "[%s image]" % "x".join(str(n) for n in value.shape)
        if value.ndim == 1:
            return "[%d values]" % len(value)
        value = value.item()
    if isinstance(value, (list, tuple)):
        return "[%d values]" % len(value)
    return str(value)


_SCOPES = weakref.WeakSet()                 # every Scope still alive (scopes_in: the pages of the tab layout)


def scopes_in(widget):
    """The scopes whose owner is `widget` or inside it (a page of the tab layout, ui/shell.py)."""
    found = []
    for scope in list(_SCOPES):
        owner = scope.owner
        if scope.released or owner is None:
            continue
        try:
            if owner is widget or widget.isAncestorOf(owner):
                found.append(scope)
        except (RuntimeError, TypeError):           # owner already deleted, or not a widget
            continue
    return found


class Scope(object):
    """What a page or a dialog gives to its widgets: the gateway, subscriptions
    that end with the page, and navigation."""

    def __init__(self, gateway, poller, navigator, owner=None):
        self.gateway = gateway
        self.poller = poller
        self.navigator = navigator
        self.owner = owner
        self._subs = []
        self._controls = []
        self._cleanup = []
        self.active = True                  # False: the page is hidden (another tab), nothing is read for it
        self.released = False
        gateway.on_read_only_changed(self._apply_read_only)
        _SCOPES.add(self)

    # ---- subscriptions ---------------------------------------------------
    def watch_state(self, device, callback):
        self._add(state_key(device), callback)

    def watch_attribute(self, device, attribute, callback):
        self._add(attr_key(device, attribute), callback)

    def _add(self, key, callback):
        self._subs.append((key, callback))
        if self.active:
            self.poller.subscribe(key, callback)

    def set_active(self, flag):
        """Pause (False) or resume (True) every reading of this page, e.g. when its tab is hidden."""
        flag = bool(flag)
        if flag == self.active or self.released:
            return
        self.active = flag
        for key, callback in self._subs:
            if flag:
                self.poller.subscribe(key, callback)
            else:
                self.poller.unsubscribe(key, callback)
        if flag:
            self.poller.refresh_now()

    def release(self):
        if self.released:
            return
        self.released = True
        if self.active:
            for key, callback in self._subs:
                self.poller.unsubscribe(key, callback)
        self._subs, self._controls = [], []
        self.gateway.off_read_only_changed(self._apply_read_only)
        for callback in self._cleanup:
            try:
                callback()
            except Exception:
                pass
        self._cleanup = []

    # ---- the read-only switch and the exclusive groups ---------------------
    def register_control(self, widget, help_text="", device=None):
        """A widget that can act on the beamline: disabled while read-only, and while
        an exclusive group (HU60 / HU256) locks its device."""
        widget.setProperty("help", help_text)
        self._controls.append((widget, device))
        self._refresh(widget, device)

    def _apply_read_only(self, flag):
        for widget, device in list(self._controls):
            try:
                self._refresh(widget, device)
            except RuntimeError:                       # widget already deleted
                self._controls.remove((widget, device))

    def _refresh(self, widget, device):
        help_text = widget.property("help") or ""
        if self.gateway.read_only:
            widget.setEnabled(False)
            widget.setToolTip("Read-only mode: disabled.\n" + help_text)
            return
        reason = self.gateway.blocked_reason(device) if device else None
        widget.setEnabled(not reason)
        widget.setToolTip(("Locked: %s\n" % reason if reason else "") + help_text)

    def on_release(self, callback):
        self._cleanup.append(callback)

    def status(self, text):
        bar = getattr(self.navigator, "statusBar", None)
        if bar is not None:
            bar().showMessage(text, 10000)

    # ---- acting ----------------------------------------------------------
    def _refused(self, parent, what):
        """True (after telling the operator) when nothing may be sent."""
        if self.gateway.read_only:
            QMessageBox.information(parent, "Read-only mode", "Read-only mode is on.\n%s was NOT sent." % what)
            return True
        return False

    def run_command(self, parent, device, name, argument=None, confirm=None, ask=True, show_errors=True):
        """Send a command after a confirmation (ask=False: at once, used by the STOP buttons).
        Errors are shown, never raised."""
        if self.gateway.read_only and not show_errors:
            return False
        if self._refused(parent, "Command %s to %s" % (name, device)):
            return False
        from acquisition import scan_guard             # no hand moves of the main chamber motors during a scan
        why = scan_guard.refusal(device, "Command %s to %s" % (name, device), command=name)
        if why:
            if show_errors:
                QMessageBox.information(parent, "A scan is running", why)
            return False
        if ask:
            question = "%s\n\nSend command  %s%s  to\n%s ?" % (
                confirm or "Are you sure ?", name, "" if argument in (None, "") else "(%s)" % argument, device)
            if QMessageBox.question(parent, "Confirm command", question,
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return False
        try:
            self.gateway.command(device, name, argument)
        except ReadOnlyError as exc:
            if show_errors:
                QMessageBox.information(parent, "Not sent", str(exc))
            return False
        except Exception as exc:
            if show_errors:
                QMessageBox.warning(parent, "Command failed", "%s / %s\n\n%s" % (device, name, exc))
            return False
        self.poller.refresh_now()
        return True

    def write(self, parent, device, attribute, value, confirm=None, current=None, unit=""):
        """Write a set-point. ALWAYS asks for confirmation first (default answer: No);
        nothing is sent before "Yes"."""
        if self._refused(parent, "%s/%s" % (device, attribute)):
            return False
        try:                                            # the motor limits typed by the staff (off by default)
            from config import motor_limits
            why = motor_limits.refusal(device, attribute, value)
        except ImportError:
            why = None
        if why:
            QMessageBox.warning(parent, "Outside the motor limits", why + "\n\n(Motor limits, staff mode)")
            return False
        from acquisition import scan_guard             # no hand moves of the main chamber motors during a scan
        why = scan_guard.refusal(device, "%s/%s = %s" % (device, attribute, value))
        if why:
            QMessageBox.information(parent, "A scan is running", why)
            return False
        unit = " %s" % unit if unit else ""
        lines = ["Change this value on the beamline?", "", "%s / %s" % (device, attribute), ""]
        if current is not None:
            lines.append("current value :  %s%s" % (current, unit))
        lines.append("new value       :  %s%s" % (value, unit))
        if confirm and confirm.strip().lower() not in ("are you sure ?", "are you sure?"):
            lines += ["", confirm]
        lines += ["", "Nothing is sent unless you answer Yes."]
        if QMessageBox.question(parent, "Confirm new value", "\n".join(lines),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return False
        try:
            self.gateway.write_attribute(device, attribute, value)
        except ReadOnlyError as exc:
            QMessageBox.information(parent, "Not sent", str(exc))
            return False
        except Exception as exc:
            QMessageBox.warning(parent, "Write failed", "%s/%s\n\n%s" % (device, attribute, exc))
            return False
        self.poller.refresh_now()
        return True

    def open_atk(self, parent, device):
        from runtime import atk
        try:
            self.status(atk.open_panel(device, self.gateway, atk.SETTINGS))
        except atk.AtkError as exc:
            QMessageBox.warning(parent, "ATKPanel", str(exc))
