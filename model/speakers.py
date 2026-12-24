import re

from meeting.transcript import speaker_name


UNNAMED = re.compile(r"Speaker ([A-Z])")

UNKNOWN = "unknown"


def unnamed_letters(speakers, utterances):
    said = {u["speaker"] for u in utterances}
    return [x for x in sorted(said) if x not in speakers or UNNAMED.fullmatch(speakers[x])]


def names_another(name, said):
    first = re.escape(name.split()[0])
    rest = re.sub(rf"\b(?:i am|i'm|my name is|this is|it's)\s+{first}\b", " ", said, flags=re.IGNORECASE)
    return bool(re.search(rf"\b{first}\b", rest, flags=re.IGNORECASE))


def parse_names(rows, letters, invitees, taken, transcript_words, said):
    try:
        pairs = [(row["speaker"], " ".join(str(row["name"]).split())) for row in rows]
    except (KeyError, TypeError):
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


def resolve_names(passage, speakers, rows, letters, invitees):
    utterances = passage["utterances"]
    taken = [name for x, name in speakers.items() if x not in letters]
    words = set(re.findall(r"\w+", " ".join(u["text"] for u in utterances).lower()))
    said = {x: " ".join(u["text"] for u in utterances if u["speaker"] == x) for x in letters}
    return parse_names(rows, letters, invitees, taken, words, said)
