import io
import json
import re
from collections import Counter
from datetime import datetime

from icalendar import Calendar

from config import FACULTY_FILE


LINE_ID = re.compile(r"\bL\d{4}\b")
UPLOAD_PREFIX = "upload-"


def line_text(u, labels=None):
    start, end = u.get("start"), u.get("end")
    stamp = f" {start:.1f}-{end:.1f}" if isinstance(start, (int, float)) and isinstance(end, (int, float)) else ""
    who = (labels or {}).get(u["speaker"], u["speaker"])
    return f"{u['line_id']} [{who}{stamp}] {u['text']}"


def speaker_entries(passage):
    try:
        rows = passage.get("speakers") or {}
        return {letter: re.sub(r"\s+", " ", str(name)).strip() for letter, name in sorted(rows.items())
                if re.fullmatch(r"[A-Z]", str(letter)) and str(name).strip()}
    except (TypeError, AttributeError):
        return {}


def speaker_labels(speakers):
    labels = {}
    for letter, entry in (speakers or {}).items():
        match = re.fullmatch(r"(.*?)\s*\(([^)]*)\)\s*", entry)
        name, role = (match.group(1), match.group(2)) if match else (entry, "")
        first = name.split()[0] if match and name.split() else name
        labels[letter] = re.sub(r"[\[\]\s]+", " ", first or role or letter).strip() or letter
    counts = Counter(labels.values())
    return {letter: (f"{label} {letter}" if counts[label] > 1 else label) for letter, label in labels.items()}


def with_role(entry):
    return re.sub(r"\s*\(([^)]*)\)", r", \1", entry)


def speaker_name(entry):
    return re.sub(r"\s*\([^)]*\)\s*$", "", entry).strip()


def speaker_legend(speakers, labels):
    if not speakers:
        return ""
    people = "; ".join(with_role(e) for e in speakers.values())
    text = f" Each transcript line starts with the speaker's name. The speakers are: {people}."
    for letter, entry in speakers.items():
        role = re.search(r"\(([^)]*)\)\s*$", entry)
        if role and role.group(1).strip():
            text += f" When you name an owner, write the name and the role, like '{labels[letter]}, {role.group(1).strip()}'."
            break
    else:
        text += " When you name an owner, write the name."
    return text


TIME_STAMP = re.compile(r"^\[?\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\]?\s*[-\u2013]?\s*")
TIME_ONLY = re.compile(r"^\[?\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\]?$")
SPEAKER_LINE = re.compile(r"^([A-Z][\w.'\u2019-]*(?: [A-Za-z][\w.'\u2019-]*){0,3})\s*:\s*(\S.*)$")
BRACKET_LINE = re.compile(r"^(?:L\d{1,6}\s+)?\[([^\]\d][^\]]*?)(?:\s+\d+(?:\.\d+)?\s*-\s*\d+(?:\.\d+)?)?\]\s*(\S.*)$")
SPEAKER_WORD = re.compile(r"Speaker ([A-Z])")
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
                    if text and (not cells or cells[-1] != text):
                        cells.append(text)
                if cells and TIME_ONLY.match(cells[0]):
                    cells = cells[1:]
                lines.append(f"{cells[0]}: {' '.join(cells[1:])}" if len(cells) >= 2 else " ".join(cells))
    return "\n".join(lines)


def read_transcript(filename, data):
    if (filename or "").lower().endswith(".docx"):
        return docx_text(data)
    return decode(data)


def parse_transcript(text):
    rows = []
    for raw in text.splitlines():
        line = TIME_STAMP.sub("", raw.strip())
        if not line:
            continue
        match = BRACKET_LINE.match(line) or SPEAKER_LINE.match(line)
        if match:
            name = " ".join(match.group(1).split())
            rows.append({"name": f"Speaker {name}" if re.fullmatch(r"[A-Z]", name) else name, "text": match.group(2).strip()})
        elif rows:
            rows[-1]["text"] += " " + line
    if len(rows) < MIN_LINES:
        raise ValueError("I found fewer than 3 lines like 'Name: text'. Write one line per turn, for example 'Rose: Let's start.' (or 'L0001 [A 49.7-54.0] Let's start.')")
    names = list(dict.fromkeys(row["name"] for row in rows))
    if len(names) > len(LETTERS):
        raise ValueError(f"I found {len(names)} different names before a colon. The most I can read is {len(LETTERS)} speakers.")
    letters = {name: SPEAKER_WORD.fullmatch(name).group(1) for name in names if SPEAKER_WORD.fullmatch(name)}
    spare = iter(letter for letter in LETTERS if letter not in letters.values())
    letters = {name: letters.get(name) or next(spare) for name in names}
    utterances = [{"line_id": f"L{n:04d}", "speaker": letters[row["name"]], "text": row["text"]}
                  for n, row in enumerate(rows, 1)]
    return utterances, {letter: name for name, letter in letters.items()}


