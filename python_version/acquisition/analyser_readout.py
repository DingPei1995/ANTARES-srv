# -*- coding: utf-8 -*-
"""
Everything GenAcqTE.vi shows and lets one change, as ONE list: the sections of the Analyser page
(ui/analyser_page.py), the readings of the API (Service.analyser_readings) and the snapshot files.

The sections follow the front panel of GenAcqTE.vi (clusters read from the VI file, 2026-11-25):
    Acquisition         State, Act. scans, Tot. steps, AddFMS, OverRange  +  Start / Stop / StartLD / DetectorOff
    Region parameters   (cluster RegionParam) AcqMode, Lens Mode, PASS ENERGY, Start / Center / End K.E.,
                        Step Size, Width, No Steps, Frames, No Scans, First Energy
    Deflectors          DeflX, DeflY, SpinOffs
    Detector window     StartX, EndX, StartY, EndY, NoSlices
    Detector parameters (cluster DetectorPar) Discr, ADCMask, PCntType, PcMask, SoftBinX/Y, ADCOffset,
                        ADC MODE, RadCorr, PcntON, MaxCount, GlobParam
    Scales              EScale*, XScale* (LScale on the panel), YScale*, NoESteps, CKE, VoltStep
    Lists               LMList, PEList
Checked on the beamline 2026-11-24 (Run_Beamline_Check.bat): every item is read on the real device;
Continue, YScaleNane and OverRArr are left out (NOT_SERVED below).
Labels are the front-panel captions; the Tango attribute (i12-m-cx1/ex/mbs, ..\\POGO\\MBSAcquisition.xmi)
is in the tooltip. The list itself is config/acquisition.json, block "analyser_page": a field is
    [front-panel caption, Tango attribute, kind, settable]
kind: number | int | string | bool | list | choice (choice: the drop-down list comes from "choices").
settable=false: shown only (change it in GenAcqTE.vi).
"""
import time

DEFAULT_SECTIONS = [
    {"title": "Acquisition", "key": "acquisition", "fields": [
        ["Act. scans", "ActScans", "int", False], ["Tot. steps", "TotSteps", "int", False], ["AddFMS", "AddFMS", "int", False],
        ["OverRange", "OverRange", "bool", False], ["U485 open", "U485OPEN", "bool", False]]},
    {"title": "Region parameters (RegionParam)", "key": "region", "fields": [
        ["AcqMode", "Acquisition", "choice", True], ["Lens Mode", "LensMode", "choice", True],
        ["PASS ENERGY", "PASSENERGY", "choice", True], ["Start K.E.", "StartKE", "number", True],
        ["Center K.E.", "CenterKE", "number", True], ["End K.E.", "EndKE", "number", True],
        ["Step Size", "StepSize", "number", True], ["Width", "Width", "number", True],
        ["No Steps", "NoSteps", "int", False], ["Frames", "Frames", "int", True],
        ["No Scans", "NoScans", "int", True], ["First Energy", "FirstEnergy", "number", False]]},
    {"title": "Deflectors", "key": "deflectors", "fields": [
        ["DeflX", "DeflX", "number", True], ["DeflY", "DeflY", "number", True],
        ["SpinOffs", "SpinOffs", "number", False]]},
    {"title": "Detector window", "key": "window", "fields": [
        ["StartX", "StartX", "int", True], ["EndX", "EndX", "int", True], ["StartY", "StartY", "int", True],
        ["EndY", "EndY", "int", True], ["NoSlices", "NoSlices", "int", True]]},
    {"title": "Detector parameters (DetectorPar)", "key": "detector", "fields": [
        ["Discr", "Discr", "int", False], ["ADCMask", "ADCMask", "int", False],
        ["PCntType", "PCntType", "int", False], ["PcMask", "PcMask", "int", False],
        ["SoftBinX", "SoftBinX", "int", False], ["SoftBinY", "SoftBinY", "int", False],
        ["ADCOffset", "ADCOffset", "int", False], ["ADC MODE", "ADCMODE", "bool", False],
        ["RadCorr", "RadCorr", "bool", False], ["PcntON", "PcntON", "bool", False],
        ["MaxCount", "MaxCount", "int", False], ["GlobParam", "GlobParam", "bool", False]]},
    {"title": "Scales (EScale, LScale)", "key": "scales", "fields": [
        ["EScale min", "EScaleMin", "number", False], ["EScale max", "EScaleMax", "number", False],
        ["EScale mult", "EScaleMult", "number", False], ["EScale name", "EScaleName", "string", False],
        ["No E steps", "NoESteps", "int", False], ["CKE", "CKE", "number", False],
        ["LScale min", "XScaleMin", "number", False], ["LScale max", "XScaleMax", "number", False],
        ["LScale mult", "XScaleMult", "number", False], ["LScale name", "XScaleName", "string", False],
        ["YScale min", "YScaleMin", "number", False], ["YScale max", "YScaleMax", "number", False],
        ["YScale mult", "YScaleMult", "number", False], ["VoltStep", "VoltStep", "int", False]]},
    {"title": "Lists", "key": "lists", "fields": [
        ["Lens modes (LMList)", "LMList", "list", False], ["Pass energies (PEList)", "PEList", "list", False]]},
]
# In the xmi but never served by GenAcqTE.vi (DevFailed on every read, 2026-11-12 and 2026-11-24, also during
# acquisitions): not on the page, so that they do not fail every second. Add them back in analyser_page.sections
# if a new version of the VI serves them.
NOT_SERVED = ("Continue", "YScaleNane", "OverRArr")
DEFAULT_COMMANDS = [["Start", "Start"], ["Stop", "Stop"], ["StartLD", "Start LD"], ["DetectorOff", "Detector off"]]
DEFAULT_CHOICES = {"Acquisition": ["Fixed", "Swept", "FixedTrigd", "Dither"], "LensMode": "LMList",
                   "PASSENERGY": "PEList"}


