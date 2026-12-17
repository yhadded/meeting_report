"""Edits the user makes on the preview page: the state behind it, how it goes to and comes back from the page, and the
minutes that the Word file is built from. No Streamlit here, so the rules can be tested alone."""
import re
from datetime import date

from minutes.template import MONTHS, clean_text, long_date, parse_day

HEADER_TEXT = ("title", "chair", "chair_role", "recorded_by", "time", "location")
BULLET_MARK = re.compile(r"^\s*(?:[-•*]\s+)")
WEEKDAY = r"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+)?"
DAY_MONTH_YEAR = re.compile(rf"^{WEEKDAY}(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?([A-Za-z]+)\.?,?\s+(\d{{4}})$", re.I)
MONTH_DAY_YEAR = re.compile(rf"^{WEEKDAY}([A-Za-z]+)\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})$", re.I)
NUMERIC_DAY_FIRST = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$")


def _month(word):
    """Month number from a name or its start (Dec, Sept, december), None when it is not one."""
    word = word.lower()
    if len(word) >= 3:
        for number, name in enumerate(MONTHS, 1):
            if name.lower().startswith(word):
                return number
    return None


def read_day(text):
    """The date as YYYY-MM-DD, from what a person types: 2026-12-17, 17 December 2026, December 17th 2026, 17/12/2026
    (day first). None when it cannot be read."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return None
    if parse_day(text):
        return text
    found = DAY_MONTH_YEAR.match(text)
    if found:
        day, month, year = int(found.group(1)), _month(found.group(2)), int(found.group(3))
    else:
        found = MONTH_DAY_YEAR.match(text)
        if found:
            month, day, year = _month(found.group(1)), int(found.group(2)), int(found.group(3))
        else:
            found = NUMERIC_DAY_FIRST.match(text)
            if not found:
                return None
            day, month, year = int(found.group(1)), int(found.group(2)), int(found.group(3))
    try:
        return date(year, month, day).isoformat() if month else None
    except ValueError:
        return None


def bullets_to_text(bullets):
    return "\n".join(clean_text(b) for b in bullets or [] if clean_text(b))


def bullets_from_text(text):
    """One bullet per line; a typed '-' or '•' at the start of a line is dropped, empty lines are skipped."""
    lines = (clean_text(BULLET_MARK.sub("", line)) for line in str(text or "").splitlines())
    return [line for line in lines if line]


def new_state(minutes, stamp, ident=0, epoch=0):
    """What the page starts from: the minutes as the program wrote them."""
    header = minutes["header"]
    state_header = {key: header.get(key) or "" for key in HEADER_TEXT}
    state_header["date_iso"] = header.get("date_iso") or ""
    state_header["date_text"] = long_date(state_header["date_iso"])
    rows = [{"uid": i, "title": row.get("title") or "", "lead": row.get("lead") or "",
             "text": bullets_to_text(row.get("bullets"))} for i, row in enumerate(minutes.get("rows") or [], 1)]
    return {"stamp": stamp, "id": ident, "epoch": epoch, "header": state_header,
            "attendees": list(minutes.get("attendees") or []), "apologies": list(minutes.get("apologies") or []),
            "rows": rows, "original_rows": len(rows)}


def sync_date(state):
    """Reads the date box. An empty box empties the date; a date that cannot be read keeps the last good one.
    Returns True when the box can be read (or is empty)."""
    header = state["header"]
    text = clean_text(header.get("date_text"))
    if not text:
        header["date_iso"] = ""
        return True
    iso = read_day(text)
    if iso:
        header["date_iso"] = iso
        return True
    return False


def edited_minutes(minutes, state):
    """The minutes with the user's edits: what the Word file is built from. Empty names and empty topics are left out."""
    sync_date(state)
    header = dict(minutes["header"])
    for key in HEADER_TEXT:
        header[key] = clean_text(state["header"].get(key))
    header["date_iso"] = state["header"].get("date_iso") or ""
    rows = []
    for row in state["rows"]:
        title, lead, bullets = clean_text(row.get("title")), clean_text(row.get("lead")), bullets_from_text(row.get("text"))
        if title or lead or bullets:
            rows.append({"title": title, "lead": lead, "bullets": bullets})
    names = lambda values: [clean_text(n) for n in values if clean_text(n)]
    return dict(minutes, header=header, attendees=names(state["attendees"]), apologies=names(state["apologies"]),
                rows=rows)


def is_edited(minutes, state):
    """True when the user changed anything: the edited minutes differ from the program's own, read the same way."""
    base = new_state(minutes, state["stamp"], state["id"], state["epoch"])
    return edited_minutes(minutes, state) != edited_minutes(minutes, base)


MAX_NAMES, MAX_ROWS, MAX_BULLETS, MAX_TEXT = 300, 200, 100, 2000


def page_value(state):
    """The edits as the page takes them in: header text, names and topics with their bullets as a list."""
    header = state["header"]
    return {"header": {key: header.get(key) or "" for key in (*HEADER_TEXT, "date_text")}, "date_iso": header.get("date_iso") or "",
            "attendees": list(state["attendees"]), "apologies": list(state["apologies"]),
            "rows": [{"uid": row["uid"], "title": row["title"], "lead": row["lead"], "bullets": bullets_from_text(row["text"])}
                     for row in state["rows"]],
            "anchor": state["original_rows"] - 1}


def _text(value):
    return clean_text(value)[:MAX_TEXT]


def _texts(values, limit):
    return [_text(v) for v in values[:limit]] if isinstance(values, list) else []


def apply_page(state, value):
    """Takes what the page sends back into the state. The page is the user's browser, so nothing is trusted: anything that
    is not the expected shape is left out. Returns True when the value could be read."""
    if not isinstance(value, dict) or not isinstance(value.get("header"), dict):
        return False
    for key in (*HEADER_TEXT, "date_text"):
        if key in value["header"]:
            state["header"][key] = _text(value["header"][key])
    state["attendees"] = _texts(value.get("attendees"), MAX_NAMES)
    state["apologies"] = _texts(value.get("apologies"), MAX_NAMES)
    rows = []
    for i, row in enumerate((value.get("rows") if isinstance(value.get("rows"), list) else [])[:MAX_ROWS], 1):
        if not isinstance(row, dict):
            continue
        uid = row.get("uid")
        bullets = [b for b in _texts(row.get("bullets"), MAX_BULLETS) if b]
        rows.append({"uid": uid if isinstance(uid, (int, str)) and not isinstance(uid, bool) else f"r{i}",
                     "title": _text(row.get("title")), "lead": _text(row.get("lead")), "text": "\n".join(bullets)})
    state["rows"] = rows
    return True
