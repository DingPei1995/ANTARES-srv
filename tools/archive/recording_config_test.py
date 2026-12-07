"""Server test (2026-12-07): the recording configurations of the SOLEIL data recorder, and the whole Tango database -
READ ONLY. Run by tools/test_recording_config.sh (double-click).

Why: the card Data format of Data acquisition chooses what the NeXus file records about the beamline. COOX's
RecordingManager (storage/management/recordingmanager.1) has "recording configurations" and "schemas" (Jive) that
said which devices were recorded; the ScanServer could record any attribute of the database. This test reads:

  1. the RecordingManager in FULL: device and class properties (every line), every attribute (configuration and its
     whole value, long texts and lists not cut), every command with its argument descriptions, and the output of its
     read-only commands (void argument, a name that only reads: Get... / List... / Read... / Is... / Has...);
  2. the same for every other device of the storage domain (storage/*/*: TangoRecorder, FileTransfer,
     NexusExtractor, FSMonitor, ProjectManager...);
  3. the files and folders those values name (configurations, schemas, XML): listed, and the text files shown
     (read only, the first 400 lines) when this server can read them;
  4. the database: every domain and family with its number of devices (exported or not);
  5. the Tango library of the WHOLE database (every domain but dserver; tools/lib/tango_scan.py), so that the
     window Data format offers every device and attribute as Jive does: <out>.json.gz.

Nothing is written to any device; no command that changes anything is sent.
"""
import argparse
import fnmatch
import os
import re
import sys
import time
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import tango_lib                                                # noqa: E402
import tango_scan                                               # noqa: E402

RECORDING_MANAGER = "storage/management/recordingmanager.1"
READ_COMMAND = re.compile(r"^(get|list|read|is|has|show|describe|dump)", re.I)
CHANGES = re.compile(r"(set|start|stop|abort|load|save|delete|remove|create|reset|init|write|apply|select|switch|"
                     r"change|add|clear|kill|restart|move|send|update|copy|rename|lock|unlock|open|close|record|"
                     r"pause|resume|purge|flush|edit|import|export)", re.I)
TEXT_LIMIT = 200000                                             # characters of one value printed (in practice: all)
PATH = re.compile(r"(/[A-Za-z0-9_.@+\-]+(?:/[A-Za-z0-9_.@+\-]*)+)")
HINTS = ("config", "schema", "xml", "recording", "template", "nexus", "profile")


def text_of(value, indent="      "):
    """A value in full (lists one item per line)."""
    if isinstance(value, (list, tuple)):
        if not value:
            return "[]"
        return "\n".join("%s[%d] %s" % (indent, i, text_of(v, indent)) for i, v in enumerate(value)).lstrip()
    shape = getattr(value, "shape", None)
    if shape is not None and hasattr(value, "tolist"):
        if getattr(value, "size", 0) > 5000:
            return "array %s %s (too large: first 50 %s)" % (list(shape), getattr(value, "dtype", ""),
                                                              value.ravel()[:50].tolist())
        return text_of(value.tolist(), indent)
    if isinstance(value, bytes):
        value = value.decode("latin-1")
    text = str(value)
    return text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT] + " ... (%d characters)" % len(text)


