"""Server test (2026-12-16): the printers this server can use, and printing to PDF - read only (one test page on
paper only after a Yes). Run by tools/archive/test_printers.sh (done on srv12 2026-12-16; archived).

Why (owner): COOX could print the screen (readings, data images); Python Control and the Beamtime Assistant are to
print too, on paper and to PDF. Before that: which printers srv11 / srv12 see.

1. The print system (CUPS): is it running, which server (a local one, or a remote one set in client.conf), the
   printers, their state and connection, the default printer, the user's own default (lpoptions).
2. What the programs will see: Qt's list of printers and its default (PyQt5's QtPrintSupport, the same as the
   print dialog of the programs) in the "antares" environment.
3. PDF: a test page written by Qt to reports/print_test_<server>_<time>.pdf (fonts, page size, a picture).
4. Only with --print yes: ONE test page to the default printer (or --printer NAME), through Qt as the programs will.
Host names and IP addresses in the printers' addresses are masked (the report is public).
"""
import argparse
import os
import re
import shutil
import socket
import subprocess
import sys
import time

IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
URI_HOST = re.compile(r"(://)([^/:@\s]+@)?([^/:\s]+)")


def mask(text):
    text = URI_HOST.sub(lambda m: m.group(1) + (m.group(2) or "") + _host(m.group(3)), str(text))
    return IP.sub("x.x.x.x", text)


def _host(name):
    return name if name in ("localhost", "127.0.0.1") else name[:2] + "***"


def show(text=""):
    print(mask(text), flush=True)


def run(args, timeout=15):
    if not shutil.which(args[0]):
        return None, "(%s not installed)" % args[0]
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return done.returncode, (done.stdout + done.stderr).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)


def cups():
    print("=== 1. The print system (CUPS)")
    for args in (["lpstat", "-r"], ["lpstat", "-H"], ["lpstat", "-d"], ["lpstat", "-p", "-l"], ["lpstat", "-v"],
                 ["lpstat", "-a"], ["lpoptions"]):
        code, text = run(args)
        show("  $ %s   (exit %s)" % (" ".join(args), code))
        for line in (text or "(nothing)").splitlines()[:40]:
            show("      " + line)
    for path in ("/etc/cups/client.conf", os.path.expanduser("~/.cups/client.conf"), os.path.expanduser("~/.cups/lpoptions")):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                lines = [l.strip() for l in fh if l.strip() and not l.startswith("#")]
            show("  %s: %s" % (path, "; ".join(lines) or "(empty)"))
        except OSError:
            pass
    show("  CUPS_SERVER=%s" % os.environ.get("CUPS_SERVER", "(not set)"))


