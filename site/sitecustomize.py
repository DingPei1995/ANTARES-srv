"""What the beamline servers (srv12, srv11) need on top of the programs in programs/, applied at start-up.

run.sh puts this folder (alone) on PYTHONPATH, so Python imports this file before the program. The copies in
programs/ stay as they are upstream; when one of the modules below is imported, it is adjusted right after:

* runtime.atk, runtime.tango_tools (Python Control, also as used by the Beamtime Assistant): on Linux the
  Tango Java tools are started by the scripts of TangoRoot (``$TANGO_ROOT``, else ``/usr/Local/TangoRoot``,
  ``bin/linux/atkpanel``, ``jive``, ``astor``), read only with their own read-only option;
* tools.readonly_test (Python Control): WARNING_CATEGORIES, used but not defined upstream (ecd3d04), so the
  read-only test stopped at its first problem;
* config.settings (Python Control): the access switch (launchers/Access_switch.sh, ~/.antares_access, given by
  run.sh as ANTARES_ACCESS). ``write``, on Tango: the program starts with control enabled and its read-only
  switch can lock it again (``allow_unlock_in_ui``); every Set and command is confirmed and logged by Python
  Control as usual. Anything else: locked read only. ``--read-only`` on the command line always locks.
* beamtime_assistant.settings (the Beamtime Assistant): the same access switch. ``write``, on Tango: the
  assistant may act (``tango.read_only`` false, ``allow_unlock`` and ``agent_control_enabled`` true); every move
  and scan still goes through its safety checks and its approval queue in the window. Anything else: read only,
  agent control off, whatever its configs/assistant.json says. Its Motor positions card starts Python Control's own
  program through run.sh (``python_control.launch``: one window for both programs); its Data acquisition runs in its
  own process (2026-12-02: the scans use the connection of its Data storage), with the same access switch; its AI
  assistant card is hidden (``ui.ai_assistant`` false).
* tango_access.gateway (Python Control, also as used by the Beamtime Assistant): every command or write
  that fails, or is refused, is also written with its traceback to error_logs/write_errors_<date>.log of this
  repository (``ANTARES_ERROR_LOGS``: another folder), one file per day, shared by srv11 and srv12. Its day
  files of the hardware operations (OperationsLog, a week kept) go to operation_logs/ of this repository
  (``ANTARES_OPERATION_LOGS``: another folder) instead of each program's logs/operations/: one place for all.

* the NeXus files of Python Control's scans (one per scan, acquisition/nexus_file.py) are written on srv5 (the data
  storage's folder); when srv5 cannot be written, in test_data/ of this repository: ``ANTARES_NEXUS_FALLBACK`` is
  set to it unless already set.

Nothing else is written to disk and no other module is touched.
"""
import datetime
import importlib.abc
import importlib.machinery
import os
import shutil
import socket
import sys
import threading
import traceback

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _linux_script(tango_root, name):
    """The start script of a Tango Java tool (TangoRoot/bin/linux/<name>), else <name> on the PATH, or None."""
    if sys.platform == "win32" or not tango_root:
        return None
    script = os.path.join(tango_root, "bin", "linux", name)
    return script if os.access(script, os.X_OK) else shutil.which(name)


def _patch_atk(mod):
    if sys.platform == "win32" or not hasattr(mod, "command_line") or not hasattr(mod, "find_tango_root"):
        return
    mod.DEFAULT_ROOTS = list(dict.fromkeys(r for r in (os.environ.get("TANGO_ROOT"), "/usr/Local/TangoRoot") if r))
    mod.linux_script = _linux_script
    upstream_root, upstream_line = mod.find_tango_root, mod.command_line

    def find_tango_root(settings):
        try:
            return upstream_root(settings)
        except mod.AtkError:
            wanted = (settings or {}).get("tango_root") or ""
            for root in ([wanted] if wanted else mod.DEFAULT_ROOTS):
                if _linux_script(root, "atkpanel"):
                    return root
            raise

    def command_line(device, tango_root, read_only):
        script = _linux_script(tango_root, "atkpanel")
        if script:
            return [script] + (["-ro"] if read_only else []) + [device]
        return upstream_line(device, tango_root, read_only)

    mod.find_tango_root, mod.command_line = find_tango_root, command_line


