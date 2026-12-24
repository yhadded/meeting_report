import json
import re
import time
from collections import Counter

from meeting.dates import in_digits, spoken_time
from meeting.transcript import LINE_ID, same_person, speaker_entries, speaker_labels, speaker_legend, speaker_name
from minutes.template import (ACTIONS_LEAD, ACTIONS_TITLE, blank_header, clean_text, CLOSING_TITLE, NO_ACTIONS,
    NO_OPENING, OPENING_TITLE)
from model.agent import evidence_text, investigate, line_budget
from model.llm import write_actions, write_opening, write_part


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


MAX_CUTS = 14

TEMPLATE_PART = r"(?:opening|welcome|introductions?|agenda|closing|closure|conclusions?|adjournment|remarks|overview)"

TEMPLATE_TITLE = re.compile(
    rf"^(?:the )?(?:meeting )?{TEMPLATE_PART}(?: (?:and|&) (?:the )?{TEMPLATE_PART})*(?: of (?:the )?meeting)?$"
    r"|^actions?$|\baction (?:items?|points?)\b|\bfollow[- ]?up\b|\bnext steps\b", re.IGNORECASE)

EVERYONE = {"all", "everyone", "everybody", "all attendees", "all members", "all participants", "the group", "the team"}

SAME_TASK = 0.8

SMALL_WORDS = {"a", "an", "the", "to", "and", "of", "their", "his", "her", "its", "own", "each"}

REPORTING_WORDS = {"it", "was", "were", "that", "group", "team", "decided", "agreed", "noted", "suggested", "proposed",
                   "discussed", "mentioned", "stated"}

NEGATIONS = {"not", "no", "never", "without"}

CONTAINED = 0.75

CONTAINED_WORDS = 6

LEAD_SHARE = 0.7

LEAD_LINES = 3

CLAIMED = re.compile(r"^(?:(?:the )?(?:group|team) (?:agreed|decided)|it was (?:agreed|decided)|agreed|decided)"
                     r" (that|to)\b", re.IGNORECASE)

NOT_A_TASK = re.compile(r"^(?:receive|be sent|be given|await)\b|^get\b.*\b(?:instructions|e-?mails?)\b", re.IGNORECASE)

MEETING_END = re.compile(r"^the (?:group|meeting) (?:was )?(?:concluded|adjourned)\b", re.IGNORECASE)



def partial_json(text):
    text = text or ""
    start = next((i for i, ch in enumerate(text) if ch in "{["), None)
    if start is None:
        return None
    text = text[start:]
    stack, in_string, escaped, hex_left = [], False, False, 0
    cuts = []
    for i, ch in enumerate(text):
        if in_string:
            if hex_left:
                hex_left -= 1
            elif escaped:
                escaped = False
                if ch == "u":
                    hex_left = 4
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
            cuts.append((text[:i + 1], "".join(reversed(stack))))
        elif ch in "}]":
            if stack:
                stack.pop()
            cuts.append((text[:i + 1], "".join(reversed(stack))))
        elif ch == ",":
            cuts.append((text[:i], "".join(reversed(stack))))
    tail = text
    if in_string:
        if hex_left:
            tail = tail[:len(tail) - (4 - hex_left) - 2]
        elif escaped:
            tail = tail[:-1]
        tail += '"'
    for kept, closers in [(tail, "".join(reversed(stack)))] + cuts[::-1][:MAX_CUTS]:
        try:
            return json.loads(kept + closers)
        except ValueError:
            continue
    return None



def _bullets(items):
    out = []
    for item in items if isinstance(items, list) else []:
        text = clean_text(item.get("text")) if isinstance(item, dict) else ""
        if text:
            out.append(in_digits(text))
    return out



def _once(bullets):
    found = {}
    for bullet in bullets:
        found.setdefault(bullet.casefold(), bullet)
    return list(found.values())



def _words(text):
    return {w for w in re.findall(r"\w+", text.casefold()) if w not in SMALL_WORDS}


