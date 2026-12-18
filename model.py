"""Talking to the model, and reading the report text it writes (sections and owners of action items)."""
import re

import ollama

from config import KEEP_ALIVE, MODEL
from meeting import with_role

# ----------------------------------------------------------------------------------------------------------------------
# The call to the model.
# ----------------------------------------------------------------------------------------------------------------------

EMPTY_NUDGE = "Your last reply was empty. Write your answer for the customer now."

RESERVE = 1500
TOKENS_PER_LINE = 36
MAX_EMPTY_RETRIES = 2


def chat(**kwargs):
    return ollama.chat(keep_alive=KEEP_ALIVE, **kwargs)


def ask_model(messages, num_ctx, temperature, seed, schema=None):
    """The model's answer. An empty answer is asked for again, up to MAX_EMPTY_RETRIES times."""
    retries = 0
    extra = {"format": schema} if schema else {}
    while True:
        response = chat(
            model=MODEL,
            messages=messages,
            options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
            **extra,
        )
        answer = response.message.content or ""
        if answer.strip() or retries >= MAX_EMPTY_RETRIES:
            return answer
        retries += 1
        messages = messages + [{"role": "user", "content": EMPTY_NUDGE}]


def ask_model_stream(messages, num_ctx, temperature, seed, schema=None, on_text=None):
    """Like ask_model, but the answer is read while the model writes it: on_text(the text so far) is called for every piece."""
    retries = 0
    extra = {"format": schema} if schema else {}
    while True:
        answer = ""
        for piece in chat(
            model=MODEL,
            messages=messages,
            stream=True,
            options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
            **extra,
        ):
            text = getattr(getattr(piece, "message", None), "content", None) or ""
            if text:
                answer += text
                if on_text:
                    on_text(answer)
        if answer.strip() or retries >= MAX_EMPTY_RETRIES:
            return answer
        retries += 1
        messages = messages + [{"role": "user", "content": EMPTY_NUDGE}]


def needs_parts(n_lines, num_ctx):
    return TOKENS_PER_LINE * n_lines + 600 + RESERVE > num_ctx


# ----------------------------------------------------------------------------------------------------------------------
# Reading the sections of a report text.
# ----------------------------------------------------------------------------------------------------------------------

HEADING = re.compile(r"^\s{0,3}(#{1,6})\s*\**\s*(.+?)\s*\**\s*:?\s*$")
PLAIN_HEADING = re.compile(r"^\s{0,3}\**\s*([A-Za-z ]{3,30}?)\s*:?\s*\**\s*:?\s*$")
SUMMARY_LINE = re.compile(r"^\s{0,3}(?:#{1,6}\s*)?[*_]*\s*(Summary)\s*[*_]*\s*:\s*[*_]*\s*(\S.*)$", re.IGNORECASE)
ITEM = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s+(.*)$")
ALIASES = [
    ("summary", "Summary"),
    ("decision", "Decisions"),
    ("action item", "Action items"),
    ("open question", "Open questions"),
    ("uncertain", "Uncertain points"),
]


def canon(title, loose=False):
    cleaned = re.sub(r"[^a-z ]", "", title.lower()).strip()
    for key, name in ALIASES:
        if cleaned.startswith(key) or (loose and re.search(rf"\b{key}", cleaned)):
            return name
    return None


def is_marked(line):
    return line.lstrip().startswith(("#", "**", "__"))


def read_heading(line):
    inline = SUMMARY_LINE.match(line)
    if inline:
        return "Summary", "Summary", inline.group(2).strip()
    loose = is_marked(line)
    match, plain = HEADING.match(line), PLAIN_HEADING.match(line)
    if match:
        title = match.group(2).strip()
    elif plain and canon(plain.group(1), loose):
        title = plain.group(1).strip()
    else:
        return None
    return title, canon(title, loose), ""


def split_sections(text):
    blocks = [{"title": "Text before the first section", "name": None, "lines": []}]
    for line in (text or "").splitlines():
        heading = read_heading(line)
        if heading:
            title, name, first_line = heading
            blocks.append({"title": title, "name": name, "lines": [first_line] if first_line else []})
        else:
            blocks[-1]["lines"].append(line)
    for block in blocks:
        block["body"] = "\n".join(block["lines"]).strip()
    return [b for b in blocks if b["name"] or b["body"]]


def is_not_stated(text):
    plain = re.sub(r"\bL\d{4}\b|[\[\]*_`,.:;-]", " ", text).strip().lower()
    return plain.startswith("not stated") or plain in ("none", "n/a", "")


def item_texts(body):
    lines = [line for line in body.splitlines() if line.strip()]
    bullets = [m.group(1).strip() for m in (ITEM.match(line) for line in lines) if m]
    return bullets if bullets else [line.strip() for line in lines]


def add_to_section(report, name, new_items, replace=False):
    lines = (report or "").splitlines()
    start, end = None, len(lines)
    for i, line in enumerate(lines):
        heading = read_heading(line)
        if heading is None:
            continue
        if start is None:
            if heading[1] == name:
                start = i
        else:
            end = i
            break
    bullets = [f"- {t}" for t in new_items]
    if start is None:
        return (report or "").rstrip() + f"\n\n### {name}\n" + "\n".join(bullets)
    body = [] if replace else [line for line in lines[start + 1:end] if line.strip() and not is_not_stated(line)]
    return "\n".join(lines[:start + 1] + body + bullets + [""] + lines[end:]).rstrip()


def section_items(report, name):
    for block in split_sections(report):
        if block["name"] == name:
            return [t for t in item_texts(block["body"]) if not is_not_stated(t)]
    return []


# ----------------------------------------------------------------------------------------------------------------------
# Reading who owns an action item.
# ----------------------------------------------------------------------------------------------------------------------


def clean_owner(owner, speakers=None, labels=None):
    owner = " ".join(str(owner or "").split()).strip(" .")
    if not owner or owner.lower() in ("unknown", "none", "n/a", "unspecified", "unclear") or "not stated" in owner.lower():
        return "not stated"
    letter = re.fullmatch(r"(?:[Ss]peaker\s+)?([A-Z])", owner)
    if not letter and labels:
        by_label = {label.lower(): k for k, label in labels.items()}
        if owner.lower() in by_label:
            letter = re.fullmatch(r"([A-Z])", by_label[owner.lower()])
    if letter:
        name = (speakers or {}).get(letter.group(1))
        return with_role(name) if name else f"speaker {letter.group(1)}"
    return owner


