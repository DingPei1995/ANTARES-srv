# -*- coding: utf-8 -*-
"""Builds the technical documents of ANTARES-srv (Python Control and the Beamtime Assistant) as PDF: three documents,
each kept up to date on its own (owner, 2026-12-17):

    Part 1  Architecture and hardware maintenance      content_architecture.py   (stable: changes rarely)
    Part 2  User interface and functions: how to change them   content_ui.py     (changes with the functions)
    Part 3  AI assistant and agent interfaces          content_ai.py             (waits for SOLEIL's permission)

    python build_pdf.py                  -> all three, in <ANTARES-srv>/docs/technical/
    python build_pdf.py ui               -> one of them (architecture | ui | ai)
    python diagrams.py en                -> figures/en (run first when a diagram changed)
    python preview.py <pdf> <folder>     contact sheets for a visual check

Text: content_<part>.py; code excerpts: snippets.py. Images: "shot" = docs/python_control/screenshots (Python
Control's tests with --shots), "asset" = a path from the top of ANTARES-srv (e.g. docs/beamtime_assistant/images/...),
"fig" = figures/en. Fonts: Arial / Consolas on Windows, else Liberation Sans / Mono (the same metrics) or DejaVu.
Needs reportlab, matplotlib, pypdfium2 (preview). Developer tool.
"""
import importlib
import os
import re
import sys

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame, Image, KeepTogether, NextPageTemplate,
                                PageBreak, PageTemplate, Paragraph, Preformatted, Spacer, Table, TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents

from snippets import S

HERE = os.path.dirname(os.path.abspath(__file__))     # ANTARES-srv/docs/technical/tools
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))     # ANTARES-srv
SHOTS = os.path.join(ROOT, "docs", "python_control", "screenshots")
OUT = os.path.join(ROOT, "docs", "technical")
FONT_SETS = [   # (folder, body, bold, italic, bold italic, code, code bold)
    (r"C:\Windows\Fonts", "arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf", "consola.ttf", "consolab.ttf"),
    ("/usr/share/fonts/truetype/liberation", "LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf",
     "LiberationSans-Italic.ttf", "LiberationSans-BoldItalic.ttf", "LiberationMono-Regular.ttf",
     "LiberationMono-Bold.ttf"),
    ("/usr/share/fonts/truetype/dejavu", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans-Oblique.ttf",
     "DejaVuSans-BoldOblique.ttf", "DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf"),
]
FONTS = next(f for f in FONT_SETS if all(os.path.exists(os.path.join(f[0], n)) for n in f[1:]))

for name, file in zip(("Body", "Body-Bold", "Body-Italic", "Body-BoldItalic", "Code", "Code-Bold"), FONTS[1:]):
    pdfmetrics.registerFont(TTFont(name, os.path.join(FONTS[0], file)))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold", italic="Body-Italic",
                              boldItalic="Body-BoldItalic")
pdfmetrics.registerFontFamily("Code", normal="Code", bold="Code-Bold", italic="Code", boldItalic="Code-Bold")

INK = colors.HexColor("#1d2330")
ACCENT = colors.HexColor("#1f4e9c")
MUTED = colors.HexColor("#5a6270")
RULE = colors.HexColor("#c9d2e3")
CODE_BG = colors.HexColor("#f4f6fa")
NOTE_BG = colors.HexColor("#fff8e1")
NOTE_EDGE = colors.HexColor("#e0b84a")
SAFE_BG = colors.HexColor("#fdecec")
SAFE_EDGE = colors.HexColor("#c0392b")

PAGE_W, PAGE_H = A4
MARGIN = 18 * mm
TEXT_W = PAGE_W - 2 * MARGIN

