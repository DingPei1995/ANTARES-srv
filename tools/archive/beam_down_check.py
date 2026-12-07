"""Server test (2026-12-07): the beam is DOWN now - read the front end; the report proposes the beam-loss settings.

Run by tools/archive/test_beam_down.sh (double-click), in programs/python_control with site/ on the path. Nothing is sent to
the beamline (read only). It reads:

- the front end tdl-i12-m/vi/tdl.1: state, status, every attribute, and the attribute the beam watch reads as the ring
  current (config/acquisition.json beam_loss.front_end.current_attribute);
- the machine status ans/ca/machinestatus (current, functionMode, fillingMode): a second source of the ring current;
- VS.10 (the valve the beam watch closes) and the piezo stage i12-m-cx1/ex/pi (its state and attributes: what the
  scan's wait after a PI X / PI Y move reads; see CHANGELOG 2026-12-07);

then decides what the beam watch (acquisition/beam_watch.py) should know (decide() below) and prints it as a
PROPOSED change of config/acquisition.json beam_loss. Nothing is written on the server: the report is uploaded and the
change goes into config/acquisition.json on main.

Rules (decide):
- the beam is down when the ring currents read (front end, machine status) are below current_min_mA; the two
  disagree: nothing is proposed; no current read: the answer of the user (--beam-down yes/no from the .sh); not
  down: nothing is proposed;
- the front end's state at the beam down:
  * already in down_states: confirmed;
  * a state the front end also has when closed by hand (hand_states: CLOSE) or open (open_states): NOT added (a hand
    close must not count as a beam loss; an open front end with no beam is caught by the current);
  * any other state (DISABLE, FAULT, ALARM, ...): added to down_states;
- verified = true when the beam watch would have seen this beam down (the state in down_states, or the current read
  below current_min_mA by the front end itself).
ANTARES_TEST_SIMULATE=1: the simulation backend.
"""
import argparse
import json
import os
import socket
import sys
import time
import traceback

sys.path.insert(0, os.getcwd())                                 # Python Control's folder (the .sh starts here)
SIMULATE = os.environ.get("ANTARES_TEST_SIMULATE") == "1"
MACHINE = "ans/ca/machinestatus"
PIEZO = "i12-m-cx1/ex/pi"
HAND_STATES = ("CLOSE",)                                        # the front end closed by hand / CLOSE FRONT END


def short(value, n=300):
    text = " ".join(str(value).split())
    return text if len(text) <= n else text[:n] + " ..."


def as_number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def decide(spec, state, fe_current, machine_current, user_says_down=None):
    """What to write after this reading. spec: beam_watch.config_of(...). Returns a dict:
    beam_down (True / False / None = not known), source, down_states_add, verified, notes."""
    fe = spec["front_end"]
    limit = as_number(fe.get("current_min_mA"))
    down_states = {s.upper() for s in fe.get("down_states", [])}
    open_states = {s.upper() for s in fe.get("open_states", [])}
    state = (state or "").upper() or None
    out = {"beam_down": None, "source": None, "down_states_add": [], "verified": None, "notes": []}
    readings = [(name, c) for name, c in (("front end current", fe_current), ("machine status current",
                                                                             machine_current)) if c is not None]
    if limit is not None and readings:
        verdicts = {c < limit for _, c in readings}
        text = ", ".join("%s %.3f mA" % (name, c) for name, c in readings) + " (limit %g mA)" % limit
        if len(verdicts) > 1:                   # the two sources disagree: 
            out["notes"].append("the two ring currents DISAGREE (%s): nothing proposed; tell Claude which attribute "
                                "is the ring current" % text)
            out["source"] = text
            return out
        out["beam_down"], out["source"] = verdicts.pop(), text
    if out["beam_down"] is None and not out["notes"] and user_says_down is not None:
        out["beam_down"], out["source"] = bool(user_says_down), "the user's answer (no ring current read)"
    if out["beam_down"] is None:
        if not out["notes"]:
            out["notes"].append("no ring current read and no answer: not known whether the beam is down; nothing "
                                "proposed")
        return out
    if not out["beam_down"]:
        out["notes"].append("the beam is NOT down now (%s): nothing proposed; run this again during a beam down"
                            % out["source"])
        return out
    if state is None:
        out["notes"].append("the front end's state was not read: no state added")
    elif state in down_states:
        out["notes"].append("front end %s at the beam down: already a down state (confirmed)" % state)
    elif state in HAND_STATES:
        out["notes"].append("front end %s at the beam down: also its state when closed by hand, so NOT added (a hand "
                            "close must not pause scans); the ring current below %g mA catches this beam down"
                            % (state, limit))
    elif state in open_states:
        out["notes"].append("front end %s at the beam down: the state does not show it; the ring current below %g mA "
                            "catches it" % (state, limit))
    else:
        out["down_states_add"].append(state)
        out["notes"].append("front end %s at the beam down: ADDED to down_states" % state)
    by_state = state is not None and (state in down_states or state in out["down_states_add"])
    by_current = fe_current is not None and limit is not None and fe_current < limit
    out["verified"] = bool(by_state or by_current)
    if not out["verified"]:
        out["notes"].append("the beam watch would NOT have seen this beam down (state %s, front end current %s): "
                            "verified stays false; tell Claude" % (state, fe_current))
    return out


