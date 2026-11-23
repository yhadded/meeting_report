"""Collect who is who in AMI meetings and write data/speakers.json.

Roles come from corpusResources/meetings.xml (one row per speaker letter in each meeting).
Names come from the self-introductions in the converted transcripts (<meeting>_full.json),
for example "My name is Rose Lindgren" or "I'm Jessy". The same person keeps one name in
all meetings of a series, because meetings.xml gives every person one participant id.

Run it from the project folder, the same way as convert_ami.py:
    python collect_speakers.py data\\raw\\ami_public_manual_1.6.2
    python collect_speakers.py data\\raw\\ami_public_manual_1.6.2 ES2008 ES2009a

Without meeting ids it uses every *_full.json in data/passages. A meeting id can be a whole
meeting (ES2008a) or a series (ES2008). The result is a file you can edit by hand. A rerun
keeps what is already in the file; use --overwrite to start again.
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROLE_NAMES = {
    "PM": "Project Manager",
    "ID": "Industrial Designer",
    "UI": "User Interface Designer",
    "ME": "Marketing Expert",
}
NOTE = (
    "Who is who in each meeting. Written by collect_speakers.py; edit by hand where a name is wrong. "
    "'participants' gives one name per person (the id comes from AMI's meetings.xml), 'meetings' gives "
    "the speaker letter, person and role per meeting. A 'name' inside a meeting row overrides the "
    "participant's name for that meeting."
)

ATTR = re.compile(r'([\w:.\-]+)\s*=\s*"([^"]*)"')
MEETING = re.compile(r'<meeting\s[^>]*?\bobservation\s*=\s*"([^"]+)"[^>]*>(.*?)</meeting\s*>', re.S)
SPEAKER = re.compile(r"<speaker\s[^>]*>", re.S)

# "My name is Rose Lindgren", "my name's Iain", "I'm Jessy", "I am Rose", "call me Al"
INTRO = re.compile(
    r"\b(?P<how>[Mm]y name(?:'s| is)|I'm|I am|[Cc]all me)\s+(?P<name>[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)"
)
STRONG = ("my name",)     # "My name is ..." counts more than "I'm ..."
EARLY_LINES = 120        # "I'm X" only counts near the start of a meeting; "my name is X" counts anywhere

NOT_NAMES = set("""
project manager industrial designer user interface marketing expert pm id ui
okay ok um uh hmm mm yeah yes no well so and but just sorry sure not now here there really very quite also
still going gonna glad happy excited fine good great alright right back done ready trying supposed afraid
actually probably kind sort the a an in on at from with then i we you he she it they this that what when
where who how one two three four five six seven eight nine ten
monday tuesday wednesday thursday friday saturday sunday
january february march april may june july august september october november december
american british english scottish welsh irish dutch german french italian spanish greek swiss canadian
australian indian chinese japanese korean polish russian swedish norwegian danish finnish portuguese
mexican brazilian european african asian
""".split())


def attributes(tag):
    return {k.split(":")[-1]: v for k, v in ATTR.findall(tag)}


def read_meetings(xml_path):
    """{meeting: {letter: {'participant': id, 'code': role code}}} from meetings.xml.
    Read as text, so it does not matter how the file declares its namespaces."""
    text = xml_path.read_text(encoding="utf-8", errors="replace")
    meetings = {}
    for observation, body in MEETING.findall(text):
        rows = {}
        for tag in SPEAKER.findall(body):
            attrs = attributes(tag)
            letter = attrs.get("nxt_agent", "")
            if re.fullmatch(r"[A-Z]", letter):
                rows[letter] = {"participant": attrs.get("global_name", ""), "code": attrs.get("role", "")}
        meetings[observation] = rows
    return meetings


def find_meetings_xml(ami_root):
    for candidate in (ami_root / "corpusResources" / "meetings.xml", ami_root / "meetings.xml"):
        if candidate.is_file():
            return candidate
    sys.exit(f"meetings.xml not found in {ami_root}. It should be in {ami_root / 'corpusResources'}.")


def clean_name(raw):
    """The name from a regex match, or '' when it is a role, a filler word or a nationality."""
    words = raw.split()
    while words and words[-1].lower() in NOT_NAMES:
        words.pop()
    if not words or words[0].lower() in NOT_NAMES:
        return ""
    return " ".join(words)


def snippet(text, start, end, before=25, after=30):
    """The part of `text` around a match, cut at word boundaries."""
    left = max(0, start - before)
    if left:
        left = text.find(" ", left) + 1 or left
    right = min(len(text), end + after)
    if right < len(text):
        right = max(end, text.rfind(" ", end, right))
    return text[left:right].strip()


def intro_candidates(utterances):
    """{letter: [(score, line number, name, line id, evidence)]} from what each speaker says about themselves."""
    found = defaultdict(list)
    for number, u in enumerate(utterances, 1):
        text = u["text"].replace("’", "'")
        for m in INTRO.finditer(text):
            strong = m.group("how").lower().startswith(STRONG)
            if not strong and number > EARLY_LINES:
                continue
            name = clean_name(m.group("name"))
            if not name:
                continue
            around = snippet(text, m.start(), m.end())
            found[u["speaker"]].append((2 if strong else 1, number, name, u["line_id"], around))
    return found


def pick_name(candidates):
    """Choose one name from [(score, order, name, where, evidence)]. 'Rose' and 'Rose Lindgren' count as one person.
    Returns (name, where, evidence, others)."""
    if not candidates:
        return "", "", "", {}
    groups = {}
    for score, order, name, where, evidence in sorted(candidates, key=lambda c: (c[1], -c[0])):
        key = next((k for k in groups if k.split()[0] == name.split()[0]), name)
        group = groups.setdefault(key, {"name": name, "score": 0, "best": None})
        group["score"] += score
        if len(name.split()) > len(group["name"].split()):
            group["name"] = name
        if group["best"] is None or (score, -order) > (group["best"][0], -group["best"][1]):
            group["best"] = (score, order, where, evidence)
    ranked = sorted(groups.values(), key=lambda g: (-g["score"], g["best"][1]))
    top = ranked[0]
    return top["name"], top["best"][2], top["best"][3], {g["name"]: g["score"] for g in ranked[1:]}


def load_utterances(passages, meeting):
    path = passages / f"{meeting}_full.json"
    if not path.is_file():
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("utterances", [])


def wanted_meetings(requested, in_xml, passages):
    """Meeting ids to process, in order. A request can be a meeting id or the start of one (a series)."""
    if not requested:
        requested = sorted(p.name[:-len("_full.json")] for p in passages.glob("*_full.json"))
        if not requested:
            sys.exit(f"No *_full.json in {passages}. Convert a meeting first (convert_ami.py) or name the meetings.")
    chosen = []
    for item in requested:
        matches = sorted(m for m in in_xml if m == item or m.startswith(item))
        if not matches:
            print(f"warning: {item} is not in meetings.xml, skipped")
        chosen += [m for m in matches if m not in chosen]
    return chosen


def collect(meetings_xml, passages, requested):
    in_xml = read_meetings(meetings_xml)
    chosen = wanted_meetings(requested, in_xml, passages)
    warnings, rows = [], {}
    candidates = defaultdict(list)       # participant -> name candidates
    for meeting in chosen:
        table = in_xml[meeting]
        utterances = load_utterances(passages, meeting)
        if utterances is None:
            warnings.append(f"{meeting}: no {meeting}_full.json in {passages}, so no names were read from it")
            found = {}
        else:
            found = intro_candidates(utterances)
            for letter in sorted({u["speaker"] for u in utterances} - set(table)):
                warnings.append(f"{meeting}: speaker {letter} speaks in the transcript but is not in meetings.xml")
        rows[meeting] = {}
        for letter in sorted(set(table) | set(found)):
            row = table.get(letter, {"participant": "", "code": ""})
            person = row["participant"] or f"{meeting}_{letter}"
            code = row["code"]
            role = ROLE_NAMES.get(code, code)
            if code and code not in ROLE_NAMES:
                warnings.append(f"{meeting} {letter}: role code {code!r} is not one of {sorted(ROLE_NAMES)}; kept as written")
            rows[meeting][letter] = {"participant": person, "role": role}
            for score, order, name, line_id, evidence in found.get(letter, []):
                candidates[person].append((score, chosen.index(meeting) * 100000 + order, name, f"{meeting} {line_id}", evidence))
    participants = {}
    for person in sorted({r["participant"] for m in rows.values() for r in m.values()}):
        name, where, evidence, others = pick_name(candidates.get(person, []))
        entry = {"name": name, "evidence": f"{where}: {evidence}" if name else "no introduction found"}
        if others:
            entry["also_seen"] = others
        participants[person] = entry
    return {"note": NOTE, "participants": participants, "meetings": rows}, warnings


def merge(new, old):
    """Keep what is already in the file (it may have been edited by hand); add what is new."""
    merged = {"note": NOTE, "participants": dict(old.get("participants") or {}), "meetings": {}}
    for person, entry in new["participants"].items():
        have = merged["participants"].get(person)
        if not (isinstance(have, dict) and str(have.get("name") or "").strip()):
            merged["participants"][person] = entry
    old_meetings = old.get("meetings") or {}
    for meeting in sorted(set(old_meetings) | set(new["meetings"])):
        rows = dict(new["meetings"].get(meeting, {}))
        rows.update(old_meetings.get(meeting) or {})
        merged["meetings"][meeting] = dict(sorted(rows.items()))
    return merged


def show(data, new):
    print(f"{'meeting':8} {'':2} {'person':8} {'role':24} name")
    for meeting, rows in new["meetings"].items():
        for letter, row in rows.items():
            entry = data["participants"].get(row["participant"], {})
            name = entry.get("name") or "(none found)"
            print(f"{meeting:8} {letter:2} {row['participant']:8} {row['role'] or '(no role)':24} {name}")
    print("\nWhere each name came from (check these against the transcript):")
    for person, entry in data["participants"].items():
        if person in {r["participant"] for m in new["meetings"].values() for r in m.values()}:
            line = f"  {person}: {entry.get('name') or '(none)'}  <-  {entry.get('evidence', '')}"
            print(line)
            if entry.get("also_seen"):
                print(f"      also seen: {entry['also_seen']}")


def main():
    ap = argparse.ArgumentParser(description="Write data/speakers.json: speaker letters, names and roles of AMI meetings.")
    ap.add_argument("ami_root", type=Path, help="extracted ami_public_manual_1.6.2 folder")
    ap.add_argument("meetings", nargs="*", help="meeting ids or series, for example ES2008 (default: every *_full.json)")
    ap.add_argument("--passages", type=Path, default=Path("data/passages"))
    ap.add_argument("--out", type=Path, default=Path("data/speakers.json"))
    ap.add_argument("--overwrite", action="store_true", help="ignore what is already in the output file")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    new, warnings = collect(find_meetings_xml(args.ami_root), args.passages, args.meetings)
    if not new["meetings"]:
        sys.exit("No meetings to write.")
    old = {}
    if args.out.is_file() and not args.overwrite:
        try:
            old = json.loads(args.out.read_text(encoding="utf-8"))
        except ValueError:
            sys.exit(f"{args.out} is not valid JSON. Fix it or run with --overwrite.")
    data = merge(new, old) if old else new
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    show(data, new)
    for w in warnings:
        print("warning:", w)
    missing = [p for p, e in data["participants"].items() if not str(e.get("name") or "").strip()]
    if missing:
        print(f"\nNo name found for {', '.join(missing)}. Type the name into {args.out} (participants > name).")
    if old:
        print(f"\nKept what was already in {args.out}; only new meetings and names were added.")
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()