"""The people of a meeting: the calendar invite, who attended, and the faculty list behind 'Minutes recorded by'."""
import json
import re

from config import FACULTY_FILE
from meeting.transcript import speaker_entries, speaker_name

# ----------------------------------------------------------------------------------------------------------------------
# The calendar invite and who attended.
# ----------------------------------------------------------------------------------------------------------------------

STATUSES = ("present", "excused", "absent")
NAME_STOP = {"de", "van", "der", "von", "da", "di", "le", "la", "el", "al", "bin", "ben", "mr", "mrs", "ms", "dr"}


def unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text.replace("\r\n", "\n"))


def split_outside_quotes(text, mark):
    parts, current, quoted = [], "", False
    for char in text:
        if char == '"':
            quoted = not quoted
        if char == mark and not quoted:
            parts.append(current)
            current = ""
        else:
            current += char
    return parts + [current]


def read_property(line):
    head, value = "", ""
    quoted = False
    for i, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        if char == ":" and not quoted:
            head, value = line[:i], line[i + 1:]
            break
    else:
        return None
    name, *params = split_outside_quotes(head, ";")
    pairs = {}
    for param in params:
        key, _, val = param.partition("=")
        pairs[key.upper()] = val.strip('"')
    return name.upper(), pairs, value


def name_from_email(value):
    local = re.sub(r"^mailto:", "", value.strip(), flags=re.IGNORECASE).split("@")[0]
    return " ".join(word.capitalize() for word in re.split(r"[._\-+]+", local) if word)


def unescape(text):
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), text).strip()


def parse_date(value):
    match = re.match(r"(\d{4})(\d{2})(\d{2})", value.strip())
    return f"{match.group(1)}-{match.group(2)}-{match.group(3)}" if match else ""


def parse_clock(value):
    """'20261030T100000' -> '10:00 AM'. A time in UTC ('...Z') is not shown: the local time zone is not known."""
    match = re.match(r"\d{8}T(\d{2})(\d{2})\d{0,2}(Z?)\s*$", value.strip(), flags=re.IGNORECASE)
    if not match or match.group(3):
        return ""
    hour, minute = int(match.group(1)), int(match.group(2))
    return f"{(hour - 1) % 12 + 1}:{minute:02d} {'AM' if hour < 12 else 'PM'}"


def parse_ics(text):
    lines = unfold(text).split("\n")
    event, inside = [], False
    for line in lines:
        if line.strip().upper() == "BEGIN:VEVENT":
            inside = True
        elif line.strip().upper() == "END:VEVENT":
            break
        elif inside:
            event.append(line)
    if not event:
        raise ValueError("This file has no calendar event (VEVENT). Export the meeting invitation as an .ics file.")
    title, date, people, extra = "", "", {}, {"location": "", "start": "", "end": "", "organizer": ""}
    for line in event:
        prop = read_property(line)
        if prop is None:
            continue
        name, params, value = prop
        if name == "SUMMARY":
            title = unescape(value)
        elif name == "DTSTART":
            date = parse_date(value)
            extra["start"] = parse_clock(value)
        elif name == "DTEND":
            extra["end"] = parse_clock(value)
        elif name == "LOCATION":
            extra["location"] = unescape(value)
        elif name in ("ATTENDEE", "ORGANIZER"):
            who = unescape(params.get("CN", "")) or name_from_email(value)
            if who and name == "ORGANIZER":
                extra["organizer"] = who
            if who:
                rsvp = "ACCEPTED" if name == "ORGANIZER" else params.get("PARTSTAT", "NEEDS-ACTION").upper()
                email = re.sub(r"^mailto:", "", value.strip(), flags=re.IGNORECASE)
                people.setdefault(who.lower(), {"name": who, "rsvp": rsvp, "email": email if "@" in email else ""})
    if not people:
        raise ValueError("This calendar event has no attendees.")
    return {"title": title, "date": date, "attendees": list(people.values()), **extra}


def name_words(name):
    return {w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) > 1 and w not in NAME_STOP}


def same_person(first, second):
    return bool(name_words(first) & name_words(second))


def spoken_names(speakers, utterances):
    letters = {u["speaker"] for u in utterances}
    return [speaker_name(speakers[letter]) for letter in sorted(letters) if letter in speakers]


def passage_speakers(passage):
    return spoken_names(speaker_entries(passage), passage["utterances"])


def suggest_status(attendees, spoken):
    rows = []
    for person in attendees:
        if any(same_person(person["name"], name) for name in spoken):
            status = "present"
        elif person["rsvp"] == "DECLINED":
            status = "excused"
        else:
            status = "absent"
        rows.append({"name": person["name"], "status": status})
    return rows


def clean_rows(rows):
    cleaned, seen = [], set()
    for row in rows:
        name = " ".join(str(row.get("name") or "").split())
        status = str(row.get("status") or "").lower()
        if name and name.lower() not in seen:
            seen.add(name.lower())
            cleaned.append({"name": name, "status": status if status in STATUSES else "absent"})
    return cleaned

# ----------------------------------------------------------------------------------------------------------------------
# The people the 'Minutes recorded by' list offers besides the meeting's own attendees (meeting/faculty.json).
# ----------------------------------------------------------------------------------------------------------------------

TITLE = re.compile(r"^(?:prof|dr|mr|mrs|ms|miss)\.?\s+", re.IGNORECASE)


def faculty_people():
    """[{'name', 'role', 'group'}] sorted by name (the title is not counted). An unreadable file gives an empty list."""
    try:
        data = json.loads(FACULTY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    people = []
    for item in data.get("people", []) if isinstance(data, dict) else []:
        name = " ".join(str(item.get("name") or "").split())
        if name:
            people.append({"name": name, "role": " ".join(str(item.get("role") or "").split()),
                           "group": " ".join(str(item.get("department") or "").split())})
    return sorted(people, key=lambda p: TITLE.sub("", p["name"]).casefold())
