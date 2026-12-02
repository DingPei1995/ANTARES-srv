#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
READ-ONLY probe of the TCP server inside GenAcqTE.vi (direct acquisition mode, acquisition/mbs_tcp.py).
Answers the open points of the direct mode (ANTARES-srv docs/python_control/ACQUISITION_MODES_CN.md, test list D1-D6) without
changing anything on the analyser: it never sends SET, START, STOP or DET_OFF.

    python tools/mbs_tcp_probe.py                  ports listening? then GET * (all parameters)
    python tools/mbs_tcp_probe.py --image          also ACTION GET_IMAGE: header of the data socket, image size
    python tools/mbs_tcp_probe.py --key command    try the JSON key "command" instead of "cmd"
    python tools/mbs_tcp_probe.py --host 127.0.0.1 --ports 1234 1235 1236

GET_IMAGE only copies the image that the analyser holds (it does not start an acquisition); it is still
an ACTION of the server, hence the separate option.
Result: logs/mbs_tcp_probe/probe_<time>.log (+ probe_latest.log), also printed.
"""
from __future__ import print_function

import argparse
import json
import os
import socket
import struct
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from acquisition import engine, mbs_tcp                      # noqa: E402

OUT = os.path.join(ROOT, "logs", "mbs_tcp_probe")


def main():
    cfg = engine.load_config().get("direct", {})
    ports = cfg.get("ports", {})
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default=cfg.get("host", "127.0.0.1"))
    parser.add_argument("--ports", nargs=3, type=int,
                        default=[ports.get("command", 1234), ports.get("data", 1235), ports.get("live", 1236)])
    parser.add_argument("--key", default=cfg.get("command_key", "cmd"), help="JSON key of the command")
    parser.add_argument("--image", action="store_true", help="also ACTION GET_IMAGE (copies the image, starts nothing)")
    args = parser.parse_args()

    os.makedirs(OUT, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    lines = []

    def say(text=""):
        print(text)
        lines.append(text)

    say("GenAcqTE.vi TCP probe (read only), %s, host %s, ports %s, key %r" % (stamp, args.host, args.ports, args.key))
    say("1. Which ports listen (no data sent)")
    open_ports = []
    for name, port in zip(("command", "data", "live"), args.ports):
        try:
            s = socket.create_connection((args.host, port), timeout=2)
            s.close()
            open_ports.append(port)
            say("   %-8s %5d  LISTENING" % (name, port))
        except OSError as exc:
            say("   %-8s %5d  closed (%s)" % (name, port, exc))
    if args.ports[0] not in open_ports:
        say("=> no TCP server: GenAcqTE.vi runs with its Tango interface, or is not running. Test D1 of the list.")
        return finish(lines, stamp)

    client = mbs_tcp.MbsTcpClient(dict(cfg, host=args.host, command_key=args.key,
                                       ports={"command": args.ports[0], "data": args.ports[1], "live": args.ports[2]},
                                       use_data_socket=args.ports[1] in open_ports,
                                       use_live_socket=args.ports[2] in open_ports))
    say("2. GET * (all parameters)")
    raw = None
    try:
        with client._lock:                                   # the raw reply, to see its form
            client.connect()
            client._cmd.sendall((json.dumps({args.key: "GET", "id": 1, "values": "*"}) + "\r\n").encode())
            raw = client._read_line(client._cmd, 5.0)
        say("   raw reply (first 1500 characters):")
        say("   " + raw[:1500])
        reply = json.loads(raw.replace("\\", "/"))
        values = mbs_tcp.parse_values(reply if isinstance(reply, dict) else {"values": reply})
        say("   error in reply: %s" % mbs_tcp.reply_error(reply if isinstance(reply, dict) else {}))
        say("   %d parameters understood:" % len(values))
        for k in sorted(values, key=str.lower):
            v = values[k]
            text = repr(v) if not isinstance(v, list) or len(v) < 12 else "%r ... (%d values)" % (v[:6], len(v))
            say("      %-14s %s" % (k, text))
        known = set(v.lower() for v in mbs_tcp.DEFAULT_PARAMETERS.values())
        missing = sorted(p for p in mbs_tcp.DEFAULT_PARAMETERS.values() if p.lower() not in
                         set(k.lower() for k in values))
        extra = sorted(k for k in values if k.lower() not in known)
        say("   parameters of mbs_tcp.py NOT in the reply: %s" % (", ".join(missing) or "none"))
        say("   parameters in the reply unknown to mbs_tcp.py: %s" % (", ".join(extra) or "none"))
        state = values.get("state")
        say("   state = %r -> %s" % (state, cfg.get("state_values", mbs_tcp.DEFAULT_STATES).get(str(state), str(state))))
    except Exception as exc:
        say("   FAILED: %s" % exc)
        if raw:
            say("   raw: %r" % raw[:400])
        say("=> if the reply says unknown keyword, try --key command (test D2)")

    if args.image:
        say("3. ACTION GET_IMAGE and the data-socket header")
        try:
            image, header = client.get_image()
            shape = getattr(image, "shape", (len(image), len(image[0]) if image else 0))
            say("   header: %s" % header)
            say("   image %s, sum %s" % (list(shape), float(image.sum()) if hasattr(image, "sum") else "?"))
            say("   => width = %d, height = %d: rows of the image are %s" % (
                header["width"], header["height"], "the slices (angles) if height = NoSlices"))
        except Exception as exc:
            say("   FAILED: %s" % exc)
            try:
                peek = client._data.recv(64, socket.MSG_PEEK) if client._data else b""
                say("   first bytes on the data socket: %s" % " ".join(
                    "%08x" % w for w in struct.unpack(">%dI" % (len(peek) // 4), peek[:len(peek) // 4 * 4])))
            except Exception:
                pass
    client.close()
    return finish(lines, stamp)


def finish(lines, stamp):
    text = "\n".join(lines) + "\n"
    for name in ("probe_%s.log" % stamp, "probe_latest.log"):
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as fh:
            fh.write(text)
    print("\nwritten: %s" % os.path.join(OUT, "probe_%s.log" % stamp))
    return 0


if __name__ == "__main__":
    sys.exit(main())