def _same(a, b):
    x, y = _words(a), _words(b)
    if not x or not y:
        return False
    if {w for w in x if w.isdigit()} != {w for w in y if w.isdigit()}:
        return False
    if x & NEGATIONS != y & NEGATIONS:
        return False
    x, y = x - REPORTING_WORDS, y - REPORTING_WORDS
    if not x or not y:
        return False
    return len(x & y) / len(x | y) >= SAME_TASK


def _covered(new, old):
    x, y = _words(new), _words(old)
    if x & NEGATIONS != y & NEGATIONS or not {w for w in x if w.isdigit()} <= y:
        return False
    x, y = x - REPORTING_WORDS, y - REPORTING_WORDS
    return len(x) >= CONTAINED_WORDS and len(x & y) / len(x) >= CONTAINED


def _cited(item, spoke):
    ids = LINE_ID.findall(str(item.get("line_ids"))) if isinstance(item, dict) else []
    return [spoke[i] for i in ids if i in spoke]


def _points(items, spoke, chair):
    out = []
    for item in items if isinstance(items, list) else []:
        for text in _bullets([item]):
            said = set(_cited(item, spoke))
            if len(said) == 1 and chair not in said:
                text = CLAIMED.sub(lambda m: f"It was suggested {m.group(1).lower()}", text)
            out.append(text)
    return out


def _led_by(items, spoke, lead):
    said = Counter(name for item in items if isinstance(items, list) for name in _cited(item, spoke))
    if not said:
        return lead
    name, lines = said.most_common(1)[0]
    total = sum(said.values())
    return name if total >= LEAD_LINES and lines / total >= LEAD_SHARE else lead


def _subject(title):
    head = re.split(r"\s+(?:and|&)\s+", title.casefold())[0]
    return head if len(head.split()) > 1 else title.casefold()


def _joined(names):
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _renamed(text, names):
    for letter, name in names.items():
        text = re.sub(rf"{re.escape(name)} \(Speaker {letter}\)", lambda m: name, text)
        text = re.sub(rf"\bSpeaker {letter}\b", lambda m: name, text)
    return text


def _actions(items, names, everyone):
    tasks = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        task = _renamed(clean_text(item.get("task")), names)
        owners = item.get("owners") if isinstance(item.get("owners"), list) else []
        owners = [_renamed(clean_text(o), names) for o in owners if clean_text(o)]
        owners = ["All" if o.casefold() in EVERYONE else o for o in owners]
        for owner in owners:
            task = re.sub(rf"^{re.escape(owner)}\s+to\s+", "", task, flags=re.IGNORECASE)
        task = re.sub(r"^to\s+", "", task, flags=re.IGNORECASE)
        if not task or NOT_A_TASK.match(task):
            continue
        entry = next((t for t in tasks if _same(t["task"], task)), None)
        if entry is None:
            entry = {"task": task, "owners": []}
            tasks.append(entry)
        entry["owners"] += [o for o in owners if o not in entry["owners"]]
    out = []
    for entry in tasks:
        owners = list(dict.fromkeys(entry["owners"]))
        if "All" in owners or (len(everyone) > 1 and set(everyone) <= set(owners)):
            owners = ["All"]
        task = entry["task"]
        if owners:
            start = task if task[1:2].isupper() else task[0].lower() + task[1:]
            task = f"{_joined(owners)} to {start}"
        out.append(in_digits(task))
    return out