def error_text(exc, limit=200):
    """One readable line for any error; a Tango DevFailed gives its reason and description, not 'DevFailed['."""
    try:
        from tango_access import errors
        text = errors.short(exc)
    except Exception:
        text = " ".join(str(exc).split()) or type(exc).__name__
    return text[:limit]


def page_config(config):
    """The block analyser_page with its defaults: sections, commands, choices, image settings."""
    spec = dict(config.get("analyser_page") or {})
    spec.setdefault("sections", DEFAULT_SECTIONS)
    spec.setdefault("commands", DEFAULT_COMMANDS)
    spec["choices"] = dict(DEFAULT_CHOICES, **(spec.get("choices") or {}))
    spec.setdefault("image_attribute", (config.get("analyser", {}).get("attributes") or {}).get("image", "Image32"))
    spec.setdefault("image_period_s", 1.0)
    spec.setdefault("angle_axis", ["XScaleMin", "XScaleMult", "XScaleName"])
    spec.setdefault("energy_axis", ["EScaleMin", "EScaleMult", "EScaleName"])
    return spec


def fields(config):
    """[(section key, caption, attribute, kind, settable), ...] in page order."""
    out = []
    for section in page_config(config)["sections"]:
        for field in section["fields"]:
            caption, attribute, kind = field[0], field[1], field[2]
            out.append((section["key"], caption, attribute, kind, bool(field[3]) if len(field) > 3 else False))
    return out


def image_axes(read):
    """(angles, energies, angle label, energy label) of Image32 from the scale attributes.
    read(attribute) -> value or None. Axes are [first, step, n] without n (filled by the image)."""
    def axis(first, step):
        try:
            return [float(read(first)), float(read(step)) or 1.0]
        except (TypeError, ValueError):
            return None
    angles = axis("XScaleMin", "XScaleMult")
    energies = axis("EScaleMin", "EScaleMult")
    a_name = read("XScaleName") or "Angle (deg)"
    e_name = read("EScaleName") or "Kinetic energy (eV)"
    return angles, energies, str(a_name), str(e_name)


def read_all(gateway, config, with_image=False):
    """Every field of the page, read now through the Gateway (reading only). For the API and for a
    comparison with the front panel of GenAcqTE.vi. Unreadable values carry their error."""
    device = config.get("analyser", {}).get("device", "i12-m-cx1/ex/mbs")
    out = {"device": device, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
           "mode": config.get("_mode", {}).get("mode"), "sections": {}}
    try:
        out["state"], out["status"] = gateway.read_state(device)
    except Exception as exc:
        out["state"], out["status"] = "NO ANSWER", error_text(exc, 300)
    cache = {}

    def read(attribute):
        if attribute not in cache:
            try:
                cache[attribute] = (gateway.read_attribute(device, attribute).get("value"), None)
            except Exception as exc:
                cache[attribute] = (None, error_text(exc))
        return cache[attribute]

    for key, caption, attribute, kind, settable in fields(config):
        value, error = read(attribute)
        if hasattr(value, "tolist"):
            value = value.tolist()
        row = {"label": caption, "attribute": attribute, "value": value, "settable": settable}
        if error:
            row["error"] = error
        out["sections"].setdefault(key, []).append(row)
    if with_image:
        out["image"] = image_summary(gateway, config, lambda a: read(a)[0])
    return out


def image_summary(gateway, config, read=None):
    """Shape, axes, total counts and the spectrum summed over the angles (EDC) of the image now."""
    from . import livedata
    device = config.get("analyser", {}).get("device", "i12-m-cx1/ex/mbs")
    spec = page_config(config)
    if read is None:
        def read(attribute):
            try:
                return gateway.read_attribute(device, attribute).get("value")
            except Exception:
                return None
    try:
        image = gateway.read_attribute(device, spec["image_attribute"]).get("value")
    except Exception as exc:
        return {"error": error_text(exc, 300)}
    return summarize_image(image, read)


def summarize_image(image, read):
    """image_summary from an image already read; read(attribute) gives the scale values."""
    from . import livedata
    arr = livedata.as_image(image)
    if arr is None:
        return {"error": "no image (%r)" % (type(image).__name__,)}
    angles, energies, a_name, e_name = image_axes(read)
    energies = energies + [arr.shape[1]] if energies else None
    angles = angles + [arr.shape[0]] if angles else None
    return {"shape": list(arr.shape), "rows": "angle (slices)", "columns": "energy steps", "total": float(arr.sum()),
            "max": float(arr.max()), "angles": angles, "energies": energies, "angle_label": a_name,
            "energy_label": e_name, "edc": [round(float(v), 3) for v in arr.sum(axis=0)]}
