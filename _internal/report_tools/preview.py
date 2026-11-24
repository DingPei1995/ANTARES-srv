# -*- coding: utf-8 -*-
"""Renders a PDF to contact sheets (4 pages per image) for a visual check.
    python preview.py <pdf> <out folder>"""
import os
import sys

import pypdfium2 as pdfium
from PIL import Image

pdf, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
doc = pdfium.PdfDocument(pdf)
pages = [doc[i].render(scale=1.1).to_pil() for i in range(len(doc))]
print("pages", len(pages))
w, h = pages[0].size
for start in range(0, len(pages), 4):
    sheet = Image.new("RGB", (w * 2 + 10, h * 2 + 10), "#888888")
    for k, page in enumerate(pages[start:start + 4]):
        sheet.paste(page, ((k % 2) * (w + 10), (k // 2) * (h + 10)))
    sheet.save(os.path.join(out, "sheet_%02d.png" % (start // 4 + 1)))
