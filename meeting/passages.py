import functools
import json
import re

from config import PASSAGES_DIR


LINE_ID = re.compile(r"\bL\d{4}\b")
UPLOAD_PREFIX = "upload-"


def source_note(passage_id):
    return "Source: uploaded transcript" if passage_id.startswith(UPLOAD_PREFIX) else "Source: AMI Meeting Corpus, CC BY 4.0"


def load_passage(passage_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", passage_id):
        raise ValueError(f"Invalid passage id: {passage_id!r}")
    path = (PASSAGES_DIR / f"{passage_id}.json").resolve()
    if not path.is_relative_to(PASSAGES_DIR.resolve()):
        raise ValueError("Passage path is outside the passages folder")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def meeting_of(passage_id):
    return passage_id.split("_")[0]


def line_text(u, labels=None):
    start, end = u.get("start"), u.get("end")
    stamp = f" {start:.1f}-{end:.1f}" if isinstance(start, (int, float)) and isinstance(end, (int, float)) else ""
    who = (labels or {}).get(u["speaker"], u["speaker"])
    return f"{u['line_id']} [{who}{stamp}] {u['text']}"


@functools.lru_cache(maxsize=None)
def passage_lines(passage_id):
    return len(load_passage(passage_id)["utterances"])


def passage_choices():
    return sorted(p.stem for p in PASSAGES_DIR.glob("*_full.json"))