def _patch_tango_tools(mod):
    if sys.platform == "win32" or not hasattr(mod, "command_line") or not hasattr(mod, "TOOLS"):
        return
    upstream_line = mod.command_line

    def command_line(tool, tango_root, read_only):
        script = _linux_script(tango_root, tool)
        if script:
            return [script] + ([mod.TOOLS[tool]["read_only_option"]] if read_only else [])
        return upstream_line(tool, tango_root, read_only)

    mod.command_line = command_line


def _patch_readonly_test(mod):
    if not hasattr(mod, "WARNING_CATEGORIES"):
        # problems that do not stop the interface from working (as srv12's former fix)
        mod.WARNING_CATEGORIES = ("INVALID_QUALITY", "CONFIG_ENCODING", "EXTRA_ATTRIBUTE_FAILED")


def _patch_settings(mod):
    if not (hasattr(mod, "load") and isinstance(getattr(mod, "DEFAULTS", None), dict)
            and "allow_unlock_in_ui" in mod.DEFAULTS):
        return                                        # not Python Control's config.settings
    upstream_load = mod.load

    def load(argv=None):
        settings = upstream_load(argv)
        forced = "--read-only" in (sys.argv[1:] if argv is None else argv)     # always wins
        if os.environ.get("ANTARES_ACCESS") == "write" and settings.get("backend") == "tango" and not forced:
            settings["read_only"] = False             # control enabled; the window's switch can lock it again
            settings["allow_unlock_in_ui"] = True
        else:
            settings["read_only"] = True              # locked
            settings["allow_unlock_in_ui"] = False
        return settings

    mod.load = load


def _patch_assistant_settings(mod):
    if not (hasattr(mod, "load") and isinstance(getattr(mod, "DEFAULTS", None), dict)
            and isinstance(mod.DEFAULTS.get("tango"), dict)):
        return                                        # not the Beamtime Assistant's settings
    upstream_load = mod.load

    def load(*args, **kwargs):
        settings = upstream_load(*args, **kwargs)
        tango = settings.setdefault("tango", {})
        if os.environ.get("ANTARES_ACCESS") == "write" and settings.get("backend") == "tango":
            tango.update(read_only=False, allow_unlock=True, agent_control_enabled=True)
        else:
            tango.update(read_only=True, allow_unlock=False, agent_control_enabled=False)
        # one window for both programs: Motor positions = Python Control's own program, started as its launchers do
        # (run.sh, detached; its single-instance rule brings an open one to the front). Data acquisition runs in the
        # Assistant (its Data storage connection), its gateway made by config.settings, patched above.
        pc = settings.setdefault("python_control", {})
        pc["launch"] = ["env", "-u", "ANTARES_DETACHED", "-u", "ANTARES_FOREGROUND", os.path.join(REPO, "run.sh"),
                        "control", "--tango"]
        settings.setdefault("ui", {})["ai_assistant"] = False      # hidden on the servers until it is opened
        return settings

    mod.load = load


# ---- error_logs/: failed or refused commands and writes ----------------------------------------------------
_write_lock = threading.Lock()


def error_log_folder():
    return os.environ.get("ANTARES_ERROR_LOGS") or os.path.join(REPO, "error_logs")


def _program():
    argv = [a for a in sys.argv if a] or ["python"]
    name = os.path.basename(argv[0])
    if name == "__main__.py":                         # python -m package
        name = os.path.basename(os.path.dirname(argv[0]))
    return " ".join([name] + argv[1:])


