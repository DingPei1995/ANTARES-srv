#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Finds WHERE PyTango fails on the latin-1 texts (units "°", "µm") of the SOLEIL servers, read-only.

    python tools/encoding_probe.py                                  default attribute below
    python tools/encoding_probe.py i12-m-c04/op/mono1 alpha

Runs the same six read-only calls twice, in two separate Python processes:
  A. ORBnativeCharCodeSet not set (omniORB default)
  B. ORBnativeCharCodeSet=UTF-8 (what tango_access/backend_tango.py now sets)
Calls: get_attribute_config, attribute_query, attribute_list_query_ex, get_attribute_list,
read_attribute, read_attributes. For each: OK + the unit / value, or the exception and the raw bytes.
Nothing is written, no command is sent. Output also in logs/encoding_probe_latest.log.
"""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEVICE, ATTRIBUTE = "i12-m-cx1/prep/prevac_mt_r1", "position"


def child(device, attribute):
    import tango
    proxy = tango.DeviceProxy(device)
    proxy.set_timeout_millis(5000)
    calls = [
        ("get_attribute_config", lambda: repr(proxy.get_attribute_config(attribute).unit)),
        ("attribute_query", lambda: repr(proxy.attribute_query(attribute).unit)),
        ("attribute_list_query_ex", lambda: "%d attributes" % len(proxy.attribute_list_query_ex())),
        ("get_attribute_list", lambda: "%d names" % len(proxy.get_attribute_list())),
        ("read_attribute", lambda: repr(proxy.read_attribute(attribute).value)),
        ("read_attributes", lambda: repr(proxy.read_attributes([attribute])[0].value)),
    ]
    out = {"pytango": tango.__version__, "ORBnativeCharCodeSet": os.environ.get("ORBnativeCharCodeSet", "-")}
    for name, call in calls:
        try:
            out[name] = "OK      " + call()
        except Exception as exc:
            raw = getattr(exc, "object", None)
            extra = ""
            if isinstance(raw, (bytes, bytearray)):
                extra = "   raw bytes %r = latin-1 %r" % (bytes(raw)[:40], bytes(raw)[:40].decode("latin-1"))
            out[name] = "FAILED  %s: %s%s" % (type(exc).__name__, " ".join(str(exc).split())[:160], extra)
    print(json.dumps(out))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--child":
        child(sys.argv[2], sys.argv[3])
        return 0
    device = sys.argv[1] if len(sys.argv) > 1 else DEVICE
    attribute = sys.argv[2] if len(sys.argv) > 2 else ATTRIBUTE
    lines = ["Encoding probe %s   %s/%s   TANGO_HOST=%s" % (time.strftime("%Y-%m-%d %H:%M:%S"), device, attribute,
                                                            os.environ.get("TANGO_HOST", "-"))]
    for label, value in (("A. ORBnativeCharCodeSet not set", None), ("B. ORBnativeCharCodeSet=UTF-8", "UTF-8")):
        env = dict(os.environ)
        env.pop("ORBnativeCharCodeSet", None)
        if value:
            env["ORBnativeCharCodeSet"] = value
        proc = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", device, attribute], env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        text = proc.stdout.decode("utf-8", "replace").strip()
        lines += ["", label]
        try:
            result = json.loads(text.splitlines()[-1])
            for key, val in result.items():
                lines.append("  %-24s %s" % (key, val))
        except Exception:
            lines.append("  (no result) " + text[-800:])
    text = "\n".join(lines) + "\n"
    print(text)
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    with open(os.path.join(ROOT, "logs", "encoding_probe_latest.log"), "w", encoding="utf-8") as fh:
        fh.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
