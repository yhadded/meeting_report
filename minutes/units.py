"""The departments, labs and committees the minutes can be made for (minutes/units.json)."""
import json
from pathlib import Path

from minutes.template import CHAIR_ROLE, TITLE, clean_text

UNITS_FILE = Path(__file__).parent / "units.json"
OTHER = "Other\u2026"


def load_units():
    """[{'name', 'title', 'chair_role'}] from the file. An unreadable file gives an empty list: the app then asks for a title."""
    try:
        data = json.loads(UNITS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    units = []
    for item in data.get("units", []) if isinstance(data, dict) else []:
        name = clean_text(item.get("name"))
        if name:
            units.append({"name": name, "title": clean_text(item.get("title")) or name,
                          "chair_role": clean_text(item.get("chair_role")) or CHAIR_ROLE})
    return units


def unit_fields(choice, typed_title=""):
    """The title and the chair's role of the minutes for the unit that was chosen (or for a title that was typed)."""
    for unit in load_units():
        if unit["name"] == choice:
            return {"title": unit["title"], "chair_role": unit["chair_role"]}
    return {"title": clean_text(typed_title) or TITLE, "chair_role": CHAIR_ROLE}
