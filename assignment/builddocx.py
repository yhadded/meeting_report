import re

BOLD = re.compile(r"\*\*(.+?)\*\*")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
BULLET = re.compile(r"^\s*[-*]\s+(.*)$")
NUMBERED = re.compile(r"^\s*\d+[.)]\s+(.*)$")


def add_text(paragraph, text):
    position = 0
    for match in BOLD.finditer(text):
        if match.start() > position:
            paragraph.add_run(text[position:match.start()])
        paragraph.add_run(match.group(1)).bold = True
        position = match.end()
    if position < len(text):
        paragraph.add_run(text[position:])


def build(report, passage_id, path, saved_at):
    from docx import Document

    doc = Document()
    doc.add_heading("Meeting draft report", level=0)
    doc.add_paragraph(f"Passage: {passage_id}    Saved: {saved_at}")
    notice = doc.add_paragraph()
    notice.add_run(
        "DRAFT: review the cited lines before relying on it. Source: AMI Meeting Corpus, CC BY 4.0."
    ).italic = True

    lines = report.splitlines()
    marks = [len(HEADING.match(l).group(1)) for l in lines if HEADING.match(l)]
    base = min(marks) if marks else 1

    for raw in lines:
        line = raw.rstrip()
        if not line.strip() or set(line.strip()) == {"-"}:
            continue
        heading = HEADING.match(line)
        bullet = BULLET.match(line)
        numbered = NUMBERED.match(line)
        if heading:
            doc.add_heading(heading.group(2).strip(), level=min(len(heading.group(1)) - base + 1, 3))
        elif bullet:
            add_text(doc.add_paragraph(style="List Bullet"), bullet.group(1))
        elif numbered:
            add_text(doc.add_paragraph(style="List Number"), numbered.group(1))
        else:
            add_text(doc.add_paragraph(), line.strip())

    doc.save(str(path))