def log_write_error(what, exc, kind="FAILED", describe=None):
    """One entry in error_logs/write_errors_<date>.log; never raises (the program goes on as upstream)."""
    try:
        now = datetime.datetime.now()
        lines = ["%s %s %s %s" % (now.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3], kind, what,
                                  "| %s: %s" % (type(exc).__name__, str(exc).strip().replace("\n", " / ")))]
        lines.append("    where: %s pid %d, %s (%s)" % (socket.gethostname(), os.getpid(), _program(),
                                                         os.environ.get("ANTARES_ACCESS", "read")))
        if describe is not None:
            try:
                category, reason, text = describe(exc)
                lines.append("    tango: %s %s | %s" % (category, reason, " ".join(str(text).split())))
            except Exception:                         # noqa: BLE001
                pass
        if kind == "FAILED":
            tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).rstrip()
            lines += ["    " + line for line in tb.splitlines()]
        caller = [f for f in traceback.extract_stack()[:-1] if f.filename != __file__][-8:]
        if caller:                                    # who asked for the action (panel, scan, assistant)
            lines.append("    called from (innermost last):")
            lines += ["      %s:%d %s" % (f.filename, f.lineno, f.name) for f in caller]
        folder = error_log_folder()
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "write_errors_%s.log" % now.strftime("%Y-%m-%d"))
        with _write_lock, open(path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n\n")
    except Exception:                                 # noqa: BLE001
        pass


def operation_log_folder():
    return os.environ.get("ANTARES_OPERATION_LOGS") or os.path.join(REPO, "operation_logs")


def _patch_gateway(mod):
    cls = getattr(mod, "Gateway", None)
    if cls is None or not hasattr(cls, "_act") or getattr(cls, "_srv_error_log", False):
        return
    handler_class = getattr(mod, "OperationsLog", None)
    if handler_class is not None and hasattr(mod, "_operations_logger"):
        def _operations_logger(logger):            # all programs: operation_logs/ of this repository
            if not any(isinstance(h, handler_class) for h in logger.handlers):
                logger.addHandler(handler_class(operation_log_folder()))
            return logger

        mod._operations_logger = _operations_logger
    errors = getattr(mod, "errors", None)
    describe = getattr(errors, "describe", None)
    refused = tuple(c for c in (getattr(mod, "ReadOnlyError", None), getattr(mod, "InterlockError", None)) if c)
    upstream_act, upstream_emergency = cls._act, cls.emergency_command

    def note(what, exc):
        log_write_error(what, exc, "REFUSED" if refused and isinstance(exc, refused) else "FAILED", describe)

    def _act(self, what, call, device=None):
        try:
            return upstream_act(self, what, call, device)
        except Exception as exc:
            note(what, exc)
            raise

    def emergency_command(self, device, name, reason):
        try:
            return upstream_emergency(self, device, name, reason)
        except Exception as exc:
            note("EMERGENCY %s: command %s/%s()" % (reason, device, name), exc)
            raise

    cls._act, cls.emergency_command, cls._srv_error_log = _act, emergency_command, True


PATCHES = {
    "runtime.atk": _patch_atk,
    "runtime.tango_tools": _patch_tango_tools,
    "tools.readonly_test": _patch_readonly_test,
    "config.settings": _patch_settings,
    "beamtime_assistant.settings": _patch_assistant_settings,
    "tango_access.gateway": _patch_gateway,
}


class _Loader(importlib.abc.Loader):
    def __init__(self, inner, patch):
        self.inner, self.patch = inner, patch

    def create_module(self, spec):
        return self.inner.create_module(spec)

    def exec_module(self, module):
        self.inner.exec_module(module)
        self.patch(module)


class _Finder(importlib.abc.MetaPathFinder):
    """Finds the modules of PATCHES as usual and wraps their loader."""

    def find_spec(self, name, path=None, target=None):
        if name not in PATCHES:
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path, target)
        if spec is None or spec.loader is None or not hasattr(spec.loader, "exec_module"):
            return spec
        spec.loader = _Loader(spec.loader, PATCHES[name])
        return spec


if os.environ.get("ANTARES_SRV12_PATCHES", "1") != "0":
    sys.meta_path.insert(0, _Finder())
    # the NeXus file of every scan of Python Control's Data acquisition (acquisition/nexus_file.py) is written on
    # srv5; when srv5 cannot be written, here: test_data/ of this repository (copied to srv5 after the scan)
    os.environ.setdefault("ANTARES_NEXUS_FALLBACK", os.path.join(REPO, "test_data"))
