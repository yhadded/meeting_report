"""Who attended, and the faculty list behind 'Minutes recorded by'."""
import json
import re

from config import FACULTY_FILE
from meeting.transcript import speaker_entries, speaker_name


STATUSES = ("present", "excused", "absent")

NAME_STOP = {"de", "van", "der", "von", "da", "di", "le", "la", "el", "al", "bin", "ben", "mr", "mrs", "ms", "dr"}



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

HONORIFIC = re.compile(r"^(?:prof|dr|mr|mrs|ms|miss)\.?\s+", re.IGNORECASE)



TEACHES = re.compile(r"professor|lecturer|faculty", re.IGNORECASE)   # not the engineers and office staff



def faculty_people():
    """[{'name', 'role', 'group'}] sorted by name (the title is not counted). An unreadable file gives an empty list."""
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
