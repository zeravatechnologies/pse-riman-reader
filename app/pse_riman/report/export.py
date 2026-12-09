"""Export the report: PDF (Qt's own renderer) and DOCX (python-docx)."""
from __future__ import annotations

import re
from pathlib import Path


def to_pdf(md: str, out: Path) -> Path:
    from PySide6.QtGui import QPageSize, QTextDocument
    from PySide6.QtPrintSupport import QPrinter
    doc = QTextDocument()
    doc.setMarkdown(md)
    pr = QPrinter(QPrinter.HighResolution)
    pr.setOutputFormat(QPrinter.PdfFormat)
    pr.setPageSize(QPageSize(QPageSize.A4))
    pr.setOutputFileName(str(out))
    doc.print_(pr)
    return out


def _runs(par, text: str):
    for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text):
        if part.startswith("**") and part.endswith("**"):
            par.add_run(part[2:-2]).bold = True
        elif part.startswith("`") and part.endswith("`"):
            r = par.add_run(part[1:-1])
            r.font.name = "Courier New"
        elif part:
            par.add_run(part.replace("*", ""))


def to_docx(md: str, out: Path) -> Path:
    import docx
    d = docx.Document()
    table = None
    for ln in md.splitlines():
        s = ln.rstrip()
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if set("".join(cells)) <= set("-: "):
                continue
            if table is None:
                table = d.add_table(rows=0, cols=len(cells))
                table.style = "Table Grid"
            row = table.add_row().cells
            for i, c in enumerate(cells[:len(row)]):
                row[i].text = c.replace("**", "")
            continue
        table = None
        if s.startswith("# "):
            d.add_heading(s[2:], 0)
        elif s.startswith("## "):
            d.add_heading(s[3:], 1)
        elif s.startswith("> "):
            p = d.add_paragraph(style="Intense Quote")
            _runs(p, s[2:])
        elif s.startswith("- "):
            _runs(d.add_paragraph(style="List Bullet"), s[2:])
        elif s:
            _runs(d.add_paragraph(), s)
    d.save(str(out))
    return out
