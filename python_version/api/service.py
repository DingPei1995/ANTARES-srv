# -*- coding: utf-8 -*-
"""
What an agent (or any program) may ask. Used by both the HTTP API
(api/http_server.py) and the MCP server (mcp_server/server.py).

Safety rules for agents, on top of the Gateway's read-only switch:
1. Only devices that appear in the interface can be addressed.
2. Acting needs BOTH  read_only = false  AND  agent_control_enabled = true.
3. An agent can only send a command that the interface offers for that
   device, and only write an attribute the interface marks as a set-point.
"""
import os
from concurrent.futures import ThreadPoolExecutor

from tango_access.gateway import ReadOnlyError


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ApiError(Exception):
    def __init__(self, message, status=400):
        super(ApiError, self).__init__(message)
        self.status = status


class Service(object):
    def __init__(self, gateway, data, settings, scans=None, presets=None, emergency=None):
        self.gateway, self.data, self.settings = gateway, data, settings
        self._layout = None
        if scans is None:                               # e.g. the MCP server: its own scan manager
            from acquisition.engine import ScanManager
            scans = ScanManager(gateway)
        self.scan_manager = scans
        if presets is None:
            from acquisition.presets import PresetManager
            presets = PresetManager(gateway)
        self.preset_manager = presets
        if emergency is None:
            from runtime.emergency import EmergencyManager
            emergency = EmergencyManager(gateway, presets, scans)
        self.emergency_manager = emergency
        self.commands, self.setpoints, self.devices = {}, {}, {}
        entries = [d for e in data["equipment"].values() for d in e["devices"]]
        entries += [d for s in data["screens"].values() for d in s["devices"]]
        entries += list(data.get("devices", {}).values())
        for entry in entries:
            key = entry["device"].lower()
            self.devices[key] = entry["device"]
            self.commands.setdefault(key, {}).update({c["name"].lower(): c["name"] for c in entry["commands"]})
            self.setpoints.setdefault(key, {}).update(
                {a["name"].lower(): a["name"] for a in entry["attrs"] if a["editable"]})

    # ---- description (no Tango access) -----------------------------------
    def status(self):
        backend = self.gateway.backend
        return {"backend": backend.name, "tango_host": backend.host,
                "tango_host_source": getattr(backend, "host_source", ""),
                "failing_reads": len(self.gateway.read_errors()),
                "read_only": self.gateway.read_only,
                "agent_control_enabled": bool(self.settings.get("agent_control_enabled")),
                "agents_can_act": self._can_act(),
                "equipment": len(self.data["equipment"]),
                "panels": [p["id"] for p in self._resolved()["panels"]],
                "scans": sorted(self.scan_manager.scans), "scan_state": self.scan_manager.status()["state"],
                "acquisition_mode": self.scan_manager.config.get("_mode", {}).get("mode")}

    # ---- panels (config/layout.json) -------------------------------------
    def _resolved(self):
        if self._layout is None:
            from config import layout as layout_config
            self._layout = layout_config.resolve(self.data)
        return self._layout

    def panels(self):
        """The panels of the main panel, in the order of their push buttons."""
        from config import layout as layout_config
        return [{"id": p["id"], "title": p["title"], "description": p["description"], "kind": p["kind"],
                 "staff_only": p["staff"], "devices": sum(layout_config.count(g) for g in p["groups"])}
                for p in self._resolved()["panels"]]

    def panel(self, panel_id):
        """One panel: its groups with the devices, what can be read, set and commanded."""
        found = self.layout(str(panel_id).lower())
        return found[0]

    # ---- scans -----------------------------------------------------------
    def scans(self):
        """The scans with their parameters (types, defaults)."""
        return self.scan_manager.describe()

    def scan_status(self):
        return self.scan_manager.status()

    def dry_run_actions(self, last=200):
        """Every action of the last dry run (scan_dry_run / scan_list with dry_run), newest last. Dry runs no
        longer go to the Data viewer: this is where their list is."""
        lines = self.scan_manager.dry_run_actions()
        return {"file": self.scan_manager.dry_run_list(), "count": len(lines),
                "lines": lines[-int(last):] if last else lines}

    def beamline_scan(self):
        """What runs on the beamline: the ScanServer state (busy = a scan this program did not start, e.g. from
        COOX; scans of this program are then refused), and the state of the Data viewer's read-only follower
        ('Follow the beamline scan'), if it runs. Read only."""
        out = self.scan_manager.beamline_scan()
        from acquisition import engine, livedata
        try:
            import json
            with open(os.path.join(engine.LIVE_DIR, "follower.json"), "r", encoding="utf-8") as fh:
                follower = json.load(fh)
            out["follower"] = follower if livedata.pid_alive(follower.get("pid")) or follower.get("state") == "error" \
                else {"state": "not running"}
        except (OSError, ValueError):
            out["follower"] = {"state": "not running"}
        return out

    def analyser_readings(self, image=False):
        """Everything the Analyser page shows, read now (reading only), grouped as on the front panel of
        GenAcqTE.vi: acquisition, region parameters, deflectors, detector window and parameters, scales,
        lists. image=True adds the image now: shape (slices x energy steps), axes, total, EDC."""
        from acquisition import analyser_readout
        return analyser_readout.read_all(self.gateway, self.scan_manager.config,
                                         with_image=str(image).lower() in ("1", "true", "yes"))

    def acquisition_mode(self):
        """How the analyser is driven and where the data go: mode 'tango' (GenAcqTE.vi as the Tango device,
        NeXus on the server through the RecordingManager) or 'direct' (TCP server of GenAcqTE.vi, files on
        this PC), the recording settings, and what the A1Soft files say GenAcqTE.vi starts with. Read only;
        the mode is changed in config/acquisition.json (acquisition_mode) and needs a restart."""
        return self.scan_manager.mode()

    def scan_start(self, scan_id, parameters=None, dry_run=True):
        """dry_run=True lists the actions and sends nothing (always allowed)."""
        from acquisition.engine import ScanError
        if not dry_run:
            self._require_control("Scan %s" % scan_id)
        try:
            return self.scan_manager.start(scan_id, parameters or {}, dry_run=bool(dry_run))
        except ReadOnlyError as exc:
            raise ApiError(str(exc), 403)
        except ScanError as exc:
            raise ApiError(str(exc), 400)

    def scan_list_start(self, steps, dry_run=True):
        """The custom scan list: steps = [{"scan": id, "parameters": {...}}, ...], run in order."""
        from acquisition.engine import ScanError
        if not dry_run:
            self._require_control("Scan list")
        try:
            return self.scan_manager.start_queue(steps or [], dry_run=bool(dry_run))
        except ReadOnlyError as exc:
            raise ApiError(str(exc), 403)
        except ScanError as exc:
            raise ApiError(str(exc), 400)

    def scan_control(self, action):
        if action not in ("pause", "resume", "stop"):
            raise ApiError("Unknown scan action '%s'" % action, 404)
        return getattr(self.scan_manager, action)()         # pausing or stopping is always allowed

    def scan_points(self, last=50):
        """The last points of the current or last scan (spectra shortened)."""
        out = []
        for point in self.scan_manager.points[-int(last):]:
            record = {k: v for k, v in point.items() if k not in ("spectrum", "axis")}
            if point.get("spectrum"):
                record["spectrum_length"] = len(point["spectrum"])
            out.append(record)
        return out

    def scan_cut(self, point=None, energy=None, width=0.05):
        """The 2D analyser cut of one point of the current or last scan (default: the last point with a
        cut), reduced to numbers an agent can use: shape, axes, the spectrum summed over the angles (EDC)
        and, if `energy` (kinetic, eV) is given, the angular profile there, integrated over `width` (MDC).
        The cut itself is the binned copy that the Data viewer shows (scan_results/_live/cut_<n>.npy)."""
        from acquisition import engine, livedata
        points = self.scan_manager.points
        numbers = [i + 1 for i, p in enumerate(points) if p.get("cut")]
        if not numbers:
            raise ApiError("The current or last scan has no 2D cut", 404)
        number = int(point) if point not in (None, "") else numbers[-1]
        if number not in numbers:
            raise ApiError("Point %s has no cut (points with a cut: %s)" % (number, numbers[:20]), 404)
        record = points[number - 1]
        arr = livedata.load_array(os.path.join(engine.LIVE_DIR, record["cut"]))
        if arr is None:
            raise ApiError("The cut file %s is gone (a new scan was started)" % record["cut"], 410)
        energies = livedata.axis_values(record.get("energies"), arr.shape[1])
        out = {"point": number, "x": record.get("x"), "x_label": record.get("x_label"), "shape": list(arr.shape),
               "angles": record.get("angles"), "energies": record.get("energies"), "total": float(arr.sum()),
               "edc": [round(float(v), 4) for v in arr.sum(axis=0)]}
        if energy not in (None, ""):
            e = livedata.np.asarray(energies)
            inside = livedata.np.abs(e - float(energy)) <= max(float(width or 0) / 2.0, 1e-9)
            if not inside.any():
                inside[int(livedata.np.argmin(livedata.np.abs(e - float(energy))))] = True
            out["mdc"] = [round(float(v), 4) for v in arr[:, inside].mean(axis=1)]
            out["mdc_energy"] = float(energy)
        return out

    def sections(self):
        return [{"id": s["id"], "title": s["title"], "equipment": len(s["equipment"])}
                for s in self.data["sections"]]

    def equipment(self, section=None, type=None, vacuum_only=False):
        out = []
        for key, e in self.data["equipment"].items():
            if section and e["section"].lower() != str(section).lower():
                continue
            if type and str(type).lower() not in e["type"].lower():
                continue
            if vacuum_only and not e["vacuum"]:
                continue
            main = self._main(e)
            out.append({"name": e["name"], "type": e["type"], "section": e["section"], "device": e["device"],
                        "connects": e.get("connects"), "role": e.get("role", ""),
                        "attributes": [a["name"] for a in main["attrs"]],
                        "setpoints": [a["name"] for a in main["attrs"] if a["editable"]],
                        "commands": [c["name"] for c in main["commands"]]})
        return sorted(out, key=lambda x: (x["section"], x["type"], x["name"]))

    # ---- reading ---------------------------------------------------------
    def read_state(self, device):
        device = self._device(device)
        try:
            state, status = self.gateway.read_state(device)
        except Exception as exc:
            raise ApiError("Cannot read %s: %s" % (device, _first_line(exc)), 502)
        return {"device": device, "state": state, "status": status}

    def read_attribute(self, device, attribute):
        device = self._device(device)
        try:
            payload = self.gateway.read_attribute(device, attribute)
        except Exception as exc:
            raise ApiError("Cannot read %s/%s: %s" % (device, attribute, _first_line(exc)), 502)
        value = payload.get("value")
        if isinstance(value, (list, tuple)) and len(value) > 200:
            value = {"length": len(value), "first": list(value[:20])}
        return {"device": device, "attribute": attribute, "value": value, "unit": payload.get("unit", ""),
                "quality": payload.get("quality", ""), "set_value": payload.get("w_value")}

    def read_equipment(self, name):
        """State and every attribute the interface shows for one equipment (by name or device)."""
        e = self._equipment(name)
        return self._snapshot(e, all_attributes=True)

    def vacuum(self, section=None):
        """State and first numeric value (pressure) of every valve, pump and gauge."""
        items = [e for e in self.data["equipment"].values()
                 if e["vacuum"] and (not section or e["section"].lower() == str(section).lower())]
        with ThreadPoolExecutor(max_workers=int(self.settings.get("max_workers", 8))) as pool:
            rows = list(pool.map(self._snapshot, items))
        return sorted(rows, key=lambda r: (r["section"], r["type"], r["name"]))

    def _snapshot(self, e, all_attributes=False):
        main = self._main(e)
        row = {"name": e["name"], "type": e["type"], "section": e["section"], "device": e["device"]}
        if e.get("connects"):                           # sector valve: the two chambers it separates
            row["connects"] = e["connects"]
        elif e["type"] == "Valve" and e.get("role"):
            row["role"] = e["role"]
        try:
            row["state"], status = self.gateway.read_state(e["device"])
            if all_attributes:
                row["status"] = status
        except Exception as exc:
            row["state"], row["error"] = "NO ANSWER", _first_line(exc)
            return row
        attrs = main["attrs"] if all_attributes else [a for a in main["attrs"] if a["kind"] == "number"][:1]
        for attr in attrs:
            try:
                payload = self.gateway.read_attribute(e["device"], attr["name"])
                row[attr["name"]] = payload.get("value")
                row[attr["name"] + "_unit"] = payload.get("unit", "")
                if attr["name"].lower() == "pressure":      # colour of the Vacuum panel (config/vacuum.json)
                    from config import vacuum as vacuum_config
                    row["pressure_level"] = vacuum_config.level(payload.get("value"), e["device"], e["type"],
                                                                payload.get("quality", "VALID"))
            except Exception as exc:
                row[attr["name"]] = None
                row[attr["name"] + "_error"] = _first_line(exc)
        return row

    # ---- connection diagnostics (no Tango access) ------------------------
    def read_errors(self):
        """Reads that fail right now in this process (same content as logs/tango_read_errors.log)."""
        rows = self.gateway.read_errors()
        return {"backend": self.gateway.backend.name, "failing": len(rows), "errors": rows,
                "log_file": "logs/tango_read_errors.log"}

    def connection_test_report(self, errors_only=True):
        """Result of the last run of tools/readonly_test.py (it is not started from here)."""
        import json
        import os
        path = os.path.join(ROOT, "logs", "tango_test", "readonly_test_latest.json")
        if not os.path.exists(path):
            raise ApiError("No read-only test has been run yet. Run: python tools/readonly_test.py", 404)
        with open(path, "r", encoding="utf-8") as fh:
            report = json.load(fh)
        if errors_only:
            report["devices"] = [{"device": d["device"], "module": d["module"], "state": d["state"],
                                  "problems": d["problems"]} for d in report["devices"] if d["problems"]]
        return report

    def tango_tools(self):
        """Java tools of the main panel and of the ATK buttons: TangoRoot folder, Java, jars found,
        and the result of the last tools/atk_test.py run. Starts nothing."""
        import json
        import os
        from runtime import tango_tools
        out = tango_tools.availability(self.settings)
        out["tools"] = {k: {"title": v["title"], "what": v["what"], "read_only_option": v["read_only_option"]}
                        for k, v in tango_tools.TOOLS.items()}
        path = os.path.join(ROOT, "logs", "atk_test", "atk_test_latest.json")
        out["last_atk_test"] = None
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as fh:
                out["last_atk_test"] = json.load(fh)
        return out

    # ---- layout, homing instructions (no Tango access) --------------------
    def layout(self, panel=None):
        """The tree of the interface: panels > groups > devices (config/layout.json)."""
        resolved = self._resolved()

        def brief(group):
            return {"id": group["id"], "path": group["path"], "title": group["title"], "note": group["note"],
                    "presets": group["presets"], "instructions": group.get("instructions"),
                    "exclusive": group["exclusive"], "option": group["option"], "read_only": group["readonly"],
                    "own_window": group["popup"], "stop": group["stop"],
                    "devices": [{"device": e["device"], "label": e.get("label") or e["title"],
                                 "attributes": [a["name"] for a in e["attrs"]],
                                 "setpoints": [] if e["readonly"] else [a["name"] for a in e["attrs"] if a["editable"]],
                                 "commands": [] if e["readonly"] else [c["name"] for c in e["commands"]]}
                                for e in group["devices"]],
                    "groups": [brief(c) for c in group["children"]]}

        out = [{"panel": p["id"], "title": p["title"], "kind": p["kind"], "staff_only": p["staff"],
                "groups": [brief(g) for g in p["groups"]]}
               for p in resolved["panels"] if panel in (None, p["id"])]
        if panel and not out:
            raise ApiError("Unknown panel '%s'. Known: %s" % (panel, ", ".join(
                p["id"] for p in resolved["panels"])), 404)
        return out

    def unclassified(self):
        """Devices in no panel yet, and the devices removed from the interface (with the reason)."""
        resolved = self._resolved()
        return {"unclassified": [e["device"] for e in resolved["unclassified"]], "excluded": resolved["excluded"]}

    # ---- emergency buttons ------------------------------------------------
    def emergency(self):
        """The two emergency actions (priority: close front end, then stop all motors) and their targets."""
        return self.emergency_manager.describe()

    def emergency_do(self, kind):
        """ACTS: "close_front_end" or "stop_all_motors". Needs the same permission as any command."""
        from runtime import emergency
        if kind not in emergency.PRIORITY:
            raise ApiError("Unknown emergency action '%s' (close_front_end, stop_all_motors)" % kind, 404)
        self._require_control(emergency.TITLE[kind])
        return self.emergency_manager.run_now(kind)

    def homing(self, procedure=None):
        """Homing instructions copied from the COOX screens (config/homing.json)."""
        import json
        import os
        with open(os.path.join(ROOT, "config", "homing.json"), "r", encoding="utf-8") as fh:
            procedures = json.load(fh)["procedures"]
        if procedure is None:
            return {k: {"title": v["title"], "sequences": [s["name"] for s in v["sequences"]],
                        "instruction_blocks": [b["title"] for b in v["instructions"]]} for k, v in procedures.items()}
        if procedure not in procedures:
            raise ApiError("Unknown homing procedure '%s' (known: %s)" % (procedure, ", ".join(procedures)), 404)
        return procedures[procedure]

    # ---- exclusive groups (HU60 / HU256) ---------------------------------
    def exclusive(self):
        return self.gateway.interlock.describe() if self.gateway.interlock else []

    def exclusive_select(self, group, option):
        """Choose which option may be controlled. Sends nothing, but changes what is allowed,
        so it needs the same permission as acting."""
        self._require_control("Selection %s = %s" % (group, option))
        try:
            self.gateway.interlock.select(group, option or None)
        except ValueError as exc:
            raise ApiError(str(exc), 400)
        return self.exclusive()

    # ---- one-key positions ----------------------------------------------
    def presets(self):
        return self.preset_manager.describe()

    def preset_plan(self, group, preset):
        """The moves a preset would do, with the current positions. Reads only."""
        from acquisition.presets import PresetError
        try:
            return self.preset_manager.plan(group, preset)
        except PresetError as exc:
            raise ApiError(str(exc), 400)

    def preset_go(self, group, preset):
        from acquisition.presets import PresetError
        self._require_control("Preset %s/%s" % (group, preset))
        try:
            return {"started": True, "plan": self.preset_manager.start(group, preset)}
        except ReadOnlyError as exc:
            raise ApiError(str(exc), 403)
        except PresetError as exc:
            raise ApiError(str(exc), 400)

    def preset_stop(self):
        return self.preset_manager.stop()           # stopping is always allowed (the Gateway still guards the command)

    def preset_status(self):
        return self.preset_manager.status()

    # ---- acting ----------------------------------------------------------
    def _can_act(self):
        return not self.gateway.read_only and bool(self.settings.get("agent_control_enabled"))

    def _require_control(self, what):
        if self.gateway.read_only:
            raise ApiError("Refused: read-only mode is on. %s was NOT sent." % what, 403)
        if not self.settings.get("agent_control_enabled"):
            raise ApiError("Refused: agent control is disabled (agent_control_enabled = false). "
                           "%s was NOT sent." % what, 403)

    def command(self, device, name, argument=None):
        device = self._device(device)
        allowed = self.commands.get(device.lower(), {})
        if str(name).lower() not in allowed:
            raise ApiError("Command '%s' is not offered by the interface for %s. Offered: %s" % (
                name, device, sorted(allowed.values()) or "none"), 403)
        name = allowed[str(name).lower()]
        self._require_control("Command %s/%s" % (device, name))
        try:
            self.gateway.command(device, name, argument)
        except ReadOnlyError as exc:
            raise ApiError(str(exc), 403)
        except Exception as exc:
            raise ApiError("Command failed: %s" % _first_line(exc), 502)
        return {"device": device, "command": name, "sent": True}

    def write_attribute(self, device, attribute, value):
        device = self._device(device)
        allowed = self.setpoints.get(device.lower(), {})
        if str(attribute).lower() not in allowed:
            raise ApiError("Attribute '%s' is not a set-point of %s in the interface. Set-points: %s" % (
                attribute, device, sorted(allowed.values()) or "none"), 403)
        attribute = allowed[str(attribute).lower()]
        self._require_control("Write %s/%s" % (device, attribute))
        try:
            self.gateway.write_attribute(device, attribute, value)
        except ReadOnlyError as exc:
            raise ApiError(str(exc), 403)
        except Exception as exc:
            raise ApiError("Write failed: %s" % _first_line(exc), 502)
        return {"device": device, "attribute": attribute, "value": value, "written": True}

    # ---- helpers ---------------------------------------------------------
    def _device(self, device):
        key = str(device).strip().lower()
        if key not in self.devices:
            raise ApiError("Unknown device '%s'. Only devices of the interface can be used "
                           "(see the equipment list)." % device, 404)
        return self.devices[key]

    def _equipment(self, name):
        key = str(name).strip().lower()
        for e in self.data["equipment"].values():
            if key in (e["name"].lower(), e["device"].lower(), e["title"].lower()):
                return e
        raise ApiError("Unknown equipment '%s'" % name, 404)

    @staticmethod
    def _main(e):
        return next((d for d in e["devices"] if d["device"].lower() == e["device"].lower()), e["devices"][0])


def _first_line(exc):
    args = getattr(exc, "args", ())
    if args and hasattr(args[0], "desc"):
        return str(args[0].desc).strip().splitlines()[0]
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__
