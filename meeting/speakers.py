import json
import re
from collections import Counter

from config import PASSAGES_DIR
from meeting.passages import load_passage, meeting_of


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
