"""What the beamline servers (srv12, srv11) need on top of the programs in programs/, applied at start-up.

run.sh puts this folder (alone) on PYTHONPATH, so Python imports this file before the program. The copies in
programs/ stay as they are upstream; when one of the modules below is imported, it is adjusted right after:

* runtime.atk, runtime.tango_tools (Python Control, also its copy inside the Beamtime Assistant): on Linux the
  Tango Java tools are started by the scripts of TangoRoot (``$TANGO_ROOT``, else ``/usr/Local/TangoRoot``,
  ``bin/linux/atkpanel``, ``jive``, ``astor``), read only with their own read-only option;
* tools.readonly_test (Python Control): WARNING_CATEGORIES, used but not defined upstream (ecd3d04), so the
  read-only test stopped at its first problem;
* config.settings (Python Control): the access switch (launchers/Access_switch.sh, ~/.antares_access, given by
  run.sh as ANTARES_ACCESS). ``write``, on Tango: the program starts with control enabled and its read-only
  switch can lock it again (``allow_unlock_in_ui``); every Set and command is confirmed and logged by Python
  Control as usual. Anything else: locked read only. ``--read-only`` on the command line always locks.

Nothing is written to disk and no other module is touched.
"""
import importlib.abc
import importlib.machinery
import os
import shutil
import sys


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


PATCHES = {
    "runtime.atk": _patch_atk,
    "runtime.tango_tools": _patch_tango_tools,
    "tools.readonly_test": _patch_readonly_test,
    "config.settings": _patch_settings,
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
