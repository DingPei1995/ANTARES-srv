#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
READ-ONLY scan of a copy of the MBS analyser software (A1Soft) on a PC, to learn what the spatial lens mode
(L4MSpat5) gives on the detector: the name, unit and range of its non-energy axis (XScaleName / XScaleMin / Mult),
and whether GenAcqTE.vi can run without the analyser (demo / simulation), for a later local test with
tools/mbs_tcp_probe.py. Nothing is written in A1Soft; no program is started.

    python a1soft_lens_scan.py                       A1Soft in D:\\Codes\\A1Soft
    python a1soft_lens_scan.py "C:\\A1Soft"           another folder

It writes a1soft_lens_report_<time>.txt in the current folder (upload it):
  1. the tree of the folder (folders, files with their size), the CALIB folder in full;
  2. every text file whose name or content speaks of the lens modes (Spat, Ang, LensMode, lens table ...): the
     matching lines with 3 lines around them;
  3. the configuration files named in GenAcqTE.vi's TCP server (EpicsPar.txt, HardwareDefinitions.txt ...) in full;
  4. the readable strings of the LabVIEW files (.vi, .ctl, .llb, .lvproj) that speak of scales, lens modes, demo or
     simulation (LabVIEW keeps the texts of front panels and some constants readable).
Only the standard library of Python 3 is used.
"""
import os
import re
import sys
import time

DEFAULT = r"D:\Codes\A1Soft"
TEXT_EXT = {".txt", ".ini", ".cfg", ".conf", ".csv", ".dat", ".len", ".lens", ".tab", ".xml", ".json", ".py",
            ".par", ".def", ".log", ".md", ".h", ".c", ".cpp", ".m", ".tbl", ".lut", ".mbs", ""}
LV_EXT = {".vi", ".ctl", ".llb", ".lvproj", ".lvlib", ".vit"}
FULL = re.compile(r"(epicspar|hardwaredefinitions|lens|lmlist|spat)", re.I)
WORDS = re.compile(r"(spat|L4M|L4Ang|lens ?mode|lensmode|lens table|xscale|x scale|yscale|y scale|scale ?name|"
                   r"position \(|angle \(|magnif|demo|simulat|dummy|no detector|offline)", re.I)
LV_WORDS = re.compile(r"(spat|lens ?mode|xscale|x ?scale|scale ?name|position|angle|demo|simulat|dummy|offline|"
                      r"tangoinstance|epics)", re.I)
MAX_TEXT = 20 * 1024 * 1024
MAX_LV = 60 * 1024 * 1024
MAX_FULL = 400                                      # lines of a configuration file printed in full


def is_text(raw):
    if not raw:
        return True
    sample = raw[:4096]
    if b"\x00" in sample:
        return False
    odd = sum(1 for b in sample if b < 9 or 13 < b < 32)
    return odd < len(sample) * 0.02


def decode(raw):
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", "replace")


def strings(raw, least=5):
    for m in re.finditer(rb"[\x20-\x7e]{%d,}" % least, raw):
        yield m.group().decode("ascii")


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    out_path = os.path.abspath("a1soft_lens_report_%s.txt" % stamp)
    out = open(out_path, "w", encoding="utf-8")

    def say(text=""):
        print(text)
        out.write(text + "\n")

    say("=== A1Soft lens modes - READ ONLY scan of %s" % root)
    say("time %s, Python %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), sys.version.split()[0]))
    if not os.path.isdir(root):
        say("NOT A FOLDER: %s" % root)
        out.close()
        return 2
    files = []
    say("\n=== 1. The tree (CALIB in full; elsewhere folders and the files of 3 levels)")
    for folder, dirs, names in os.walk(root):
        dirs.sort()
        rel = os.path.relpath(folder, root)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        in_calib = "calib" in rel.lower()
        if depth <= 3 or in_calib:
            say("[%s]" % rel)
        for name in sorted(names):
            path = os.path.join(folder, name)
            try:
                size = os.path.getsize(path)
            except OSError:
                size = -1
            files.append((path, name, size))
            if depth <= 3 or in_calib:
                say("    %-60s %12d" % (name, size))
    say("files: %d" % len(files))

    say("\n=== 2. Text files about the lens modes (matching lines, 3 lines around)")
    full = []
    for path, name, size in files:
        ext = os.path.splitext(name)[1].lower()
        if ext not in TEXT_EXT or not 0 < size <= MAX_TEXT:
            continue
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError as exc:
            say("NOT READ %s: %s" % (path, exc))
            continue
        if not is_text(raw):
            continue
        if FULL.search(name):
            full.append((path, raw))
        lines = decode(raw).splitlines()
        hits = [i for i, line in enumerate(lines) if WORDS.search(line)]
        if not hits and not WORDS.search(name):
            continue
        say("\n--- %s (%d lines, %d matching)" % (os.path.relpath(path, root), len(lines), len(hits)))
        shown = set()
        for i in hits[:80]:
            for j in range(max(0, i - 3), min(len(lines), i + 4)):
                if j not in shown:
                    shown.add(j)
                    say("%6d%s %s" % (j + 1, ">" if j == i else " ", lines[j][:300]))
            say("       ...")
        if len(hits) > 80:
            say("       (%d more matching lines not shown)" % (len(hits) - 80))

    say("\n=== 3. Configuration and lens files in full (first %d lines)" % MAX_FULL)
    for path, raw in full:
        lines = decode(raw).splitlines()
        say("\n--- %s (%d lines)" % (os.path.relpath(path, root), len(lines)))
        for i, line in enumerate(lines[:MAX_FULL]):
            say("%6d  %s" % (i + 1, line[:300]))

    say("\n=== 4. Readable strings of the LabVIEW files about scales, lens modes, demo, simulation")
    for path, name, size in files:
        if os.path.splitext(name)[1].lower() not in LV_EXT or not 0 < size <= MAX_LV:
            continue
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError:
            continue
        found = []
        for text in strings(raw):
            if LV_WORDS.search(text) and text not in found:
                found.append(text)
        if found:
            say("\n--- %s (%d bytes)" % (os.path.relpath(path, root), size))
            for text in found[:60]:
                say("    %s" % text[:200])
            if len(found) > 60:
                say("    (%d more)" % (len(found) - 60))
    say("\n=== Done. Report: %s" % out_path)
    out.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
