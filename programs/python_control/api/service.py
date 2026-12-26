# -*- coding: utf-8 -*-
"""
What an agent (or any program) may ask. Used by both the HTTP API
(api/http_server.py) and the MCP server (mcp_server/server.py).

Safety rules for agents, on top of the Gateway's read-only switch:
1. Only devices that appear in the interface can be addressed.
2. Acting needs BOTH  read_only = false  AND  agent_control_enabled = true.
3. An agent can only send a command that the interface offers for that
   device, and only write an attribute the interface marks as a set-point.
4. A value written to a set-point is checked as the windows check it (2026-12-16): the staff's motor limits
   (config/motor_limits.py, as the panels' fields), the limits of a scan axis (config/acquisition.json
   motors.axes) and, for an axis of the stage model (S-T, S-N, S-Z, S-Rn, S-Rz, PI X, PI Y, ZP S, CAP S), the
   anti-collision check on the positions read now (acquisition/preflight.py, as before a scan). A refusal sends
   nothing; when the anti-collision model cannot be used, the write is refused too.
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
        COOX; scans of this program are then refused). Read only."""
        return self.scan_manager.beamline_scan()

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
        """The scan sequence: steps = [{"scan": id, "parameters": {...}}, ...], run in order."""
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
        if action == "resume":
            self._require_control("Resume scan")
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
        live_real = getattr(self.scan_manager, "_live_real", None)
        live_dir = os.path.dirname(live_real.path) if getattr(live_real, "path", None) else engine.LIVE_DIR
        arr = livedata.load_array(os.path.join(live_dir, record["cut"]))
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
        if hasattr(value, "ndim"):
            if value.ndim >= 2:
                value = ({"shape": list(value.shape), "dtype": str(value.dtype),
                          "total": float(value.sum()), "max": float(value.max())}
                         if value.size > 200 else value.tolist())
            elif value.ndim == 1:
                value = value.tolist()
            else:
                value = value.item()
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

    # ---- Data acquisition: everything its window does besides the scans (2026-12-16) -----------------------------
    # The setup row, "Restart the scan after a beam loss", the data connection (Data storage), the Data format card,
    # the scan sequence (check, file). In the Data acquisition program they act on the program itself (its API); the
    # MCP server forwards them to it when it runs (mcp_server/server.py).
    def _scan_running(self):
        """Why the inputs of Data acquisition are locked now (a scan here or in another program), or None."""
        if self.scan_manager.is_busy():
            return "a scan runs in this program (%s)" % (self.scan_manager.status().get("scan") or "?")
        try:
            from acquisition import scan_lock
            owner = scan_lock.holder()
        except Exception:                               # noqa: BLE001
            owner = None
        if owner and not (owner.get("pid") == os.getpid() and owner.get("host") == scan_lock.host()):
            return "a scan runs in another program: %s" % scan_lock.describe(owner)
        return None

    def _not_during_scan(self, what):
        why = self._scan_running()
        if why:
            raise ApiError("Refused: %s. %s is changed after the scan (as in the window, where it is greyed out)."
                           % (why, what), 409)

    def acquisition_state(self):
        """What the Data acquisition window shows above its cards: setup, beam-loss restart, data connection, data
        format, the scan running (here or in another program), the acquisition mode. Read only."""
        from acquisition import beam_watch
        from acquisition.engine import SETUP_TITLES
        spec = beam_watch.config_of(self.scan_manager.config)
        status = self.scan_manager.status()
        return {"setup": self.scan_manager.setup, "setup_title": SETUP_TITLES.get(self.scan_manager.setup),
                "setups": SETUP_TITLES,
                "beam_restart": {"on": bool(self.scan_manager.beam_restart), "offered": bool(spec.get("enabled", True)),
                                 "rewind_points": int(spec.get("rewind_points", 0)),
                                 "verified": bool(spec.get("verified"))},
                "scan": {"state": status.get("state"), "scan": status.get("scan"), "message": status.get("message"),
                         "done": status.get("done"), "total": status.get("total")},
                "inputs_locked": self._scan_running(),
                "data_connection": self.data_connection(),
                "data_format": self.data_format(brief=True),
                "acquisition_mode": self.scan_manager.config.get("_mode", {}).get("mode"),
                "process": os.getpid()}

    def set_setup(self, setup):
        """The Setup row: normal / beam_no_optic / no_beam_no_optic (test without beam). Changes how the scans are
        checked (anti-collision without optic bodies, VS.10 not asked without beam): acting."""
        from acquisition.engine import SETUP_TITLES, SETUPS, ScanError
        setup = _choice(setup, SETUPS, "setup")
        self._require_control("Setup %s" % setup)
        self._not_during_scan("The setup")
        try:
            self.scan_manager.set_setup(setup)
        except ScanError as exc:
            raise ApiError(str(exc), 409)
        self.gateway.log_action("Data acquisition setup (agent): %s" % SETUP_TITLES[setup])
        return {"setup": setup, "setup_title": SETUP_TITLES[setup]}

    def set_beam_restart(self, on):
        """The check box "Restart the scan after a beam loss" (off at every start of the program)."""
        from acquisition import beam_watch
        on = _flag(on)
        spec = beam_watch.config_of(self.scan_manager.config)
        if not spec.get("enabled", True):
            raise ApiError("The beam-loss restart is switched off in config/acquisition.json (beam_loss.enabled)", 409)
        self._require_control("Restart after a beam loss %s" % ("ON" if on else "OFF"))
        self._not_during_scan("The beam-loss restart")
        self.scan_manager.beam_restart = on
        self.gateway.log_action("Data acquisition (agent): restart the scan after a beam loss %s" % ("ON" if on else "OFF"))
        return {"beam_restart": on, "rewind_points": int(spec.get("rewind_points", 0))}

    # -- the data connection (Data storage: the project folder on Ruche) --
    def data_connection(self):
        """The data connection of this program: connected, project, folder of the new files, file name prefix,
        whether the scans need it here, the last project (to go back to), the activity and the last error."""
        from acquisition import ruche_link
        link = ruche_link.current()
        try:
            required = ruche_link.required(self.scan_manager.config, self.gateway.backend.name)
        except Exception:                               # noqa: BLE001
            required = False
        last = link.last()
        return {"connected": link.connected, "text": link.describe(), "project": link.project or None,
                "root": link.root or None, "folder": link.sample if link.connected else None,
                "folder_chosen": bool(link.folder_chosen), "prefix": (link.prefix or None) if link.connected else None,
                "required_for_scans": bool(required),
                "last_project": {k: last.get(k) for k in ("project", "sample", "prefix", "time")} if last else None,
                "activity": list(link.activity[:2]) if link.activity else None,
                "error": link.error[0] if link.error else None}

    def data_connect(self, project, folder="", prefix=None):
        """Connect the data to a project. Only the commissioning project (no password) here: the password of a
        proposal is typed by the person in Data storage, never sent through an agent."""
        from acquisition import ruche_link
        project = str(project or "").strip()
        if project != ruche_link.COMMISSIONING:
            raise ApiError("A proposal (%s) needs its password: the person connects it in Data storage (Beamtime "
                           "Assistant main panel, or 'Connect the data ...' in Data acquisition). Passwords are never "
                           "sent through an agent. Without password: the commissioning project '%s'."
                           % (project or "no project", ruche_link.COMMISSIONING), 403)
        self._require_control("Data connection to %s" % project)
        self._not_during_scan("The data connection")
        link = ruche_link.current()
        try:
            link.connect(project)
            if folder or prefix:
                link.set_sample(folder or "", prefix or None)
        except ruche_link.LinkError as exc:
            raise ApiError("Not connected: %s" % exc, 400)
        return self.data_connection()

    def data_set_folder(self, folder, prefix=None):
        """The folder of the new files inside the project (made if new, e.g. 2026/Run5/Sample_A) and the start of
        their names (default: the last part of the folder)."""
        from acquisition import ruche_link
        link = ruche_link.current()
        if not link.connected:
            raise ApiError("The data are not connected: connect the project first (Data storage)", 409)
        self._require_control("Folder of the new files %s" % folder)
        self._not_during_scan("The folder of the new files")
        try:
            link.set_sample(folder, prefix or None)
        except ruche_link.LinkError as exc:
            raise ApiError(str(exc), 400)
        return self.data_connection()

    def data_disconnect(self):
        """Disconnect the data (as the person's Disconnect: the last project is forgotten)."""
        from acquisition import ruche_link
        self._require_control("Data disconnection")
        self._not_during_scan("The data connection")
        ruche_link.current().disconnect(forget=True)
        return self.data_connection()

    def data_browse(self, folder=""):
        """One folder of the connected project: its subfolders and its files (newest first). Read only."""
        from acquisition import ruche_link
        link = ruche_link.current()
        if not link.connected:
            raise ApiError("The data are not connected", 409)
        try:
            out = link.browse(folder or "")
        except Exception as exc:                        # noqa: BLE001
            raise ApiError("Not read: %s" % _first_line(exc), 400)
        out["files"] = out["files"][:200]
        return out

    # -- the Data format card (what the NeXus file records about the beamline) --
    def data_format(self, brief=False):
        """The two lists of the Data format card: snapshot (read once per scan step) and per_point (read at every
        point), the configuration's defaults, and whether the person's choice differs from them."""
        from acquisition import data_format
        config = self.scan_manager.config
        current = data_format.current(config)
        out = {"snapshot": [data_format.name_of(i) for i in current["snapshot"]],
               "per_point": [data_format.name_of(i) for i in current["per_point"]],
               "is_default": data_format.is_default(config)}
        if not brief:
            defaults = data_format.defaults(config)
            out["defaults"] = {k: [data_format.name_of(i) for i in v] for k, v in defaults.items()}
            out["suggestions"] = ["%s/%s (%s)" % (d, a, t) for t, d, a in data_format.suggestions(config, False)][:200]
            out["file"] = data_format.settings_file()
        return out

    def data_format_set(self, snapshot=None, per_point=None, add=None, remove=None):
        """Change the lists for the next scans: snapshot / per_point replace a list (["device/attribute", ...]); add /
        remove: {"per_point": [...], "snapshot": [...]} change it item by item. Only attributes that exist are kept
        (checked by reading them once). Not during a scan (the file of a scan cannot change)."""
        from acquisition import data_format
        self._require_control("Data format")
        self._not_during_scan("The data format")
        config = self.scan_manager.config
        values = data_format.current(config)
        for name, given in (("snapshot", snapshot), ("per_point", per_point)):
            if given is not None:
                values[name] = []
                for text in _names(given):
                    values[name].append(self._format_item(text))
        for name, items in (add or {}).items():
            if name not in data_format.FIELDS:
                raise ApiError("add: 'snapshot' or 'per_point', not %r" % name, 400)
            values[name] = values[name] + [self._format_item(t) for t in _names(items)]
        for name, items in (remove or {}).items():
            if name not in data_format.FIELDS:
                raise ApiError("remove: 'snapshot' or 'per_point', not %r" % name, 400)
            gone = {t.lower() for t in _names(items)}
            values[name] = [i for i in values[name] if data_format.name_of(i).lower() not in gone]
        values = {k: data_format.clean(v) for k, v in values.items()}
        if values == data_format.defaults(config):
            data_format.reset()
        else:
            data_format.save(values)
        self.gateway.log_action("Data format (agent): snapshot %s; per point %s" % (
            ", ".join(map(data_format.name_of, values["snapshot"])) or "-",
            ", ".join(map(data_format.name_of, values["per_point"])) or "-"))
        return self.data_format(brief=True)

    def _format_item(self, text):
        from acquisition import data_format
        try:
            device, attribute = data_format.parse(text)
        except ValueError as exc:
            raise ApiError(str(exc), 400)
        try:
            self.gateway.read_attribute(device, attribute)
        except Exception as exc:                        # noqa: BLE001
            raise ApiError("%s/%s cannot be read (%s): not added" % (device, attribute, _first_line(exc)), 400)
        return {"device": device, "attribute": attribute}

    def data_format_reset(self):
        """Back to the configuration's lists (the Default button)."""
        from acquisition import data_format
        self._require_control("Data format: default")
        self._not_during_scan("The data format")
        data_format.reset()
        return self.data_format(brief=True)

    # -- the scan sequence --
    def scan_list_check(self, steps):
        """Check a scan sequence without starting it: each step's points (or why it is refused) and the warnings
        (lens mode, polarisation) of the window's Add / Start. Sends nothing."""
        from acquisition.engine import ScanError
        out, total = [], 0
        for number, item in enumerate(steps or [], 1):
            scan = self.scan_manager.scans.get((item or {}).get("scan"))
            if scan is None:
                out.append({"step": number, "scan": (item or {}).get("scan"), "ok": False,
                            "problem": "unknown scan; known: %s" % ", ".join(sorted(self.scan_manager.scans))})
                continue
            try:
                points = scan.count(scan.clean(item.get("parameters") or {}, self.scan_manager.config))
                if points <= 0:
                    raise ScanError("no point (check the enabled rows and the ranges)")
                total += points
                in_list = bool(scan.in_queue)
                step_row = {"step": number, "scan": scan.id, "title": scan.title, "ok": in_list, "points": points,
                            "in_a_list": in_list}
                if not in_list:
                    step_row["problem"] = "'%s' cannot be put in a scan list" % scan.title
                out.append(step_row)
            except (ScanError, ValueError, TypeError, KeyError) as exc:
                out.append({"step": number, "scan": scan.id, "title": scan.title, "ok": False, "problem": str(exc)})
        max_pts = int(self.scan_manager.config.get("max_points", 20000))
        warnings = list(self.scan_manager.beam_warnings(steps or []))
        problem = None
        if total > max_pts:
            problem = "%d points: more than max_points (%d)" % (total, max_pts)
            warnings.append(problem)
        ok = bool(out) and all(s["ok"] and s.get("in_a_list", False) for s in out) and problem is None
        res = {"steps": out, "points": total, "ok": ok, "warnings": warnings}
        if problem:
            res["problem"] = problem
        return res

    def scan_list_file(self, path, steps=None):
        """Read a scan list saved by the window's Save (steps not given), or save `steps` there (.json)."""
        import json
        path = os.path.abspath(os.path.expanduser(str(path or "")))
        if not path.endswith(".json"):
            raise ApiError("a scan list file ends with .json", 400)
        if steps is None:
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    content = json.load(fh)
                return {"file": path, "steps": [{"scan": s["scan"], "parameters": s.get("parameters", {})}
                                                for s in content["steps"]]}
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise ApiError("Cannot use %s: %s" % (path, exc), 400)
        self._require_control("Save scan list")
        config_dir = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config"))
        home = os.path.abspath(os.path.expanduser("~"))
        base = os.path.basename(path)
        if path.startswith(config_dir + os.sep) or (os.path.dirname(path) == home and base.startswith(".")):
            raise ApiError("Refused: cannot overwrite configuration file %s" % path, 403)
        check = self.scan_list_check(steps)
        if not check["ok"]:
            why = [s for s in check["steps"] if not s["ok"]] or check.get("problem") or "empty scan list"
            raise ApiError("Not saved: refused: %s" % (why,), 400)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"type": "antares-scan-list", "steps": steps}, fh, indent=1)
        return {"file": path, "saved": len(steps)}

    # ---- print a panel's readings as PDF (widgets/printing.py) ---------------------------------------------------
    def save_panel_pdf(self, panel, path=None):
        """The readings of a panel as a PDF, as its "Print / PDF..." prints them: the state and every readable
        attribute of its devices, read now, with the date, server, user, Tango and access on each page. Nothing is
        sent to the beamline; only the PDF file is written (default ~/Prints/<panel>_<date>_<time>.pdf)."""
        import math
        if path and not str(path).lower().endswith(".pdf"):
            raise ApiError("the file must end with .pdf", 400)
        found = self.panel(panel)
        rows, colours = [], {}

        def walk(groups, where):
            for group in groups:
                here = " / ".join(t for t in (where, group.get("title") or "") if t)
                for entry in group.get("devices") or []:
                    device = entry["device"]
                    try:
                        state = self.read_state(device).get("state")
                    except ApiError as exc:
                        state = "no answer (%s)" % str(exc)[:40]
                    rows.append([here, "%s  [%s]" % (entry.get("label") or "", device), "state", state, ""])
                    for attribute in entry.get("attributes") or []:
                        try:
                            payload = self.read_attribute(device, attribute)
                            value = payload.get("value")
                            text = ("%.4g" % value) if isinstance(value, float) and not math.isnan(value) else str(value)
                            unit = payload.get("unit") or ""
                        except ApiError as exc:
                            text, unit = "no value (%s)" % str(exc)[:40], ""
                        rows.append([here, "%s  [%s]" % (entry.get("label") or "", device), attribute, text, unit])
                walk(group.get("groups") or [], here)
        walk(found["groups"], "")
        if found.get("kind") == "vacuum":                # the Vacuum panel: built from the equipment, not from groups
            levels = {"good": "#1e7e34", "warning": "#8a5a00", "bad": "#b00020"}
            for e in self.vacuum():
                pressure = e.get("pressure")
                text = "-" if pressure is None or (isinstance(pressure, float) and math.isnan(pressure)) \
                    else "%.2e" % pressure
                rows.append([e["section"], "%s  [%s]" % (e["name"], e["device"]), e["type"], e.get("state") or "-",
                             text, e.get("pressure_unit") or ""])
                colours[(len(rows) - 1, 4)] = levels.get(e.get("pressure_level"), "#555555")
        from widgets import printing
        columns = ["Section", "Equipment", "Type", "State", "Pressure", "Unit"] if found.get("kind") == "vacuum" \
            else printing.READINGS
        job = {"title": found["title"], "picture": None,
               "tables": [{"title": "Readings", "columns": columns, "rows": rows, "colours": colours}]}
        path = path or printing.default_path(job)
        header = printing.header_line(self, "Python Control (API)")
        _run_on_qt_main(lambda: printing.save_pdf(job, path, header, "readings"))
        return {"path": path, "panel": found["panel"], "readings": len(rows)}

    # ---- the saved trends (config/trends/library/, runtime/trend_library.py) ----------------------------------
    def saved_trends(self):
        """The saved trends offered when the Trend opens: the ATK Trend's own files and the attribute lists, with
        their curves and the curves not in the Tango library. Read only (a trend only reads)."""
        from runtime import trend_library
        return [{"id": e["id"], "title": e["title"], "kind": e["kind"], "refresh_s": e.get("refresh_s"),
                 "curves": ["%s/%s (%s)" % (c["device"], c["attribute"], c["axis"]) for c in e["curves"]],
                 "not_in_tango_library": e["unknown"]}
                for e in trend_library.catalogue(known=trend_library.known_attributes())]

    # ---- acting ----------------------------------------------------------
    def _can_act(self):
        return not self.gateway.read_only and bool(self.settings.get("agent_control_enabled"))

    @staticmethod
    def _not_moved_during_scan(device, what, command=None):
        """The main chamber motors are not moved by hand during a scan (acquisition/scan_guard.py); STOP is."""
        from acquisition import scan_guard
        why = scan_guard.refusal(device, what, command=command)
        if why:
            raise ApiError("Refused: " + why, 409)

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
        self._not_moved_during_scan(device, "Command %s/%s" % (device, name), command=name)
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
        self._not_moved_during_scan(device, "Write %s/%s" % (device, attribute))
        checks = self.motion_checks(device, attribute, value)
        try:
            self.gateway.write_attribute(device, attribute, value)
        except ReadOnlyError as exc:
            raise ApiError(str(exc), 403)
        except Exception as exc:
            raise ApiError("Write failed: %s" % _first_line(exc), 502)
        return {"device": device, "attribute": attribute, "value": value, "written": True, "checks": checks}

    # ---- the checks of a value written (motor limits, axis limits, anti-collision) ----------------------------
    def axis_of(self, device, attribute):
        """The axis of config/acquisition.json (motors.axes) on device/attribute, or None."""
        for axis, spec in (self.scan_manager.config.get("motors", {}).get("axes") or {}).items():
            if str(spec.get("device", "")).lower() == str(device).lower() \
                    and str(spec.get("attribute", "")).lower() == str(attribute).lower():
                return axis
        return None

    def motion_checks(self, device, attribute, value):
        """Check a value before it is written; the list of the checks passed, or ApiError 403 (nothing sent)."""
        from config import motor_limits
        why = motor_limits.refusal(device, attribute, value)
        if why:
            raise ApiError("Refused by the motor limits: %s" % why, 403)
        checks = ["motor limits (staff): %s" % ("on, inside" if motor_limits.load().get("enabled") else "off")]
        axis = self.axis_of(device, attribute)
        if axis is None:
            return checks
        try:
            target = float(value)
        except (TypeError, ValueError):
            raise ApiError("%s: %r is not a number. Not sent." % (axis, value), 400)
        from acquisition import preflight
        from acquisition.engine import ScanError, check_axis_value
        config = self.scan_manager.config
        try:
            check_axis_value(config, axis, target, "Write")
        except ScanError as exc:
            raise ApiError("Refused: %s. Not sent." % exc, 403)
        checks.append("limits of %s (config/acquisition.json): inside" % axis)
        if axis not in preflight.MODEL_AXES:
            return checks
        spec = preflight.settings(config)
        if not spec["enabled"]:
            return checks + ["anti-collision check OFF (config/acquisition.json collision_check.enabled)"]
        try:
            now = preflight.read_positions(self.gateway, config)
            optic = "None" if self.scan_manager.no_optic() else spec["optic"]
            stage = preflight.Stage(optic, now)
            states = [{axis: x} for x in _on_the_way(axis, now.get(axis), target)]
            n = preflight.check_collisions(stage, states, label=lambda i: "%s = %g" % (axis, states[i][axis]))
        except preflight.PreflightError as exc:
            raise ApiError(str(exc).replace("The scan was NOT started", "The value was NOT sent"), 403)
        except Exception as exc:                        # noqa: BLE001 (no model, positions not readable...)
            raise ApiError("Refused: the anti-collision check could not be made (%s). Not sent." % _first_line(exc),
                           403)
        return checks + ["anti-collision: %d state(s) of %s checked, no contact (%s)" % (n, axis, stage.describe())]

    def dry_run_write(self, device, attribute, value):
        """Check whether writing `value` to `device/attribute` would pass interlock, scan_guard, motor limits, and
        anti-collision WITHOUT sending anything to the beamline."""
        from acquisition import scan_guard
        out = {"ok": False, "device": device, "attribute": attribute, "value": value, "checks": []}
        try:
            self._device(device)
            blocked = self.gateway.interlock.blocked_reason(device) if getattr(self.gateway, "interlock", None) else None
            if blocked:
                out["error"] = blocked
                return out
            out["checks"].append("interlock: allowed")
            guard = scan_guard.refusal(device, "Write %s/%s" % (device, attribute))
            if guard:
                out["error"] = guard
                return out
            out["checks"].append("scan_guard: allowed")
            out["checks"].extend(self.motion_checks(device, attribute, value))
            out["ok"] = True
            return out
        except ApiError as exc:
            out["error"] = str(exc)
            return out

    def beamline_snapshot(self):
        """Compact single-call snapshot of the beamline for small local LLMs: status, optics, exclusive groups,
        scan state, key stage/optic motors, photon energy, analyser state, and vacuum health summary."""
        from config import current_optics
        from acquisition import preflight
        snap = {"status": self.status(), "current_optics": current_optics.read(), "exclusive": self.exclusive()}
        try:
            st = self.scan_manager.status()
            snap["scan"] = {k: st.get(k) for k in ("state", "scan", "dry_run", "done", "total", "message")}
        except Exception:                               # noqa: BLE001
            snap["scan"] = {}
        try:
            snap["beamline_scan"] = self.scan_manager.beamline_scan()
        except Exception:                               # noqa: BLE001
            snap["beamline_scan"] = {}
        try:
            snap["motors"] = preflight.read_positions(self.gateway, self.scan_manager.config)
        except Exception:                               # noqa: BLE001
            snap["motors"] = {}
        pe = (self.scan_manager.config.get("photon_energy") or {})
        if pe.get("device") and pe.get("attribute"):
            try:
                snap["photon_energy_eV"] = self.gateway.read_attribute(pe["device"], pe["attribute"])["value"]
            except Exception:                           # noqa: BLE001
                snap["photon_energy_eV"] = None
        try:
            rd = self.analyser_readings(image=False)
            by_attr = {row.get("attribute"): row.get("value")
                       for rows in (rd.get("sections") or {}).values()
                       for row in (rows or []) if isinstance(row, dict) and row.get("attribute")}
            an_snap = {"state": rd.get("state"), "mode": rd.get("mode")}
            for out_key, attr_name in (("acq_mode", "Acquisition"), ("lens_mode", "LensMode"),
                                       ("pass_energy", "PASSENERGY"), ("kinetic_energy", "CenterKE"),
                                       ("over_range", "OverRange")):
                if by_attr.get(attr_name) is not None:
                    an_snap[out_key] = by_attr[attr_name]
            snap["analyser"] = an_snap
        except Exception:                               # noqa: BLE001
            snap["analyser"] = {}
        try:
            vac = self.vacuum()
            counts = {"good": 0, "warning": 0, "bad": 0}
            alerts = []
            for e in vac:
                lvl = e.get("pressure_level")
                if lvl in counts:
                    counts[lvl] += 1
                if lvl in ("warning", "bad"):
                    alerts.append({"name": e.get("name"), "section": e.get("section"), "level": lvl,
                                   "pressure": e.get("pressure"), "state": e.get("state")})
            snap["vacuum"] = {"counts": counts, "alerts": alerts[:10]}
        except Exception:                               # noqa: BLE001
            snap["vacuum"] = {}
        return snap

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


