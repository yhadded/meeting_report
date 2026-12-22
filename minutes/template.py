import re

from config import UNITS
from meeting.dates import year_of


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



def numbered(rows):
    return [dict(row, number=i) for i, row in enumerate(rows, 1)]

OTHER = "Other\u2026"



def unit_fields(choice, typed_title=""):
    for unit in UNITS:
        if unit["name"] == choice:
            return {"title": unit["title"], "chair_role": unit["chair_role"]}
    return {"title": clean_text(typed_title) or TITLE, "chair_role": CHAIR_ROLE}