def live_rows(parts, chair="", names=None, everyone=(), spoke=None):
    names, spoke = names or {}, spoke or {}
    parts = [p if isinstance(p, dict) else {} for p in parts] or [{}]
    opening = [_renamed(b, names) for b in _bullets(parts[0].get("opening"))]
    rows = [{"title": OPENING_TITLE, "lead": chair, "bullets": opening}]
    named, written = {}, list(opening)
    for part in parts:
        topics = part.get("topics")
        for topic in topics if isinstance(topics, list) else []:
            if not isinstance(topic, dict):
                continue
            title = _renamed(clean_text(topic.get("title")), names)
            items = topic.get("bullets") if isinstance(topic.get("bullets"), list) else []
            bullets = [_renamed(b, names) for b in _points(items, spoke, chair)]
            if not (title or bullets) or TEMPLATE_TITLE.search(title):
                continue
            row = named.get(_subject(title))
            lead = _led_by(items, spoke, _renamed(clean_text(topic.get("lead")), names))
            fresh = []
            for bullet in bullets:
                if not MEETING_END.match(bullet) and not any(
                        _same(bullet, other) or _covered(bullet, other) for other in written):
                    fresh.append(bullet)
                    written.append(bullet)
            if row:
                row["bullets"] += fresh
                row["lead"] = row["lead"] or lead
                continue
            if bullets and not fresh:
                continue
            rows.append({"title": title or "…", "lead": lead, "bullets": fresh})
            if title:
                named[_subject(title)] = rows[-1]
    actions = _actions([a for part in parts for a in part.get("actions") or []], names, everyone)
    rows.append({"title": ACTIONS_TITLE, "lead": ACTIONS_LEAD if actions else "", "bullets": actions})
    closing = next((part["closing"] for part in reversed(parts) if part.get("closing")), [])
    closing = [_renamed(b, names) for b in _bullets(closing)]
    rows.append({"title": CLOSING_TITLE, "lead": chair if closing else "", "bullets": closing})
    for row in rows:
        row["bullets"] = _once(row["bullets"])
    return rows



class Live:

    def __init__(self, callback, frame, context, interval=0.25, clock=time.monotonic):
        self.callback, self.frame, self.interval, self.clock = callback, frame, interval, clock
        self.context = context
        self.done, self.current, self.total, self.sent = [], None, 1, None

    def part(self, number, total):
        self.total, self.current = total, ""
        self.send()

    def text(self, text):
        self.current = text
        now = self.clock()
        if self.sent is None or now - self.sent >= self.interval:
            self.send()

    def finish(self, data):
        self.done.append(data)
        self.current = None
        self.send()

    def send(self):
        parts = list(self.done)
        if self.current is not None:
            parts.append(partial_json(self.current) or {})
        self.sent = self.clock()
        context = self.context(parts[0] if parts else {})
        self.callback(dict(self.frame, rows=live_rows(parts, **context)))

LIVE_INTERVAL = 0.25


WINDOW_LINES = 60

WINDOW_OVERLAP = 10

WINDOW_FOLD = 20



def window_ranges(n_lines, size=WINDOW_LINES, overlap=WINDOW_OVERLAP, fold=WINDOW_FOLD):
    if n_lines <= size:
        return [(0, n_lines)]
    ranges, start = [], 0
    while True:
        end = min(start + size, n_lines)
        ranges.append((start, end))
        if end == n_lines:
            break
        start += size - overlap
    if len(ranges) > 1 and ranges[-1][1] - ranges[-2][1] < fold:
        ranges.pop()
        ranges[-1] = (ranges[-1][0], n_lines)
    return ranges

WINDOW_SIZE = 120



def part_ranges(n_lines, num_ctx):
    fits = n_lines <= line_budget(num_ctx)
    size = max(WINDOW_FOLD, min(WINDOW_SIZE, line_budget(num_ctx) - WINDOW_FOLD))
    return [(0, n_lines)] if fits else window_ranges(n_lines, size, WINDOW_OVERLAP)



def count_parts(n_lines, num_ctx):
    return len(part_ranges(n_lines, num_ctx))



BLOCK_LINES = 120

BLOCK_FOLD = 40



def lap(trace, timed, step, started):
    entry = {"step": step, "seconds": round(time.monotonic() - started, 1)}
    trace["timings"].append(entry)
    if timed:
        timed(entry)



def read_meeting_with_tools(passage, speakers, frame, num_ctx, progress, trace, timed):
    utterances = passage["utterances"]
    ranges = part_ranges(len(utterances), num_ctx)
    seen = set()
    for number, (start, end) in enumerate(ranges, 1):
        labels = speaker_labels(speakers)
        legend = speaker_legend(speakers, labels)
        info = meeting_info(frame, speakers, utterances)
        of_part = "" if len(ranges) == 1 else f", part {number} of {len(ranges)}"
        started = time.monotonic()
        toolbox, run, record = investigate(passage, start, end, number, len(ranges), labels, legend, info, num_ctx,
                                           progress)
        if not toolbox.seen:
            raise ValueError("The agent did not read any transcript lines. Check that the model supports tool calling in your Ollama version, then try again.")
        lap(trace, timed, f"Agent reading the transcript{of_part}", started)
        seen |= toolbox.seen
        trace["parts"].append(record)
    return seen



