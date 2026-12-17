import io
import json
import re

from config import PASSAGES_DIR
from meeting.passages import UPLOAD_PREFIX, line_text, passage_lines


TIME_STAMP = re.compile(r"^\[?\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\]?\s*[-\u2013]?\s*")
TIME_ONLY = re.compile(r"^\[?\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\]?$")
SPEAKER_LINE = re.compile(r"^([A-Z][\w.'\u2019-]*(?: [A-Za-z][\w.'\u2019-]*){0,3})\s*:\s*(\S.*)$")
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
MIN_LINES = 3


def decode(data):
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def docx_text(data):
    """The text of a Word file, in the order of the page: one line per paragraph, and one line per table row (a row of two
    cells, 'Rose' and 'Let's start', becomes 'Rose: Let's start'; a first cell that is only a time is dropped)."""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    try:
        document = Document(io.BytesIO(data))
    except Exception as exc:
        raise ValueError("I could not open this Word file. Save it as .docx (not the old .doc) and try again.") from exc
    lines = []
    for child in document.element.body.iterchildren():
        if child.tag.endswith("}p"):
            lines.append(Paragraph(child, document).text)
        elif child.tag.endswith("}tbl"):
            for row in Table(child, document).rows:
                cells = []
                for cell in row.cells:
                    text = " ".join(cell.text.split())
                    if text and (not cells or cells[-1] != text):   # a merged cell comes back once for each column it spans
                        cells.append(text)
                if cells and TIME_ONLY.match(cells[0]):
                    cells = cells[1:]
                lines.append(f"{cells[0]}: {' '.join(cells[1:])}" if len(cells) >= 2 else " ".join(cells))
    return "\n".join(lines)


def read_transcript(filename, data):
    """The text of an uploaded transcript, whether it is a .txt or a Word file."""
    if (filename or "").lower().endswith(".docx"):
        return docx_text(data)
    return decode(data)


def parse_transcript(text):
    rows = []
    for raw in text.splitlines():
        line = TIME_STAMP.sub("", raw.strip())
        if not line:
            continue
        match = SPEAKER_LINE.match(line)
        if match:
            rows.append({"name": " ".join(match.group(1).split()), "text": match.group(2).strip()})
        elif rows:
            rows[-1]["text"] += " " + line
    if len(rows) < MIN_LINES:
        raise ValueError("I found fewer than 3 lines like 'Name: text'. Write one line per turn, for example 'Rose: Let's start.'")
    names = list(dict.fromkeys(row["name"] for row in rows))
    if len(names) > len(LETTERS):
        raise ValueError(f"I found {len(names)} different names before a colon. The most I can read is {len(LETTERS)} speakers.")
    letters = dict(zip(names, LETTERS))
    utterances = [{"line_id": f"L{n:04d}", "speaker": letters[row["name"]], "text": row["text"]}
                  for n, row in enumerate(rows, 1)]
    return utterances, {letter: name for name, letter in letters.items()}


def passage_id_for(filename):
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", filename or "")
    slug = re.sub(r"[^A-Za-z0-9]+", "-", stem).strip("-")[:40] or "meeting"
    return f"{UPLOAD_PREFIX}{slug}_full"


def save_upload(filename, data):
    utterances, speakers = parse_transcript(read_transcript(filename, data))
    passage_id = passage_id_for(filename)
    PASSAGES_DIR.mkdir(parents=True, exist_ok=True)
    passage = {"passage_id": passage_id, "source": f"uploaded file {filename}", "speakers": speakers,
               "utterances": utterances}
    (PASSAGES_DIR / f"{passage_id}.json").write_text(json.dumps(passage, ensure_ascii=False, indent=1), encoding="utf-8")
    (PASSAGES_DIR / f"{passage_id}.txt").write_text("\n".join(line_text(u) for u in utterances) + "\n", encoding="utf-8")
    passage_lines.cache_clear()
    counts = {letter: sum(1 for u in utterances if u["speaker"] == letter) for letter in speakers}
    return passage_id, {"lines": len(utterances), "speakers": {speakers[k]: counts[k] for k in speakers}}
