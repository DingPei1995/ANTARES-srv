# -*- coding: utf-8 -*-
"""
Turns the widgets of a COOX screen into a list of *functions per device*.

The redesigned interface does not copy the COOX layout. It keeps what each
screen can do: which device states it shows, which attributes it reads or
sets, which commands it can send, and which other screens it links to.

A device entry:
    {device, title, type, caption, state, status, state_labels,
     attrs:    [{name, kind: number|string|bool, editable, confirm}],
     commands: [{name, label, confirm, argument}],
     combo:    bool   (COOX offers "any command of the device")}
"""
import re

STATE_CLASSES = ("DeviceStateLabel", "DeviceStateButton", "DeviceStateAlarm", "DeviceStateStatusPanel",
                 "DeviceSymbolLabel", "DeviceAliasLabel", "AtkPanelButton")
NUMBER_CLASSES = ("NumberScalarField", "NumberScalarPanel", "AttributeScalarField", "NumberScalarDifference",
                  "AttributeNumberScalarProgressBar", "NumberScalarWheelSwitch", "AttributeNumberScalarSlider",
                  "AttributeNumberScalarInput")
SETPOINT_CLASSES = ("NumberScalarWheelSwitch", "AttributeNumberScalarSlider", "AttributeNumberScalarInput")
STRING_CLASSES = ("StringScalarPanel", "StringScalarCombo", "AttributeStringScalarNumberCombo",
                  "AttributeStringSpectrumArea")
BOOL_CLASSES = ("AttributeBooleanCheckBox", "AttributeBooleanButton", "AttributeBooleanButtonWriter",
                "AttributeBooleanCombo", "NumberScalarAlarm")
DECORATION = ("AttributeUnitLabel", "AttributeLabelLabel", "JLabel", "JScrollPane", "JTextArea")
LOCAL_INPUT = ("JScalarNumberField", "JButton", "JCheckBox", "StaticComboBox", "ComboBoxTool")

TYPE_LABELS = [
    ("Valve", "Valve"), ("Pump_Ion", "Ion pump"), ("Pump_Turbo", "Turbo pump"),
    ("Gauge_BayardAlpert", "BA gauge"), ("Gauge_Pirani", "Pirani gauge"), ("Gauge_Penning", "Penning gauge"),
    ("TitaniumSublimator", "Ti sublimator"), ("OpenCloseDevice", "Valve group"), ("CryoCooler", "Cryo-cooler"),
    ("TDL", "Front end"), ("Insertion", "Undulator"), ("Undulator", "Undulator"), ("MonoGrating", "Monochromator"),
    ("Slit", "Slits"), ("Imager", "Imager"), ("IntensityMonitor", "Intensity monitor"),
    ("ConfigChoice", "Mode selector"), ("Motor", "Motor"), ("CTS", "Controller"), ("Scienta", "Analyser"),
]
VACUUM_TYPES = ("Valve", "Ion pump", "Turbo pump", "BA gauge", "Pirani gauge", "Penning gauge",
                "Ti sublimator", "Valve group")
_GENERIC_TEXT = re.compile(r"^(status|close|text|open|atk|ok|\[\]|pressure|current|voltage)\s*:?$", re.I)


def type_label(model):
    for key, label in TYPE_LABELS:
        if key.lower() in model.lower():
            return label
    return re.sub(r"^res_(met|fonc)_(BL_)?", "", model).replace("_", " ")


def pretty_name(name):
    """Instance name for display: no COOX prefix, no trailing instance number."""
    name = re.sub(r"^res_(met|fonc)_(BL_)?", "", name)
    name = re.sub(r"_\d{3}$", "", name)
    return name.replace("_", " ")


def valid_device(name):
    return bool(name) and name.count("/") == 2 and " " not in name and "\n" not in name


def split_attribute(props):
    device = (props.get("deviceName") or "").strip()
    attribute = (props.get("attributeName") or props.get("completeAttributeName") or "").strip()
    if attribute.count("/") >= 3:
        device, attribute = attribute.rsplit("/", 1)
    return device, attribute


def _confirm(props):
    return props.get("textAskConfirmation") or ("Are you sure ?" if props.get("askConfirmation") else None)


def _skip_reason(cls, short):
    if "passerelle" in cls:
        return "Passerelle sequence widgets"
    if short in ("Scan2DViewer",) or "Chart" in short:
        return "scan viewers and charts"
    if "Image" in short or "SpectrumTable" in short or "RotaryImageViewer" in short:
        return "image and spectrum viewers"
    if short == "ExecuteShellButton":
        return "buttons that start a program on the workstation"
    if short in LOCAL_INPUT:
        return "local input fields driven by COOX scripts"
    if short == "PropertyDeviceField":
        return "device property fields"
    return None