def line_labels(speakers, utterances):
    labels = speaker_labels(speakers)
    return {x: labels.get(x, f"Speaker {x}") for x in sorted({u["speaker"] for u in utterances})}



class Who:

    def __init__(self, passage, speakers, frame, attendance):
        self.passage, self.speakers, self.frame, self.attendance = passage, speakers, frame, attendance
        utterances = passage["utterances"]
        self.invitees = [row["name"] for row in (attendance or {}).get("rows") or []]
        self.letters = unnamed_letters(speakers, utterances)
        self.shown = line_labels(speakers, utterances)
        self.given = frame["header"].get("chair") or ""
        self.found = {}

    def name(self, letter):
        entry = self.found.get(letter) or self.speakers.get(letter)
        return speaker_name(entry) if entry else f"Speaker {letter}"

    def chair(self, opening):
        if self.given:
            return self.given
        picked = opening.get("chair") if isinstance(opening, dict) else ""
        letter = next((x for x, label in self.shown.items() if label == picked), "")
        if not letter:
            return ""
        self.learn(opening)
        self.frame["header"]["chair"] = self.name(letter)
        return self.frame["header"]["chair"]

    def context(self, opening):
        chair = self.chair(opening)
        return {"chair": chair, "names": {x: self.name(x) for x in self.found},
                "everyone": [self.name(x) for x in self.shown],
                "spoke": {u["line_id"]: self.name(u["speaker"]) for u in self.passage["utterances"]}}

    def learn(self, opening):
        if self.found or not self.letters:
            return
        rows = opening.get("speakers")
        self.found = resolve_names(self.passage, self.speakers, rows if isinstance(rows, list) else [],
                                   self.letters, self.invitees)
        if self.found:
            self.speakers.update(self.found)
            self.frame["attendees"], self.frame["apologies"] = people(
                self.attendance, self.speakers, self.passage["utterances"])



def write_minutes(passage, seen, who, num_ctx, progress, live, trace, timed):
    utterances = passage["utterances"]

    def ranges(size):
        found = [sorted(n for n in seen if start < n <= end)
                 for start, end in window_ranges(len(utterances), size, 0, BLOCK_FOLD)]
        return [block for block in found if block]

    blocks = ranges(BLOCK_LINES)
    chunks = ranges(line_budget(num_ctx))
    total = 1 + len(blocks) + len(chunks)
    parts, written = [], {}

    def write(step, block, ask):
        if progress:
            progress(len(parts), total, step)
        started = time.monotonic()
        first, last = utterances[block[0] - 1]["line_id"], utterances[block[-1] - 1]["line_id"]
        data = ask(first, last, evidence_text(utterances, block, line_labels(who.speakers, utterances)))
        lap(trace, timed, f"{step} (lines {block[0]}-{block[-1]})", started)
        parts.append(data)
        return data

    data = write("Writing the opening", chunks[0], lambda first, last, body: write_opening(
        passage, first, last, body, who.letters, who.shown.values(), who.invitees, not who.given, num_ctx, live,
        1, total))
    who.learn(data)
    opened = live_rows([data], **who.context(data))[0]
    if opened["bullets"]:
        written[opened["title"]] = opened["bullets"]
    if who.letters:
        trace["parts"][0]["names"] = {f"Speaker {x}": name for x, name in who.found.items()}

    labels = list(line_labels(who.speakers, utterances).values())
    legend = speaker_legend(who.speakers, speaker_labels(who.speakers))
    for number, block in enumerate(blocks, 1):
        of_block = "" if len(blocks) == 1 else f", block {number} of {len(blocks)}"
        data = write(f"Writing the discussion{of_block}", block, lambda first, last, body: write_part(
            passage, first, last, body, number, len(blocks), labels, legend, num_ctx, live, 1 + number, total,
            {title: list(points) for title, points in written.items()}))
        for row in live_rows([parts[0], data], **who.context(parts[0]))[1:-2]:
            written.setdefault(row["title"], []).extend(row["bullets"])
    for number, chunk in enumerate(chunks, 1):
        of_chunk = "" if len(chunks) == 1 else f", part {number} of {len(chunks)}"
        closing = number == len(chunks)
        step = "Writing the actions and closing" if closing else "Writing the actions"
        write(f"{step}{of_chunk}", chunk, lambda first, last, body: write_actions(
            passage, first, last, body, legend, closing, num_ctx, live, 1 + len(blocks) + number, total))
    return parts



