"""The fixed layout of the meeting-minutes template: its text, its sizes and the small helpers that fill it."""
import re
from datetime import date
from pathlib import Path

from config import PASSAGES_DIR


# What is used when no department, lab or committee was chosen. The real ones are in minutes/units.json.
TITLE = "Meeting"
CHAIR_ROLE = "Chair"
OPENING_TITLE = "Opening and Welcome"
ACTIONS_TITLE = "Actions and Follow-up"
CLOSING_TITLE = "Closing"

COLUMNS = 3          # names per row in the Attendees and Apologies grids
ATTENDEE_ROWS = 9    # rows the template has; more are added when the list is longer
APOLOGY_ROWS = 2
LOGO = Path(PASSAGES_DIR).parent / "minutes_logo.png"

MONTHS = ("January February March April May June July August September October November December").split()


def parse_day(iso):
    try:
        return date.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return None


def long_date(iso):
    day = parse_day(iso)
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}" if day else ""


def short_date(iso):
    day = parse_day(iso)
    return f"{day.day:02d}-{day.month:02d}-{day.year}" if day else ""


def year_of(iso):
    day = parse_day(iso)
    return day.year if day else None


def second_title(iso):
    year = year_of(iso)
    return f"Meeting Minutes {year}" if year else "Meeting Minutes"


def footer_title(iso, title=None):
    year = year_of(iso)
    title = clean_text(title) or TITLE
    return f"{title} Minutes {year}" if year else f"{title} Minutes"


def clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def blank_header(**given):
    header = {"title": TITLE, "chair": "", "chair_role": CHAIR_ROLE, "recorded_by": "", "date_iso": "",
              "time": "", "location": ""}
    for key, value in given.items():
        value = clean_text(value)
        if key in header and (value or key not in ("title", "chair_role")):   # a blank title or role keeps the default
            header[key] = value
    return header


def numbered(rows):
    """Number every row of the discussion table in order, as the template's '9. Actions and Follow-up' does."""
    return [dict(row, number=i) for i, row in enumerate(rows, 1)]
