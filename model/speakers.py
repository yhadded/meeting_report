import json
import re

from meeting.transcript import speaker_name
from model.llm import ask_model


UNNAMED = re.compile(r"Speaker ([A-Z])")

UNKNOWN = "unknown"

NAMES_SYSTEM = (
    "You work out who is speaking in a meeting. The lines show a letter instead of a name for some speakers. Read all the "
    "lines and use what is said: a speaker who introduces themselves; a speaker who is called by name, who is usually the "
    "one who answers right after, or the one who spoke just before when somebody thanks them; a task or a report that "
    "somebody gives to a named person and the speaker who then accepts it or reports on it; the chair, who usually opens "
    "and closes the meeting. A speaker who says a name to somebody else is not that person. Each name belongs to one "
    "speaker only. For every speaker letter give first the clue you used, with its line numbers, and then the name. "
    f"If nothing in the lines shows who a speaker is, answer '{UNKNOWN}': never guess."
)


def unnamed_letters(speakers, utterances):
    said = {u["speaker"] for u in utterances}
    return [x for x in sorted(said) if x not in speakers or UNNAMED.fullmatch(speakers[x])]


def names_schema(letters, invitees):
    name = {"type": "string", "enum": [*invitees, UNKNOWN]} if invitees else {"type": "string", "maxLength": 60}
    row = {"type": "object",
           "properties": {"speaker": {"type": "string", "enum": [f"Speaker {x}" for x in letters]},
                          "clue": {"type": "string", "maxLength": 200}, "name": name},
           "required": ["speaker", "clue", "name"]}
    return {"type": "object", "properties": {"speakers": {"type": "array", "items": row, "maxItems": len(letters)}},
            "required": ["speakers"]}


def names_another(name, said):
    first = re.escape(name.split()[0])
    rest = re.sub(rf"\b(?:i am|i'm|my name is|this is|it's)\s+{first}\b", " ", said, flags=re.IGNORECASE)
    return bool(re.search(rf"\b{first}\b", rest, flags=re.IGNORECASE))


def parse_names(answer, letters, invitees, taken, transcript_words, said):
    try:
        rows = json.loads(answer)["speakers"]
        pairs = [(row["speaker"], " ".join(str(row["name"]).split())) for row in rows]
    except (ValueError, KeyError, TypeError):
        return {}
    found = {}
    for speaker, name in pairs:
        match = UNNAMED.fullmatch(str(speaker))
        if not match or match.group(1) not in letters or not name or name.lower() == UNKNOWN or UNNAMED.fullmatch(name):
            continue
        if not invitees and name.split()[0].lower() not in transcript_words:
            continue
        if names_another(name, said.get(match.group(1), "")):
            continue
        found.setdefault(match.group(1), name)
    used = [speaker_name(x).lower() for x in taken] + [x.lower() for x in found.values()]
    return {letter: name for letter, name in found.items() if used.count(name.lower()) == 1}


def find_names(passage, speakers, lines, evidence, info, invitees, num_ctx):
    letters = unnamed_letters(speakers, lines)
    if not letters:
        return {}
    listed = f"Invited people: {', '.join(invitees)}.\n" if invitees else ""
    chair = f"Chair: {info['chair']}.\n" if info.get("chair") else ""
    messages = [
        {"role": "system", "content": NAMES_SYSTEM},
        {"role": "user", "content": f"{listed}{chair}\nMeeting lines:\n\n{evidence}\n\n"
                                    f"Who are {', '.join('Speaker ' + x for x in letters)}?"},
    ]
    answer = ask_model(messages, num_ctx, schema=names_schema(letters, invitees))
    taken = [name for x, name in speakers.items() if x not in letters]
    words = set(re.findall(r"\w+", " ".join(u["text"] for u in passage["utterances"]).lower()))
    said = {x: " ".join(u["text"] for u in passage["utterances"] if u["speaker"] == x) for x in letters}
    return parse_names(answer, letters, invitees, taken, words, said)