def full_device(db, make_proxy, name, out, run_reads=True):
    """Part 1 / 2: everything about one device, printed. Returns the texts seen (to look for files)."""
    seen = []
    out("\n" + "=" * 110)
    out("DEVICE %s" % name)
    try:
        info = db.get_device_info(name)
        out("  class %s, server %s, host %s, exported %s, started %s" % (
            getattr(info, "class_name", "?"), getattr(info, "ds_full_name", "?"), getattr(info, "host", "?"),
            getattr(info, "exported", "?"), getattr(info, "started_date", "?")))
        cls = getattr(info, "class_name", None)
    except Exception as exc:                                    # noqa: BLE001
        out("  device info: %s" % tango_scan._err(exc))
        cls = None
    for kind, names_of, values_of in (
            ("device property", lambda: db.get_device_property_list(name, "*"),
             lambda props: db.get_device_property(name, props)),
            ("class property (%s)" % cls, lambda: db.get_class_property_list(cls) if cls else [],
             lambda props: db.get_class_property(cls, props))):
        try:
            props = list(names_of())
            values = values_of(props) if props else {}
            out("  -- %d %s(s)" % (len(props), kind))
            for prop in props:
                lines = [str(v) for v in values.get(prop, [])]
                seen.extend(lines)
                out("    %s:" % prop)
                for line in lines:
                    out("        %s" % line)
        except Exception as exc:                                # noqa: BLE001
            out("  %s: %s" % (kind, tango_scan._err(exc)))
    try:
        proxy = make_proxy(name)
        proxy.set_timeout_millis(5000)
        out("  State %s" % proxy.state())
        status = str(proxy.status())
        seen.append(status)
        out("  Status:\n        %s" % status.replace("\n", "\n        "))
    except Exception as exc:                                    # noqa: BLE001
        out("  NOT ANSWERING: %s" % tango_scan._err(exc))
        return seen
    try:
        attrs = list(proxy.get_attribute_list())
    except Exception as exc:                                    # noqa: BLE001
        out("  attribute list: %s" % tango_scan._err(exc))
        attrs = []
    out("  -- %d attribute(s)" % len(attrs))
    for attr in attrs:
        try:
            conf = tango_scan._config(proxy.get_attribute_config(attr))
            head = "%s  [%s %s %s%s]" % (attr, conf["type"], conf["format"], conf["writable"],
                                        (", unit " + conf["unit"]) if conf["unit"] not in ("", "No unit") else "")
            if conf["description"] and conf["description"] != "No description":
                head += "  -- %s" % conf["description"]
        except Exception as exc:                                # noqa: BLE001
            head = "%s  [configuration not read: %s]" % (attr, tango_scan._err(exc))
        if attr.lower() in ("state", "status"):
            out("    " + head)
            continue
        try:
            value = proxy.read_attribute(attr).value
            text = text_of(value)
            seen.append(text)
            out("    %s =\n        %s" % (head, text.replace("\n", "\n        ")))
        except Exception as exc:                                # noqa: BLE001
            out("    %s = NOT READ: %s" % (head, tango_scan._err(exc)))
    try:
        cmds = list(proxy.command_list_query())
    except Exception as exc:                                    # noqa: BLE001
        out("  command list: %s" % tango_scan._err(exc))
        cmds = []
    out("  -- %d command(s)" % len(cmds))
    reads = []
    for cmd in cmds:
        out("    %s(%s: %s) -> %s: %s" % (cmd.cmd_name, cmd.in_type, cmd.in_type_desc, cmd.out_type,
                                          cmd.out_type_desc))
        void = str(cmd.in_type).split(".")[-1] in ("DevVoid", "0")
        if void and READ_COMMAND.match(cmd.cmd_name) and not CHANGES.search(READ_COMMAND.sub("", cmd.cmd_name)):
            reads.append(cmd.cmd_name)
    if run_reads and reads:
        out("  -- the read-only commands (void argument, a name that only reads), their answers:")
        for cmd in reads:
            try:
                answer = proxy.command_inout(cmd)
                text = text_of(answer)
                seen.append(text)
                out("    %s() ->\n        %s" % (cmd, text.replace("\n", "\n        ")))
            except Exception as exc:                            # noqa: BLE001
                out("    %s() -> ERROR %s" % (cmd, tango_scan._err(exc)))
    return seen


def show_files(texts, out):
    """Part 3: the files / folders named in the texts that look like configurations, read only."""
    paths = []
    for text in texts:
        for path in PATH.findall(str(text)):
            path = path.rstrip("/.")
            if path not in paths and len(path) > 3:
                paths.append(path)
    out("\n" + "=" * 110)
    out("FILES AND FOLDERS NAMED by the storage devices (%d paths; read only)" % len(paths))
    for path in paths:
        exists = os.path.exists(path)
        hint = any(h in path.lower() for h in HINTS)
        out("  %s  %s" % (path, ("EXISTS here" if exists else "not on this server")))
        if not exists:
            continue
        try:
            if os.path.isdir(path):
                names = sorted(os.listdir(path))
                out("    folder, %d entries%s" % (len(names), ": " if names else ""))
                for entry in names[:200]:
                    full = os.path.join(path, entry)
                    try:
                        size = os.path.getsize(full)
                        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(full)))
                    except OSError:
                        size, when = -1, "?"
                    out("      %-60s %10d  %s%s" % (entry, size, when, "/" if os.path.isdir(full) else ""))
                    if hint and entry.lower().endswith((".xml", ".json", ".conf", ".cfg", ".txt", ".properties",
                                                        ".yaml", ".yml", ".ini")) and 0 <= size < 2000000:
                        show_text(full, out)
            elif hint and os.path.getsize(path) < 2000000:
                show_text(path, out)
        except OSError as exc:
            out("    not readable: %s" % exc)