ST = {
    "body": ParagraphStyle("body", fontName="Body", fontSize=9.6, leading=13.6, textColor=INK, spaceAfter=5),
    "small": ParagraphStyle("small", fontName="Body", fontSize=8.2, leading=10.8, textColor=INK),
    "cell": ParagraphStyle("cell", fontName="Body", fontSize=8.1, leading=10.4, textColor=INK),
    "cellh": ParagraphStyle("cellh", fontName="Body-Bold", fontSize=8.1, leading=10.4, textColor=colors.white),
    "bullet": ParagraphStyle("bullet", fontName="Body", fontSize=9.6, leading=13.2, textColor=INK, leftIndent=13,
                             bulletIndent=3, spaceAfter=2.5),
    "h1": ParagraphStyle("h1", fontName="Body-Bold", fontSize=17, leading=21, textColor=ACCENT, spaceBefore=4,
                         spaceAfter=9, keepWithNext=1),
    "h2": ParagraphStyle("h2", fontName="Body-Bold", fontSize=12.4, leading=16, textColor=INK, spaceBefore=10,
                         spaceAfter=5, keepWithNext=1),
    "h3": ParagraphStyle("h3", fontName="Body-Bold", fontSize=10.4, leading=14, textColor=ACCENT, spaceBefore=7,
                         spaceAfter=3, keepWithNext=1),
    "caption": ParagraphStyle("caption", fontName="Body-Italic", fontSize=8.3, leading=11, textColor=MUTED,
                              alignment=TA_CENTER, spaceBefore=3, spaceAfter=10),
    "codetitle": ParagraphStyle("codetitle", fontName="Body-Bold", fontSize=8.2, leading=10.5, textColor=MUTED,
                                spaceBefore=4, spaceAfter=1.5, keepWithNext=1),
    "code": ParagraphStyle("code", fontName="Code", fontSize=7.45, leading=9.4, textColor=colors.HexColor("#1b2433"),
                           backColor=CODE_BG, borderColor=RULE, borderWidth=0.6, borderPadding=(5, 6, 5, 6),
                           leftIndent=6, rightIndent=6, spaceBefore=3, spaceAfter=10),
    "toc1": ParagraphStyle("toc1", fontName="Body-Bold", fontSize=10, leading=15, leftIndent=0, textColor=INK),
    "toc2": ParagraphStyle("toc2", fontName="Body", fontSize=9, leading=12.5, leftIndent=16, textColor=INK),
}


def md(text):
    """Small inline markup: `code`, **bold**, *italic*. Everything else is escaped."""
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    spans = []

    def keep(match):
        spans.append(match.group(1))
        return "\x00%d\x00" % (len(spans) - 1)
    text = re.sub(r"`([^`]+)`", keep, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", r"<i>\1</i>", text)
    return re.sub("\x00(\\d+)\x00", lambda m: '<font name="Code" size="8.6" color="#9b2c2c">%s</font>'
                  % spans[int(m.group(1))], text)


class Doc(BaseDocTemplate):
    def __init__(self, path, meta):
        BaseDocTemplate.__init__(self, path, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN,
                                 topMargin=20 * mm, bottomMargin=18 * mm, title=meta["title"],
                                 author=meta["author"], subject=meta["subject"])
        self.meta = meta
        frame = Frame(MARGIN, 18 * mm, TEXT_W, PAGE_H - 38 * mm, id="body", leftPadding=0, rightPadding=0,
                      topPadding=0, bottomPadding=0)
        cover = Frame(MARGIN, 18 * mm, TEXT_W, PAGE_H - 36 * mm, id="cover", leftPadding=0, rightPadding=0)
        self.addPageTemplates([PageTemplate("cover", [cover], onPage=self._cover),
                               PageTemplate("body", [frame], onPage=self._page)])

    def _cover(self, canvas, doc):
        canvas.saveState()
        canvas.setFillColor(ACCENT)
        canvas.rect(0, PAGE_H - 62 * mm, PAGE_W, 62 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.HexColor("#163a76"))
        canvas.rect(0, PAGE_H - 66 * mm, PAGE_W, 4 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Body-Bold", 11)
        canvas.drawString(MARGIN, PAGE_H - 20 * mm, self.meta["cover_kicker"])
        size = 25                                       # the title shrinks to fit the page width
        while size > 14 and canvas.stringWidth(self.meta["cover_title"], "Body-Bold", size) > TEXT_W:
            size -= 1
        canvas.setFont("Body-Bold", size)
        canvas.drawString(MARGIN, PAGE_H - 35 * mm, self.meta["cover_title"])
        canvas.setFont("Body", 13)
        y = PAGE_H - 45 * mm                            # the subtitle wraps (two lines at most)
        line = ""
        for word in self.meta["cover_subtitle"].split():
            if line and canvas.stringWidth(line + " " + word, "Body", 13) > TEXT_W:
                canvas.drawString(MARGIN, y, line)
                y, line = y - 6 * mm, word
            else:
                line = (line + " " + word).strip()
        canvas.drawString(MARGIN, y, line)
        canvas.setFont("Body", 9)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN, 12 * mm, self.meta["footer"])
        canvas.restoreState()

    def _page(self, canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.6)
        canvas.line(MARGIN, PAGE_H - 13 * mm, PAGE_W - MARGIN, PAGE_H - 13 * mm)
        canvas.setFont("Body", 7.8)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN, PAGE_H - 11 * mm, self.meta["header"])
        canvas.drawRightString(PAGE_W - MARGIN, PAGE_H - 11 * mm, self.meta["header_right"])
        canvas.line(MARGIN, 13 * mm, PAGE_W - MARGIN, 13 * mm)
        canvas.drawString(MARGIN, 9 * mm, self.meta["footer"])
        canvas.drawRightString(PAGE_W - MARGIN, 9 * mm, "%s %d" % (self.meta["page"], doc.page))
        canvas.restoreState()

    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph) and getattr(flowable, "toc_level", None) is not None:
            key = "h%d" % id(flowable)
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(flowable.toc_plain, key, level=flowable.toc_level, closed=False)
            self.notify("TOCEntry", (flowable.toc_level, flowable.toc_plain, self.page, key))