def _qt_application():
    """Qt for the PDF (fonts, painter): the program's own, or a window-less one in the MCP server's process."""
    from PyQt5.QtWidgets import QApplication
    if QApplication.instance() is None:
        if not os.environ.get("DISPLAY") and not os.environ.get("QT_QPA_PLATFORM"):
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _qt_application.app = QApplication([])
    return QApplication.instance()


def _run_on_qt_main(fn):
    """Run `fn()` on the Qt main thread when a QApplication lives on another thread (e.g. HTTP API worker)."""
    from PyQt5.QtCore import QObject, Qt, QThread, pyqtSignal
    app = _qt_application()
    if QThread.currentThread() == app.thread():
        return fn()

    class _Invoker(QObject):
        call = pyqtSignal(object)

        def __init__(self):
            super().__init__()
            self.moveToThread(app.thread())
            self.call.connect(self._run, Qt.BlockingQueuedConnection)

        def _run(self, box):
            try:
                box["result"] = box["fn"]()
            except Exception as exc:                    # noqa: BLE001
                box["error"] = exc

    invoker = getattr(_run_on_qt_main, "_invoker", None)
    if invoker is None or invoker.thread() != app.thread():
        invoker = _Invoker()
        _run_on_qt_main._invoker = invoker
    box = {"fn": fn}
    invoker.call.emit(box)
    if "error" in box:
        raise box["error"]
    return box.get("result")