def show_text(path, out, lines=400):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            content = fh.readlines()
    except OSError as exc:
        out("        (%s not readable: %s)" % (path, exc))
        return
    out("        ---- %s (%d lines%s)" % (path, len(content), ", the first %d" % lines if len(content) > lines else ""))
    for line in content[:lines]:
        out("        | " + line.rstrip("\n"))


def domains(db, out):
    """Part 4: every domain / family of the database and its number of devices. Returns the domains."""
    out("\n" + "=" * 110)
    out("THE DATABASE: domains and families (exported or not)")
    try:
        names = list(db.command_inout("DbGetDeviceWideList", "*"))
    except Exception as exc:                                    # noqa: BLE001
        out("  DbGetDeviceWideList: %s" % tango_scan._err(exc))
        try:
            names = list(db.get_device_exported("*"))
        except Exception as exc2:                               # noqa: BLE001
            out("  get_device_exported: %s" % tango_scan._err(exc2))
            names = []
    counts = {}
    for name in names:
        parts = str(name).lower().split("/")
        if len(parts) == 3:
            counts.setdefault(parts[0], {}).setdefault(parts[1], 0)
            counts[parts[0]][parts[1]] += 1
    out("  %d devices, %d domains" % (len(names), len(counts)))
    for domain in sorted(counts):
        out("  %-28s %5d   %s" % (domain, sum(counts[domain].values()),
                                 ", ".join("%s %d" % kv for kv in sorted(counts[domain].items()))))
    return sorted(counts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, help="the library of the whole database: <path>.json.gz")
    parser.add_argument("--max-seconds", type=float, default=1500.0)
    parser.add_argument("--timeout-ms", type=int, default=1500)
    args = parser.parse_args(argv)
    if os.environ.get("ANTARES_TEST_SIMULATE") == "1":
        sim = tango_scan._Sim()
        db, make_proxy = sim, sim.proxy
        sim.get_device_exported = lambda pattern: sim.command_inout("", pattern)
    else:
        import tango
        db, make_proxy = tango.Database(), tango.DeviceProxy

    def out(text=""):
        print(text, flush=True)
    start = time.time()
    out("=== 1. The RecordingManager (recording configurations, schemas)")
    texts = full_device(db, make_proxy, RECORDING_MANAGER, out)
    out("\n=== 2. The other devices of the storage domain")
    try:
        storage = sorted(set(db.command_inout("DbGetDeviceWideList", "storage/*/*")))
    except Exception as exc:                                    # noqa: BLE001
        out("  DbGetDeviceWideList storage/*/*: %s" % tango_scan._err(exc))
        storage = []
    out("  %d device(s): %s" % (len(storage), ", ".join(storage)))
    for name in storage:
        if name.lower() != RECORDING_MANAGER:
            texts += full_device(db, make_proxy, name, out)
    out("\n=== 3. Files")
    show_files(texts, out)
    out("\n=== 4. The database")
    found = domains(db, out)
    out("\n=== 5. The Tango library of the whole database (every domain but dserver: as Jive)")
    patterns = ["%s/*/*" % d for d in found if d != "dserver"] or ["*/*/*"]
    lib = tango_scan.scan(db, make_proxy, patterns, max(60.0, args.max_seconds - (time.time() - start)),
                          args.timeout_ms, log=out, values=True)
    if os.environ.get("ANTARES_TEST_SIMULATE") == "1":
        lib["meta"]["simulated"] = True
    tango_lib.save(lib, args.out)
    lib["meta"]["file"] = args.out
    out("\nWRITTEN: %s (%.1f MB)" % (args.out, os.path.getsize(args.out) / 1e6))
    out("\n".join(tango_lib.summary(lib)))
    out("\ntotal %.0f s" % (time.time() - start))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:                                           # noqa: BLE001 (the report says why)
        traceback.print_exc()
        sys.exit(1)