def heading(text, level, numbers):
    numbers[level] += 1
    for deeper in range(level + 1, len(numbers)):
        numbers[deeper] = 0
    if level == 0:
        label = "%d.  %s" % (numbers[0], text)
    elif level == 1:
        label = "%d.%d  %s" % (numbers[0], numbers[1], text)
    else:
        label = text
    p = Paragraph(md(label), ST["h%d" % (level + 1)])
    if level < 2:
        p.toc_level, p.toc_plain = level, label
    return p


def table(header, rows, widths=None, zebra=True, head_color=ACCENT):
    data = [[Paragraph(md(h), ST["cellh"]) for h in header]]
    data += [[Paragraph(md(str(c)), ST["cell"]) for c in row] for row in rows]
    if widths:
        total = float(sum(widths))
        widths = [TEXT_W * w / total for w in widths]
    t = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    style = [("BACKGROUND", (0, 0), (-1, 0), head_color),
             ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("GRID", (0, 0), (-1, -1), 0.4, RULE),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
             ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    if zebra:
        for i in range(1, len(data)):
            if i % 2 == 0:
                style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#f6f8fc")))
    t.setStyle(TableStyle(style))
    return t


def box(text, kind="note"):
    bg, edge = (NOTE_BG, NOTE_EDGE) if kind == "note" else (SAFE_BG, SAFE_EDGE)
    paragraphs = [Paragraph(md(line), ST["small"]) for line in text.split("\n\n")]
    t = Table([[paragraphs]], colWidths=[TEXT_W])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("LINEBEFORE", (0, 0), (0, -1), 3, edge),
                           ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return [t, Spacer(1, 8)]


def image(path, width_frac, caption, lead=None):
    from reportlab.lib.utils import ImageReader
    w, h = ImageReader(path).getSize()
    width = TEXT_W * width_frac
    height = width * h / float(w)
    limit = PAGE_H - 70 * mm
    if height > limit:
        width, height = width * limit / height, limit
    flow = ([lead] if lead is not None else []) + [Image(path, width=width, height=height)]
    if caption:
        flow.append(Paragraph(md(caption), ST["caption"]))
    return [KeepTogether(flow)]


def stat_tiles(items):
    cells = []
    for value, label in items:
        cells.append([Paragraph('<font name="Body-Bold" size="17" color="#1f4e9c">%s</font>' % value,
                                ParagraphStyle("v", alignment=TA_CENTER, leading=20)),
                      Paragraph(md(label), ParagraphStyle("l", fontName="Body", fontSize=7.8, leading=9.6,
                                                          alignment=TA_CENTER, textColor=MUTED))])
    per_row = 4
    rows = [cells[i:i + per_row] for i in range(0, len(cells), per_row)]
    while len(rows[-1]) < per_row:
        rows[-1].append("")
    t = Table(rows, colWidths=[TEXT_W / per_row] * per_row)
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, RULE), ("INNERGRID", (0, 0), (-1, -1), 0.6, RULE),
                           ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f7f9fd")),
                           ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    return [t, Spacer(1, 10)]