def _choice(value, known, what):
    text = str(value or "").strip()
    for k in known:
        if text.lower() == k.lower():
            return k
    raise ApiError("Unknown %s %r. Known: %s" % (what, value, ", ".join(known)), 400)


def _flag(value):
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    raise ApiError("on / off expected, not %r" % value, 400)


def _names(items):
    """["device/attribute", ...] from a list (of names or {"device", "attribute"}) or a text (comma separated)."""
    if isinstance(items, str):
        items = [t for t in items.replace(";", ",").split(",")]
    out = []
    for item in items or []:
        if isinstance(item, dict):
            item = "%s/%s" % (item.get("device", ""), item.get("attribute", ""))
        if str(item).strip():
            out.append(str(item).strip())
    return out


def _on_the_way(axis, now, target, step_deg=1.0):
    """The states to check for a move of one axis: a translation, the target (the plate moves rigidly on a straight
    line, as preflight checks the ends of a scan); a rotation (S-Rn, S-Rz), every step_deg from now to the target."""
    if axis not in ("S-Rn", "S-Rz") or now is None:
        return [target]
    n = max(1, int(abs(target - now) / step_deg))
    return [now + (target - now) * i / float(n) for i in range(1, n + 1)]


def _first_line(exc):
    args = getattr(exc, "args", ())
    if args and hasattr(args[0], "desc"):
        return str(args[0].desc).strip().splitlines()[0]
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__