def qt(pdf_path, print_to=None, printer_name=None):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtCore import QRectF, Qt
    from PyQt5.QtGui import QColor, QFont, QImage, QPainter
    from PyQt5.QtPrintSupport import QPrinter, QPrinterInfo
    from PyQt5.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])                   # noqa: F841
    print("\n=== 2. What the programs will see (Qt's printers, PyQt5 QtPrintSupport)")
    names = list(QPrinterInfo.availablePrinterNames())
    show("  printers: %s" % (", ".join(names) or "NONE"))
    show("  default: %s" % (QPrinterInfo.defaultPrinterName() or "NONE"))
    mine = lpoptions_default()
    if mine and mine not in names:
        show("  NOTE: this account's default printer (~/.cups/lpoptions) is '%s', which does not exist: the programs "
             "would find no default. 'lpoptions -d %s' (or the printer settings) would set an existing one."
             % (mine, names[0] if names else "<printer>"))
    for info in QPrinterInfo.availablePrinters():
        sizes = [s.name() for s in info.supportedPageSizes()][:6]
        show("  - %s: %s, state %s, colour %s, pages %s" % (
            info.printerName(), info.description() or info.makeAndModel() or "-", int(info.state()),
            "yes" if info.supportedColorModes() and len(info.supportedColorModes()) > 1 else "?", ", ".join(sizes)))

    def page(printer, title):
        painter = QPainter(printer)
        rect = printer.pageRect(QPrinter.DevicePixel)
        dpi = printer.resolution()
        painter.setFont(QFont("Sans", 16, QFont.Bold))
        painter.drawText(QRectF(0, 0, rect.width(), dpi * 0.6), Qt.AlignLeft | Qt.AlignVCenter, title)
        painter.setFont(QFont("Sans", 10))
        painter.drawText(QRectF(0, dpi * 0.6, rect.width(), dpi * 0.4), Qt.AlignLeft,
                         "%s   %s   user %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), socket.gethostname(),
                                                 os.environ.get("USER", "?")))
        image = QImage(256, 64, QImage.Format_RGB32)
        for x in range(256):
            for y in range(64):
                image.setPixel(x, y, QColor.fromHsv(x * 359 // 255, 220, 230).rgb())
        painter.drawImage(QRectF(0, dpi * 1.2, rect.width() * 0.6, rect.width() * 0.15), image)
        painter.setFont(QFont("Sans", 11))
        painter.drawText(QRectF(0, dpi * 1.4 + rect.width() * 0.15, rect.width(), dpi * 2), Qt.TextWordWrap,
                         "ANTARES print test: a title, this text, a colour bar. If this page is readable and the "
                         "colours are right, the programs can print here.\nPage test ANTARES : si cette page est "
                         "lisible, les programmes peuvent imprimer ici.")
        painter.end()

    print("\n=== 3. PDF (written by Qt, as the programs will)")
    printer = QPrinter(QPrinter.HighResolution)
    printer.setOutputFormat(QPrinter.PdfFormat)
    printer.setOutputFileName(pdf_path)
    page(printer, "ANTARES print test (PDF)")
    size = os.path.getsize(pdf_path) if os.path.exists(pdf_path) else 0
    show("  %s: %s (%d bytes)" % (pdf_path, "written" if size > 1000 else "NOT written", size))
    result = "not asked"
    if print_to == "yes":
        print("\n=== 4. ONE test page on paper")
        name, why = choose_printer(printer_name, QPrinterInfo.defaultPrinterName(), names)
        show("  printer: %s (%s)" % (name or "NONE", why))
        if not name:
            result = "NOT printed: %s" % why
        else:
            printer = QPrinter(QPrinterInfo.printerInfo(name), QPrinter.HighResolution)
            printer.setOutputFormat(QPrinter.NativeFormat)
            page(printer, "ANTARES print test (paper)")
            time.sleep(3)
            code, text = run(["lpstat", "-o"])
            done_code, done = run(["lpstat", "-W", "completed", "-o"])
            result = "sent to %s" % name
            show("  sent to %s; queue now: %s" % (name, text or "(empty: it left this server)"))
            show("  last finished jobs: %s" % ("; ".join((done or "-").splitlines()[-3:])))
        show("  " + result)
    return names, result


def choose_printer(asked, default, names):
    """(printer, why): the one asked; else the default (Qt's, from CUPS and the user's lpoptions) if it exists; else
    the only printer. srv12 2026-12-16: one queue (antares-printer1), no system default, and the account's lpoptions
    named a printer that does not exist (antares-printer1-helium): the page was not printed."""
    if asked:
        return (asked, "asked") if asked in names else (None, "%s is not a printer here (%s)" % (asked, ", ".join(names)))
    if default and default in names:
        return default, "the default printer"
    if len(names) == 1:
        return names[0], "the only printer (no usable default%s)" % (": %s does not exist" % default if default else "")
    return None, "no default printer and %d printers: give one (the box asks for its name)" % len(names)


def lpoptions_default():
    """The user's own default (~/.cups/lpoptions 'Default ...'), even when it names no printer."""
    try:
        with open(os.path.expanduser("~/.cups/lpoptions"), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("Default "):
                    return line.split()[1].split("/")[0]
    except (OSError, IndexError):
        pass
    return ""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pdf", default="print_test.pdf")
    parser.add_argument("--print", dest="paper", default="no")
    parser.add_argument("--printer")
    args = parser.parse_args(argv)
    cups()
    try:
        names, result = qt(args.pdf, args.paper.strip().lower(), args.printer)
    except ImportError as exc:
        print("\nPyQt5's QtPrintSupport is not available here (%s): run this on srv11 / srv12." % exc)
        names, result = [], "not possible"
    print("\nprinters: %s | test page: %s" % (len(names), result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