def extract(items, device_index, instances):
    """items: flattened items of one view or panel. Returns the screen description."""
    entries, order = {}, []
    skipped, links, unresolved = {}, [], 0

    def entry(device, item):
        key = device.lower()
        if key not in entries:
            inst = instances.get(device_index.get(key))
            entries[key] = {
                "device": device,
                "title": pretty_name(inst["name"]) if inst else device.rsplit("/", 1)[-1].upper(),
                "type": type_label(inst["model"]) if inst else "",
                "instance": device_index.get(key),
                "caption": "", "state": False, "status": False, "state_labels": {},
                "attrs": [], "commands": [], "combo": False,
                "_box": [item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"]],
            }
            order.append(key)
        box = entries[key]["_box"]
        box[0], box[1] = min(box[0], item["x"]), min(box[1], item["y"])
        box[2], box[3] = max(box[2], item["x"] + item["w"]), max(box[3], item["y"] + item["h"])
        return entries[key]

    def add_attr(e, name, kind, editable, confirm):
        for a in e["attrs"]:
            if a["name"].lower() == name.lower():
                a["editable"] = a["editable"] or editable
                a["confirm"] = a["confirm"] or confirm
                return
        e["attrs"].append({"name": name, "kind": kind, "editable": bool(editable), "confirm": confirm})

    def add_command(e, name, label, confirm, argument=False):
        if name and not any(c["name"].lower() == name.lower() for c in e["commands"]):
            e["commands"].append({"name": name, "label": label or name, "confirm": confirm, "argument": argument})

    for item in items:
        action = item.get("action") or {}
        if action.get("type") == "VIEW_SWITCH" and action.get("target"):
            text = (item.get("text") or item.get("props", {}).get("textButton") or "").strip()
            if not any(l["target"].lower() == action["target"].lower() for l in links):
                links.append({"text": " ".join(text.split()), "target": action["target"]})
        if item["kind"] != "bean":
            continue
        cls, props = item["cls"], item["props"]
        short = cls.rsplit(".", 1)[-1]
        reason = _skip_reason(cls, short)
        if reason:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        if short in DECORATION:
            continue
        device, attribute = split_attribute(props)
        if not valid_device(device):
            unresolved += 1
            continue
        e = entry(device, item)
        if short in STATE_CLASSES:
            e["state"] = True
            if short == "DeviceStateStatusPanel":
                e["status"] = True
            for key, value in props.items():
                if key.endswith("Label") and key[:-5].isupper() and isinstance(value, str) and value:
                    e["state_labels"][key[:-5]] = value
        elif short in NUMBER_CLASSES and attribute:
            add_attr(e, attribute, "number", short in SETPOINT_CLASSES or props.get("valueEditable"), _confirm(props))
        elif short in STRING_CLASSES and attribute:
            add_attr(e, attribute, "string", short.endswith("Combo") or props.get("valueEditable"), _confirm(props))
        elif short in BOOL_CLASSES and attribute:
            add_attr(e, attribute, "bool", short != "NumberScalarAlarm" and props.get("enabled", True) is not False,
                     _confirm(props))
        elif short in ("CommandButton", "CommandExecutionInOneShot"):
            add_command(e, (props.get("commandName") or "").strip(), props.get("textButton"), _confirm(props))
        elif short == "CommandStartStopButton":
            add_command(e, props.get("commandNameStart"), None, "Are you sure ?")
            add_command(e, props.get("commandNameStop"), None, "Are you sure ?")
        elif short in ("CommandBinaryButton", "CommandAttributeCheckBox"):
            add_command(e, props.get("commandName1"), props.get("textButton1"), _confirm(props) or "Are you sure ?")
            add_command(e, props.get("commandName0"), props.get("textButton0"), _confirm(props) or "Are you sure ?")
        elif short == "CommandScalarField":
            add_command(e, (props.get("commandName") or "").strip(), props.get("textButton"), "Are you sure ?", True)
        elif short == "CommandDeviceCombo":
            e["combo"] = True
        else:
            skipped["other widgets (%s)" % short] = skipped.get("other widgets (%s)" % short, 0) + 1

    _captions(items, entries)
    ordered = sorted(order, key=lambda k: (int(entries[k]["_box"][1] // 45), entries[k]["_box"][0]))
    devices = []
    for key in ordered:
        e = entries[key]
        del e["_box"]
        devices.append(e)
    return {"devices": devices, "links": links, "not_reproduced": skipped, "unresolved": unresolved}


def _captions(items, entries):
    """Give a device the text written on its left in the COOX screen (same row),
    e.g. "VE 4 : Vanne P. Ionique/Main Chamber". Ambiguous texts are not used."""
    texts = [i for i in items if i["kind"] == "graphic" and len((i.get("text") or "").strip()) >= 4
             and not _GENERIC_TEXT.match(i["text"].strip()) and not i.get("layer") and "action" not in i]
    claims = {}
    for key, e in entries.items():
        x0, y0, x1, y1 = e["_box"]
        if y1 - y0 > 70:                                # a device spread over a large area: no single row
            continue
        best = None
        for t in texts:
            centre = t["y"] + t["h"] / 2.0
            gap = x0 - (t["x"] + t["w"])
            if y0 - 6 <= centre <= y1 + 6 and -10 <= gap <= 260 and t["h"] <= 60:
                if best is None or gap < best[0]:
                    best = (gap, id(t), " ".join(t["text"].split()))
        if best:
            claims.setdefault(best[1], []).append((key, best[2]))
    for owners in claims.values():
        if len(owners) == 1:
            entries[owners[0][0]]["caption"] = owners[0][1]
