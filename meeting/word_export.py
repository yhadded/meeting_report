import io
import re
from datetime import datetime

from meeting.passages import source_note


WORD_REPORT_INSTRUCTIONS = """# Word report skill

When to use: only when the customer asks for a Word document (.docx). Otherwise save the draft as usual.

How to use:
- Write the complete report first: sections Summary, Decisions, Action items, Uncertain points, as before.
- Mark the sections with `###`, list items with `- `, and keep every line ID like [L0004] exactly as written.
- Call `save_draft_report` once with the report text and `format` set to `docx`. The program builds the Word file. You do not write the file yourself.
- Tell the customer the real path from the result. If the result is an error, say so and do not claim the file exists.

What the file contains: a title, the passage ID and save time, a draft notice with the data source, then your sections as Word headings and bullet lists.

Limits: the file is saved only in the output folder. It cannot be emailed, shared or opened for the customer. If the Word library is missing, the save fails with an error."""

DOCX_BOLD = re.compile(r"\*\*(.+?)\*\*")
DOCX_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
DOCX_BULLET = re.compile(r"^\s*[-*]\s+(.*)$")
DOCX_NUMBERED = re.compile(r"^\s*\d+[.)]\s+(.*)$")

WORD_REQUEST = re.compile(
    r"\b(?:ms |microsoft )?word\s+(?:document|doc|file|format|report)\b|\.docx\b|\bdocx\b",
    re.IGNORECASE,
)


def add_docx_text(paragraph, text):
    position = 0
    for match in DOCX_BOLD.finditer(text):
        if match.start() > position:
            paragraph.add_run(text[position:match.start()])
        paragraph.add_run(match.group(1)).bold = True
        position = match.end()
    if position < len(text):
        paragraph.add_run(text[position:])


def build_docx(report, passage_id, path, saved_at):
    from docx import Document

    doc = Document()
    doc.add_heading("Meeting draft report", level=0)
    doc.add_paragraph(f"Passage: {passage_id}    Saved: {saved_at}")
    notice = doc.add_paragraph()
    notice.add_run(f"DRAFT: review the cited lines before relying on it. {source_note(passage_id)}.").italic = True

    lines = report.splitlines()
    marks = [len(DOCX_HEADING.match(l).group(1)) for l in lines if DOCX_HEADING.match(l)]
    base = min(marks) if marks else 1

    for raw in lines:
        line = raw.rstrip()
        if not line.strip() or set(line.strip()) == {"-"}:
            continue
        heading = DOCX_HEADING.match(line)
        bullet = DOCX_BULLET.match(line)
        numbered = DOCX_NUMBERED.match(line)
        if heading:
            doc.add_heading(heading.group(2).strip(), level=min(len(heading.group(1)) - base + 1, 3))
        elif bullet:
            add_docx_text(doc.add_paragraph(style="List Bullet"), bullet.group(1))
        elif numbered:
            add_docx_text(doc.add_paragraph(style="List Number"), numbered.group(1))
        else:
            add_docx_text(doc.add_paragraph(), line.strip())

    doc.save(path if hasattr(path, "write") else str(path))


def docx_bytes(report, passage_id):
    buffer = io.BytesIO()
    build_docx(report, passage_id, buffer, f"{datetime.now():%Y-%m-%d %H:%M:%S}")
    return buffer.getvalue()
