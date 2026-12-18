"""The meeting itself: transcripts, who spoke, uploaded files, the calendar invite, and the people of the college."""
import functools
import io
import json
import re
from collections import Counter

from config import FACULTY_FILE, PASSAGES_DIR

# ----------------------------------------------------------------------------------------------------------------------
# meeting.passages
# ----------------------------------------------------------------------------------------------------------------------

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


# ----------------------------------------------------------------------------------------------------------------------
# meeting.speakers
# ----------------------------------------------------------------------------------------------------------------------

def file_entries(passage_id):
    try:
        data = json.loads((PASSAGES_DIR.parent / "speakers.json").read_text(encoding="utf-8"))
        rows = data["meetings"][meeting_of(passage_id)]
        people = data.get("participants") or {}
        entries = {}
        for letter, row in rows.items():
            if isinstance(row, dict):
                person = people.get(row.get("participant")) or {}
                name = str(row.get("name") or (person.get("name") if isinstance(person, dict) else "") or "")
                role = str(row.get("role") or "")
                text = f"{name.strip()} ({role.strip()})" if name.strip() and role.strip() else name.strip() or role.strip()
            elif isinstance(row, str):
                text = row
            else:
                continue
            text = re.sub(r"\s+", " ", re.sub(r"[,;]", " ", text)).strip()
            if text and re.fullmatch(r"[A-Z]", str(letter)):
                entries[letter] = text
        return dict(sorted(entries.items()))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def passage_entries(passage_id):
    try:
        rows = load_passage(passage_id).get("speakers") or {}
        return {letter: re.sub(r"\s+", " ", str(name)).strip() for letter, name in sorted(rows.items())
                if re.fullmatch(r"[A-Z]", str(letter)) and str(name).strip()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def speaker_entries(passage_id):
    return file_entries(passage_id) or passage_entries(passage_id)


def parse_speakers(request):
    parts = (request or "").split("Speakers:", 1)
    if len(parts) < 2:
        return {}
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"\b([A-Z])\s*=\s*([^,;]+)", parts[1])}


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


def speaker_legend(speakers, labels):
    if not speakers:
        return ""
    people = "; ".join(with_role(e) for e in speakers.values())
    if not labels:
        return (" The transcript lines show a speaker letter. Who is who: "
                + "; ".join(f"{k} = {with_role(e)}" for k, e in speakers.items())
                + ". In the report write the person's name and role, never the letter.")
    text = f" Each transcript line starts with the speaker's name. The speakers are: {people}."
    for letter, entry in speakers.items():
        role = re.search(r"\(([^)]*)\)\s*$", entry)
        if role and role.group(1).strip():
            text += f" When you name an owner, write the name and the role, like '{labels[letter]}, {role.group(1).strip()}'."
            break
    else:
        text += " When you name an owner, write the name."
    return text


# ----------------------------------------------------------------------------------------------------------------------
# meeting.upload
# ----------------------------------------------------------------------------------------------------------------------

TIME_STAMP = re.compile(r"^\[?\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\]?\s*[-\u2013]?\s*")
TIME_ONLY = re.compile(r"^\[?\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\]?$")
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


def docx_text(data):
    """The text of a Word file, in the order of the page: one line per paragraph, and one line per table row (a row of two
    cells, 'Rose' and 'Let's start', becomes 'Rose: Let's start'; a first cell that is only a time is dropped)."""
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
                    if text and (not cells or cells[-1] != text):   # a merged cell comes back once for each column it spans
                        cells.append(text)
                if cells and TIME_ONLY.match(cells[0]):
                    cells = cells[1:]
                lines.append(f"{cells[0]}: {' '.join(cells[1:])}" if len(cells) >= 2 else " ".join(cells))
    return "\n".join(lines)


def read_transcript(filename, data):
    """The text of an uploaded transcript, whether it is a .txt or a Word file."""
    if (filename or "").lower().endswith(".docx"):
        return docx_text(data)
    return decode(data)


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
    utterances, speakers = parse_transcript(read_transcript(filename, data))
    passage_id = passage_id_for(filename)
    PASSAGES_DIR.mkdir(parents=True, exist_ok=True)
    passage = {"passage_id": passage_id, "source": f"uploaded file {filename}", "speakers": speakers,
               "utterances": utterances}
    (PASSAGES_DIR / f"{passage_id}.json").write_text(json.dumps(passage, ensure_ascii=False, indent=1), encoding="utf-8")
    (PASSAGES_DIR / f"{passage_id}.txt").write_text("\n".join(line_text(u) for u in utterances) + "\n", encoding="utf-8")
    passage_lines.cache_clear()
    counts = {letter: sum(1 for u in utterances if u["speaker"] == letter) for letter in speakers}
    return passage_id, {"lines": len(utterances), "speakers": {speakers[k]: counts[k] for k in speakers}}


# ----------------------------------------------------------------------------------------------------------------------
# meeting.attendance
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


def speaker_name(entry):
    return re.sub(r"\s*\([^)]*\)\s*$", "", entry).strip()


def spoken_names(speakers, utterances):
    letters = {u["speaker"] for u in utterances}
    return [speaker_name(speakers[letter]) for letter in sorted(letters) if letter in speakers]


def passage_speakers(passage_id):
    return spoken_names(speaker_entries(passage_id), load_passage(passage_id)["utterances"])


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
# The people the 'Minutes recorded by' list offers besides the meeting's own attendees (faculty.json).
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