def speaking(speakers, utterances):
    return [speaker_name(speakers[x]) if x in speakers else f"Speaker {x}" for x in sorted({u["speaker"] for u in utterances})]


def people(attendance, speakers, utterances):
    if attendance and attendance.get("rows"):
        names = {"present": [], "excused": []}
        spoke = speaking(speakers, utterances)
        for row in attendance["rows"]:
            status = row.get("status")
            if status == "excused" and any(same_person(row["name"], name) for name in spoke):
                status = "present"
            if status in names:
                names[status].append(row["name"])
        return names["present"], names["excused"]
    return speaking(speakers, utterances), []


def minutes_frame(fields, attendance, speakers, utterances):
    attendees, apologies = people(attendance, speakers, utterances)
    iso = clean_text(fields.get("date_iso")) or clean_text((attendance or {}).get("date"))
    header = blank_header(title=fields.get("title"), chair_role=fields.get("chair_role"), chair=fields.get("chair"),
                          recorded_by=fields.get("recorded_by"), date_iso=iso, time=fields.get("time"), location=fields.get("location"))
    return {"header": header, "attendees": attendees, "apologies": apologies}



def opening_speaker(items, speakers, utterances):
    spoke = {u["line_id"]: u["speaker"] for u in utterances}
    said = Counter()
    for item in items:
        ids = LINE_ID.findall(str(item.get("line_ids"))) if isinstance(item, dict) else []
        if ids and ids[0] in spoke:
            said[spoke[ids[0]]] += 1
    if not said:
        return ""
    letter = said.most_common(1)[0][0]
    return speaker_name(speakers[letter]) if letter in speakers else f"Speaker {letter}"



def meeting_info(frame, speakers, utterances):
    header = frame["header"]
    return {"date_iso": header.get("date_iso"), "time": header.get("time"), "location": header.get("location"),
            "chair": header.get("chair"), "attendees": frame["attendees"], "apologies": frame["apologies"],
            "speakers": speaking(speakers, utterances)}



def build_minutes(passage, fields=None, attendance=None, num_ctx=32768, progress=None, live=None, timed=None):
    began = time.monotonic()
    fields = fields or {}
    utterances = passage["utterances"]
    speakers = speaker_entries(passage)
    frame = minutes_frame(fields, attendance, speakers, utterances)
    frame["header"]["time"] = frame["header"].get("time") or spoken_time([u["text"] for u in utterances])
    who = Who(passage, speakers, frame, attendance)

    view = Live(live, frame, who.context, LIVE_INTERVAL) if live else None
    trace = {"method": "agent", "parts": [], "timings": []}
    seen = read_meeting_with_tools(passage, speakers, frame, num_ctx, progress, trace, timed)
    parts = write_minutes(passage, seen, who, num_ctx, progress, view, trace, timed)
    chair = who.chair(parts[0]) or opening_speaker(parts[0]["opening"], speakers, utterances)
    frame["header"]["chair"] = chair
    context = dict(who.context(parts[0]), chair=chair)
    opening, *rows, actions, closing = live_rows(parts, **context)
    closing["lead"] = chair
    opening["bullets"] = opening["bullets"] or [NO_OPENING]
    actions["bullets"] = actions["bullets"] or [NO_ACTIONS]
    rows = [opening, *rows, actions, closing]
    trace["total_seconds"] = round(time.monotonic() - began, 1)
    return {"passage_id": passage["passage_id"], "minutes": dict(frame, rows=rows), "trace": trace}