def passage_id_for(filename):
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", filename or "")
    slug = re.sub(r"[^A-Za-z0-9]+", "-", stem).strip("-")[:40] or "meeting"
    return f"{UPLOAD_PREFIX}{slug}_full"


def read_upload(filename, data):
    utterances, speakers = parse_transcript(read_transcript(filename, data))
    transcript = {"passage_id": passage_id_for(filename), "source": f"uploaded file {filename}", "speakers": speakers,
                  "utterances": utterances}
    counts = {letter: sum(1 for u in utterances if u["speaker"] == letter) for letter in speakers}
    return transcript, {"lines": len(utterances), "speakers": {speakers[k]: counts[k] for k in speakers}}


def field(value):
    return value[-1] if isinstance(value, list) else value


def moment(value):
    try:
        return value.dt
    except (AttributeError, ValueError):
        return None


def clock_time(value):
    when = moment(value)
    if not isinstance(when, datetime) or value.to_ical().endswith(b"Z"):
        return ""
    return f"{(when.hour - 1) % 12 + 1}:{when.minute:02d} {'AM' if when.hour < 12 else 'PM'}"


def name_from_email(address):
    return " ".join(word.capitalize() for word in re.split(r"[._\-+]+", address.split("@")[0]) if word)


def parse_ics(text):
    try:
        events = Calendar.from_ical(text).walk("VEVENT")
    except ValueError:
        events = []
    if not events:
        raise ValueError("This file has no calendar event (VEVENT). Export the meeting invitation as an .ics file.")
    event = events[0]
    people, organizer = {}, ""
    for kind, value in event.property_items(recursive=False, sorted=False):
        if kind not in ("ATTENDEE", "ORGANIZER"):
            continue
        address = re.sub(r"^mailto:", "", str(value).strip(), flags=re.IGNORECASE)
        common = value.params.get("CN", "")
        who = (",".join(common) if isinstance(common, list) else str(common)).strip() or name_from_email(address)
        if not who:
            continue
        rsvp = str(value.params.get("PARTSTAT", "NEEDS-ACTION")).upper()
        if kind == "ORGANIZER":
            organizer, rsvp = who, "ACCEPTED"
        people.setdefault(who.lower(), {"name": who, "rsvp": rsvp})
    if not people:
        raise ValueError("This calendar event has no attendees.")
    start = field(event.get("DTSTART"))
    day = moment(start)
    return {"title": str(field(event.get("SUMMARY", ""))).strip(), "date": day.strftime("%Y-%m-%d") if day else "",
            "location": str(field(event.get("LOCATION", ""))).strip(), "start": clock_time(start),
            "end": clock_time(field(event.get("DTEND"))), "organizer": organizer, "attendees": list(people.values())}


NAME_STOP = {"de", "van", "der", "von", "da", "di", "le", "la", "el", "al", "bin", "ben", "mr", "mrs", "ms", "dr"}



def name_words(name):
    return {w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) > 1 and w not in NAME_STOP}



def same_person(first, second):
    return bool(name_words(first) & name_words(second))



def passage_speakers(passage):
    speakers = speaker_entries(passage)
    letters = {u["speaker"] for u in passage["utterances"]}
    return [speaker_name(speakers[letter]) for letter in sorted(letters) if letter in speakers]


def suggest_status(attendees, spoken):
    rows = {}
    for person in attendees:
        name = " ".join(person["name"].split())
        spoke = any(same_person(name, other) for other in spoken)
        status = "excused" if person["rsvp"] == "DECLINED" and not spoke else "present"
        rows.setdefault(name.lower(), {"name": name, "status": status})
    return list(rows.values())


HONORIFIC = re.compile(r"^(?:prof|dr|mr|mrs|ms|miss)\.?\s+", re.IGNORECASE)



TEACHES = re.compile(r"professor|lecturer|faculty", re.IGNORECASE)



def faculty_people():
    try:
        data = json.loads(FACULTY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    people = []
    for item in data.get("people", []) if isinstance(data, dict) else []:
        name = " ".join(str(item.get("name") or "").split())
        role = " ".join(str(item.get("role") or "").split())
        if name and TEACHES.search(role):
            people.append({"name": name, "role": role,
                           "group": " ".join(str(item.get("department") or "").split())})
    return sorted(people, key=lambda p: HONORIFIC.sub("", p["name"]).casefold())
