import re

from config import UNITS
from meeting.dates import long_date, read_day, year_of


TITLE = "Meeting"

CHAIR_ROLE = "Chair"

OPENING_TITLE = "Opening and Welcome"

ACTIONS_LEAD = "All / Respective Leads"

ACTIONS_TITLE = "Actions and Follow-up"

CLOSING_TITLE = "Closing"

NO_OPENING = "The meeting was called to order."

NO_ACTIONS = "No action items were identified in the transcript."



def clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()



def second_title(iso):
    year = year_of(iso)
    return f"Meeting Minutes {year}" if year else "Meeting Minutes"



def footer_title(iso, title=None):
    year = year_of(iso)
    title = clean_text(title) or TITLE
    return f"{title} Minutes {year}" if year else f"{title} Minutes"



def blank_header(**given):
    header = {"title": TITLE, "chair": "", "chair_role": CHAIR_ROLE, "recorded_by": "", "date_iso": "",
              "time": "", "location": ""}
    for key, value in given.items():
        value = clean_text(value)
        if key in header and (value or key not in ("title", "chair_role")):
            header[key] = value
    return header



OTHER = "Other\u2026"



def unit_fields(choice, typed_title=""):
    for unit in UNITS:
        if unit["name"] == choice:
            return {"title": unit["title"], "chair_role": unit["chair_role"]}
    return {"title": clean_text(typed_title) or TITLE, "chair_role": CHAIR_ROLE}


HEADER_TEXT = ("title", "chair", "chair_role", "recorded_by", "time", "location")

BULLET_MARK = re.compile(r"^\s*(?:[-•*]\s+)")

MAX_NAMES, MAX_ROWS, MAX_ROW_BULLETS, MAX_TEXT = 300, 200, 100, 2000



def bullets_to_text(bullets):
    return "\n".join(clean_text(b) for b in bullets or [] if clean_text(b))



def bullets_from_text(text):
    lines = (clean_text(BULLET_MARK.sub("", line)) for line in str(text or "").splitlines())
    return [line for line in lines if line]



def new_state(minutes, stamp, ident=0, epoch=0):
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
    base = new_state(minutes, state["stamp"], state["id"], state["epoch"])
    return edited_minutes(minutes, state) != edited_minutes(minutes, base)



def page_value(state):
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
        bullets = [b for b in _texts(row.get("bullets"), MAX_ROW_BULLETS) if b]
        rows.append({"uid": uid if isinstance(uid, (int, str)) and not isinstance(uid, bool) else f"r{i}",
                     "title": _text(row.get("title")), "lead": _text(row.get("lead")), "text": "\n".join(bullets)})
    state["rows"] = rows
    return True
