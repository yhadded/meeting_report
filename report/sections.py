import re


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


def missing_sections(text, sections):
    present = {block["name"] for block in split_sections(text)}
    return [name for name in sections if name not in present]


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


def count_items(body):
    return sum(1 for text in item_texts(body) if not is_not_stated(text))


def report_text(record):
    final = record.get("final_answer") or ""
    if any(b["name"] for b in split_sections(final)):
        return final, "answer"
    for call in reversed(record.get("tool_calls", [])):
        if call.get("tool") == "save_draft_report" and isinstance(call.get("arguments"), dict):
            text = str(call["arguments"].get("report", ""))
            if any(b["name"] for b in split_sections(text)):
                return text, "saved draft"
    return final, "answer"


def section_counts(report):
    counts = {}
    for block in split_sections(report):
        if block["name"] and block["name"] not in counts and block["name"] != "Summary":
            counts[block["name"]] = count_items(block["body"])
    return counts