def pop_heading(story):
    """The heading just added (h2 / h3), removed from the story so it can be kept with what follows."""
    last = story[-1] if story else None
    if isinstance(last, Paragraph) and last.style.name in ("h2", "h3"):
        return story.pop()
    return None


PARTS = {"architecture": "content_architecture", "ui": "content_ui", "ai": "content_ai"}


def build(part):
    content = importlib.import_module(PARTS[part])
    meta, blocks = content.META, content.BLOCKS
    figures = os.path.join(HERE, "figures", "en")
    os.makedirs(OUT, exist_ok=True)
    out = os.path.join(OUT, meta["file"])
    doc = Doc(out, meta)
    story = [NextPageTemplate("cover"), Spacer(1, 62 * mm)]
    for kind, text in meta["cover_blocks"]:
        if kind == "p":
            story.append(Paragraph(md(text), ST["body"]))
        elif kind == "table":
            story.append(table(text[0], text[1], text[2], zebra=False))
            story.append(Spacer(1, 8))
        elif kind == "note":
            story += box(text)
    story += [NextPageTemplate("body"), PageBreak()]
    toc = TableOfContents()
    toc.levelStyles = [ST["toc1"], ST["toc2"]]
    toc.dotsMinLevel = 0
    story += [Paragraph(meta["toc"], ST["h1"]), toc, PageBreak()]

    numbers = [0, 0, 0]
    first_h1 = True
    for block in blocks:
        kind, args = block[0], block[1:]
        if kind == "h1":
            if not first_h1:
                story.append(PageBreak())
            first_h1 = False
            story.append(heading(args[0], 0, numbers))
        elif kind == "h2":
            story.append(CondPageBreak(42 * mm))
            story.append(heading(args[0], 1, numbers))
        elif kind == "h3":
            story.append(CondPageBreak(30 * mm))
            story.append(heading(args[0], 2, numbers))
        elif kind == "p":
            story.append(Paragraph(md(args[0]), ST["body"]))
        elif kind == "ul":
            for item in args[0]:
                story.append(Paragraph(md(item), ST["bullet"], bulletText="\u2022"))
            story.append(Spacer(1, 4))
        elif kind == "code":
            key, title = args[0], args[1]
            lines = S[key] if key in S else key
            lead = pop_heading(story)
            story.append(CondPageBreak(min(60 * mm, (lines.count("\n") + 3) * 9.4 + 20) + (20 if lead else 0)))
            if lead is not None:
                story.append(lead)
            story.append(Paragraph(md(title), ST["codetitle"]))
            story.append(Preformatted(lines, ST["code"]))
        elif kind == "table":
            header, rows = args[0], args[1]
            widths = args[2] if len(args) > 2 else None
            story.append(table(header, rows, widths))
            story.append(Spacer(1, 9))
        elif kind == "fig":
            story += image(os.path.join(figures, args[0]), args[1], args[2], pop_heading(story))
        elif kind == "shot":
            story += image(os.path.join(SHOTS, args[0]), args[1], args[2], pop_heading(story))
        elif kind == "asset":
            story += image(os.path.join(ROOT, args[0]), args[1], args[2], pop_heading(story))
        elif kind == "note":
            story += box(args[0], "note")
        elif kind == "safe":
            story += box(args[0], "safe")
        elif kind == "tiles":
            story += stat_tiles(args[0])
        elif kind == "space":
            story.append(Spacer(1, args[0]))
        elif kind == "pagebreak":
            story.append(PageBreak())
        else:
            raise ValueError(kind)
    doc.multiBuild(story)
    print("written", out)


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    wanted = sys.argv[1:] or ["all"]
    if any(w in ("all", "en") for w in wanted):         # "en": the former command, still accepted
        wanted = list(PARTS)
    for part in wanted:
        if part not in PARTS:
            raise SystemExit("unknown part %r: one of %s, or all" % (part, ", ".join(PARTS)))
        build(part)
