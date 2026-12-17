import json
import re

from config import PASSAGES_DIR
from meeting.passages import UPLOAD_PREFIX, line_text, passage_lines


TIME_STAMP = re.compile(r"^\[?\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\]?\s*[-\u2013]?\s*")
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
    utterances, speakers = parse_transcript(decode(data))
    passage_id = passage_id_for(filename)
    PASSAGES_DIR.mkdir(parents=True, exist_ok=True)
    passage = {"passage_id": passage_id, "source": f"uploaded file {filename}", "speakers": speakers,
               "utterances": utterances}
    (PASSAGES_DIR / f"{passage_id}.json").write_text(json.dumps(passage, ensure_ascii=False, indent=1), encoding="utf-8")
    (PASSAGES_DIR / f"{passage_id}.txt").write_text("\n".join(line_text(u) for u in utterances) + "\n", encoding="utf-8")
    passage_lines.cache_clear()
    counts = {letter: sum(1 for u in utterances if u["speaker"] == letter) for letter in speakers}
    return passage_id, {"lines": len(utterances), "speakers": {speakers[k]: counts[k] for k in speakers}}