def read_all(gw, device, skip=()):
    """state, status, {attribute: value or 'NOT READ ...'}; printed."""
    print("\n=== %s" % device)
    state = status = None
    values = {}
    try:
        state, status = gw.read_state(device)
        state = str(state[0] if isinstance(state, (tuple, list)) else state).upper()
        print("state: %s" % state)
        print("status:\n    " + "\n    ".join(str(status).splitlines()))
    except Exception as exc:                                    # noqa: BLE001
        print("state NOT READ: %s" % short(exc))
    try:
        names = list(gw.list_attributes(device))
    except Exception as exc:                                    # noqa: BLE001
        print("attribute list NOT READ: %s" % short(exc))
        names = []
    for name in names:
        if str(name).lower() in ("state", "status") or name in skip:
            continue
        try:
            values[name] = gw.read_attribute(device, name)["value"]
            print("    %s = %s" % (name, short(values[name], 200)))
        except Exception as exc:                                # noqa: BLE001
            print("    %s NOT READ: %s" % (name, short(exc, 120)))
    return state, status, values


def read_one(gw, device, attribute):
    try:
        return as_number(gw.read_attribute(device, attribute)["value"])
    except Exception as exc:                                    # noqa: BLE001
        print("%s/%s NOT READ: %s" % (device, attribute, short(exc, 160)))
        return None


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--beam-down", choices=("yes", "no", ""), default="",
                        help="the user's answer, used only when no ring current is read")
    args = parser.parse_args(argv)

    from acquisition import beam_watch, engine
    from config import settings as settings_module
    from tango_access import gateway as gateway_module
    with open(os.path.join("data", "interface.json"), "r", encoding="utf-8") as fh:
        data = json.load(fh)
    settings = settings_module.load(["--simulate"] if SIMULATE else [])
    settings.update(read_only=True)
    gw = gateway_module.make_gateway(settings, data)
    gw.set_read_only(True)                                      # this test never writes to the beamline

    config = engine.load_config()
    spec = beam_watch.config_of(config)
    fe = spec["front_end"]
    print("=== Beam-loss settings now (config/acquisition.json beam_loss)")
    print("front_end: %s" % json.dumps(fe))
    print("verified: %s" % spec.get("verified"))

    state, status, values = read_all(gw, fe["device"])
    fe_current = None
    if fe.get("current_attribute"):
        fe_current = as_number(values.get(fe["current_attribute"])) if fe["current_attribute"] in values else \
            read_one(gw, fe["device"], fe["current_attribute"])
    print("ring current read by the beam watch (%s/%s): %s mA" % (fe["device"], fe.get("current_attribute"),
                                                                 fe_current if fe_current is not None else "NOT READ"))
    _, _, machine = read_all(gw, MACHINE)
    machine_current = as_number(machine.get("current"))
    shutter = config.get("beam_shutter", {}).get("device", "i12-m-cx0/vi/vs.10")
    read_all(gw, shutter)
    print("\n(piezo stage: what a SPEM's wait after a PI X / PI Y move reads; a state that never shows MOVING means "
          "the scan does not wait for the piezo to arrive)")
    read_all(gw, PIEZO)

    answer = {"yes": True, "no": False}.get(args.beam_down)
    result = decide(spec, state, fe_current, machine_current, answer)
    print("\n=== Decision")
    print("beam down: %s (%s)" % (result["beam_down"], result["source"]))
    for note in result["notes"]:
        print("- " + note)
    print("\n=== PROPOSED change to config/acquisition.json beam_loss (NOT applied here: upload this report)")
    if not result["beam_down"]:
        print("none (see the decision above)")
        return 0
    states = list(fe.get("down_states", [])) + result["down_states_add"]
    proposal = {"front_end": {"down_states": states}, "verified": bool(result["verified"]),
                "_checked": "%s %s at a beam down: front end %s, front end current %s mA, machine current %s mA%s" % (
                    socket.gethostname().split(".")[0], time.strftime("%Y-%m-%d %H:%M"), state, fe_current,
                    machine_current, "" if "functionMode" not in machine else
                    ", machine %s" % short(machine["functionMode"], 60))}
    print(json.dumps(proposal, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:                                           # noqa: BLE001 (the report says why)
        traceback.print_exc()
        sys.exit(1)
