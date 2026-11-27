#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Follow the scan running on the beamline NOW (COOX Map, SPEM..., or single analyser acquisitions) and show
it in the Data viewer. READ ONLY: real Tango, the Gateway forced read-only (nothing written, no command).
Started and stopped by the Data viewer (check box "Follow the beamline scan"); also usable alone:

    python tools/beamline_follow.py                  until Ctrl+C
    python tools/beamline_follow.py --until-pid 1234  ends when process 1234 (the viewer) ends
    python tools/beamline_follow.py --simulate       fake devices (checks this tool only)

See acquisition/follower.py. Messages: logs/beamline_follow.log
"""
from __future__ import print_function

import argparse
import logging
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.chdir(ROOT)

from acquisition import engine, livedata                                # noqa: E402
from acquisition.follower import BeamlineFollower                       # noqa: E402
from config import settings as settings_module                          # noqa: E402
from tango_access.gateway import Gateway                                # noqa: E402

LOG = os.path.join(ROOT, "logs", "beamline_follow.log")
STOP_FILE = "follower.stop"                             # written by the Data viewer to stop this follower


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--until-pid", type=int, default=0, help="stop when this process ends (the viewer)")
    parser.add_argument("--period", type=float, default=0.5, help="seconds between two readings (default 0.5)")
    parser.add_argument("--tango-host", default=None)
    parser.add_argument("--simulate", action="store_true")
    args = parser.parse_args(argv)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    logging.basicConfig(filename=LOG, level=logging.INFO, format="%(asctime)s %(message)s")
    log = logging.getLogger("antares.follow")

    def say(text):
        log.info(text)
        print(text)

    settings = settings_module.load([])
    config = engine.load_config()
    try:
        if args.simulate:
            from tango_access.backend_sim import SimBackend
            backend = SimBackend()
        else:
            from tango_access.backend_tango import TangoBackend
            backend = TangoBackend(args.tango_host or settings.get("tango_host") or None,
                                   settings.get("timeout_ms", 3000))
    except Exception as exc:                            # e.g. PyTango missing on this PC
        follower = BeamlineFollower(None, config, say=say)
        follower.message = "cannot connect to Tango: %s" % exc
        say(follower.message)
        status = dict(follower.status(), state="error")
        _write_status(status)
        return 2
    gateway = Gateway(backend, read_only=True, allow_unlock=False, log_read_errors=False)
    follower = BeamlineFollower(gateway, config, say=say)
    say("---- follower started (pid %d, read only, %s)" % (os.getpid(), backend.name))
    next_status = 0.0
    stop_flag = os.path.join(engine.LIVE_DIR, STOP_FILE)
    try:
        os.remove(stop_flag)                            # an old request must not stop this new follower
    except OSError:
        pass
    try:
        while True:
            if args.until_pid and not livedata.pid_alive(args.until_pid):
                say("the Data viewer has ended: stop")
                break
            if os.path.exists(stop_flag):               # the viewer's check box was unticked
                try:
                    os.remove(stop_flag)
                except OSError:
                    pass
                say("stop asked by the Data viewer")
                break
            started = time.time()
            try:
                follower.step()
            except Exception as exc:                    # one bad cycle never ends the follower
                say("cycle failed: %s: %s" % (type(exc).__name__, exc))
            if time.time() >= next_status:
                next_status = time.time() + 2.0
                follower.write_status()
            time.sleep(max(0.05, args.period - (time.time() - started)))
    except KeyboardInterrupt:
        say("stopped (Ctrl+C)")
    finally:
        follower.close()
    say("---- follower stopped")
    return 0


def _write_status(status):
    import json
    try:
        os.makedirs(engine.LIVE_DIR, exist_ok=True)
        with open(os.path.join(engine.LIVE_DIR, "follower.json"), "w", encoding="utf-8") as fh:
            json.dump(status, fh)
    except OSError:
        pass


if __name__ == "__main__":
    sys.exit(main())
