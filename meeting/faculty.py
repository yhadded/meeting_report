"""The people the 'Minutes recorded by' list offers besides the meeting's own attendees (meeting/faculty.json)."""
import json
import re
from pathlib import Path

FACULTY_FILE = Path(__file__).parent / "faculty.json"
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
