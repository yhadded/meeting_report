import json
import re
from pathlib import Path

from config import CHECKLIST_DIR
from meeting.passages import LINE_ID, meeting_of
from prompts.report import SECTION_CHOICES
from report.owners import EVERYONE, OWNER_PART, member_words, split_entry
from report.sections import is_not_stated, item_texts, split_sections


LEGACY_SECTIONS = {"Open questions": "Uncertain points"}   # checklists written before the two sections were merged


def clean_point(row):
    if not isinstance(row, dict):
        return None, "is not an object"
    pid = row.get("id")
    if not isinstance(pid, str) or not pid.strip():
        return None, 'has no "id"'
    sections = row.get("sections")
    if isinstance(sections, list):
        renamed = []
        for name in sections:
            name = LEGACY_SECTIONS.get(name, name) if isinstance(name, str) else name
            if name not in renamed:
                renamed.append(name)
        sections = renamed
    if not isinstance(sections, list) or not sections or any(s not in SECTION_CHOICES for s in sections):
        return None, '"sections" must be a list made of: ' + ", ".join(SECTION_CHOICES)
    words = row.get("any")
    if not isinstance(words, list) or not words or any(not isinstance(w, str) or not w.strip() for w in words):
        return None, '"any" must be a list of words to look for'
    lines = row.get("lines", [])
    if not isinstance(lines, list) or any(not isinstance(x, str) or not LINE_ID.fullmatch(x) for x in lines):
        return None, '"lines" must be a list of line IDs like "L0167"'
    owner = row.get("owner")
    if owner is not None and (not isinstance(owner, str) or not owner.strip()):
        return None, '"owner" must be "everyone", a role or a name'
    absent = bool(row.get("absent", False))
    if absent and owner:
        return None, '"owner" cannot be used together with "absent"'
    label = row.get("label")
    return {
        "id": pid.strip(),
        "label": label.strip() if isinstance(label, str) and label.strip() else pid.strip(),
        "lines": lines,
        "sections": sections,
        "any": [w.strip() for w in words],
        "owner": owner.strip() if owner else None,
        "absent": absent,
    }, None


def load_checklist(passage_id, directory=None):
    meeting = meeting_of(str(passage_id))
    if not re.fullmatch(r"[A-Za-z0-9_-]+", meeting):
        return None
    path = Path(directory or CHECKLIST_DIR) / f"{meeting}.json"
    if not path.is_file():
        return None
    out = {"meeting": meeting, "name": path.name, "points": [], "problems": []}
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["points"]
        if not isinstance(rows, list):
            raise TypeError("points is not a list")
    except (OSError, ValueError, KeyError, TypeError):
        out["problems"].append(f'{path.name} could not be read: it must be JSON with a list called "points"')
        return out
    used = set()
    for number, row in enumerate(rows, 1):
        point, why = clean_point(row)
        name = row.get("id") if isinstance(row, dict) and isinstance(row.get("id"), str) else f"point {number}"
        if why:
            out["problems"].append(f"{name} {why}")
        elif point["id"] in used:
            out["problems"].append(f'{name} is used twice: the second one was left out')
        else:
            used.add(point["id"])
            out["points"].append(point)
    return out


def _word_regex(words):
    return re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(w) for w in words) + ")", re.IGNORECASE)


def _owner_regexes(owner, speakers):
    words = set()
    for letter, entry in (speakers or {}).items():
        name, role = split_entry(entry)
        if owner.lower() in f"{name} {role}".lower():
            words.update(member_words({letter: entry}).get(letter, []))
    words = words or {owner}
    return [re.compile(r"(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])", re.IGNORECASE) for w in words if len(w) > 1]


def _owner_ok(item, owner, regexes):
    found = OWNER_PART.search(item)
    region = found.group(1) if found else item
    if owner.lower() == "everyone":
        return bool(EVERYONE.search(region))
    return any(r.search(region) for r in regexes)


def _find(point, blocks, present, speakers):
    words = _word_regex(point["any"])
    regexes = _owner_regexes(point["owner"], speakers) if point["owner"] else None
    for section in present:
        body = blocks[section]["body"]
        items = [body] if section == "Summary" else [t for t in item_texts(body) if not is_not_stated(t)]
        for item in items:
            if not words.search(item):
                continue
            if point["owner"] and section == "Action items" and not _owner_ok(item, point["owner"], regexes):
                continue
            return section, item
    return None


def check_known_points(report, checklist, line_ids, speakers=None):
    blocks = {}
    for block in split_sections(report):
        if block["name"] and block["name"] not in blocks:
            blocks[block["name"]] = block
    line_ids = set(line_ids)
    rows, left_out = [], 0
    for point in checklist["points"]:
        if not set(point["lines"]) <= line_ids:
            left_out += 1
            continue
        row = {"id": point["id"], "label": point["label"], "absent": point["absent"],
               "sections": point["sections"], "status": "skipped", "section": "", "item": ""}
        present = [s for s in point["sections"] if s in blocks]
        if present:
            hit = _find(point, blocks, present, speakers)
            row["status"] = ("fail" if hit else "pass") if point["absent"] else ("pass" if hit else "fail")
            if hit:
                row["section"], row["item"] = hit
        rows.append(row)
    tested = [r for r in rows if r["status"] != "skipped"]
    return {"points": rows, "passed": sum(r["status"] == "pass" for r in tested), "tested": len(tested),
            "skipped": len(rows) - len(tested), "left_out": left_out}
