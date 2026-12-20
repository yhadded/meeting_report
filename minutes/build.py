"""Write the minutes of a meeting for the fixed template: the model call, the checks on what it wrote, and the action-item pass."""
import json
import re
from datetime import date

from minutes.agent import investigate, line_budget
from minutes.document import (
    ACTIONS_TITLE,
    CLOSING_TITLE,
    OPENING_TITLE,
    Live,
    blank_header,
    clean_text,
)
from model.llm import RESERVE, ask_model, ask_model_stream, needs_parts
from model.prompts import (
    ACTION_SCHEMA,
    ACTION_SYSTEM,
    ACTION_TAIL_NOTE,
    AGENT_FACTS,
    MAX_ACTIONS,
    MAX_BULLETS,
    MAX_EDGE,
    MAX_TOPICS,
    STYLE,
    STYLE_REMINDER,
    SYSTEM,
    schema,
    window_note,
)
from tools.text import (
    ACTION_COMMIT,
    add_to_section,
    bullet_words,
    clean_owner,
    common_words,
    day_first,
    fix_weekday_dates,
    is_duplicate,
    is_not_stated,
    item_texts,
    section_items,
    split_sections,
    stem,
    stems,
)
from tools.transcript import (
    LINE_ID,
    line_text,
    parse_speakers,
    speaker_entries,
    speaker_labels,
    speaker_legend,
    speaker_name,
)

# ----------------------------------------------------------------------------------------------------------------------
# A long meeting is read in parts: where each part starts and ends.
# ----------------------------------------------------------------------------------------------------------------------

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


# ----------------------------------------------------------------------------------------------------------------------
# The pass that reads the last lines of the meeting again for tasks.
# ----------------------------------------------------------------------------------------------------------------------


TAIL_LINES = 60
ACTION_STOP = {
    "the", "an", "to", "of", "and", "or", "will", "is", "be", "for", "in", "on", "by", "that",
    "this", "it", "with", "as", "at", "owner", "not", "stated", "all", "from", "speaker",
}


def tail_lines(utterances, num_ctx, count=TAIL_LINES):
    budget = max(3000, num_ctx - RESERVE - 1500) * 3
    shown, used = [], 0
    for i in range(len(utterances) - 1, max(-1, len(utterances) - count - 1), -1):
        used += len(utterances[i]["text"]) + 12
        if shown and used > budget:
            break
        shown.append(i)
    return sorted(shown)


def action_lines(utterances, shown, labels=None):
    return "\n".join(
        f"{utterances[i]['line_id']} [{(labels or {}).get(utterances[i]['speaker'], utterances[i]['speaker'])}] "
        f"{utterances[i]['text']}" for i in shown)


def task_words(text):
    return {stem(w) for w in bullet_words(text) if len(w) > 1 and w not in ACTION_STOP}


def task_is_covered(task, ids, kept):
    words = task_words(task)
    if not words:
        return False
    nearby = []
    for other in kept:
        other_ids = set(LINE_ID.findall(other))
        if not other_ids or ids & other_ids:
            nearby.append(task_words(other))
    if any(len(words & other) / len(words) >= 0.6 for other in nearby):
        return True
    return len(words) >= 4 and len(words & set().union(*nearby)) / len(words) >= 0.75


def parse_items(answer):
    data = json.loads(answer)
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("the answer has no list of items")
    return items


def valid_items(items, utterances, shown):
    shown_ids = {utterances[i]["line_id"] for i in shown}
    text_by_id = {u["line_id"]: u["text"] for u in utterances}
    kept = []
    for item in items:
        if not isinstance(item, dict):
            continue
        task = " ".join(str(item.get("task") or "").split()).rstrip(".")
        raw = item.get("line_ids") or []
        ids = list(dict.fromkeys(LINE_ID.findall(" ".join(map(str, raw)) if isinstance(raw, list) else str(raw))))
        good = [i for i in ids if i in shown_ids]
        if not task or not good:
            continue
        if not any(ACTION_COMMIT.search(text_by_id[i]) for i in good):
            continue
        kept.append((task, good, item.get("owner")))
    return kept


def add_action_items(passage, report, request, num_ctx, temperature, seed, show_ids=True, speakers=None, labels=None):
    """The report with the tasks found in the last lines of the meeting added to its Action items."""
    utterances = passage["utterances"]
    shown = tail_lines(utterances, num_ctx)
    if not shown:
        return report
    if speakers is None:
        speakers = parse_speakers(request)
    listed = "" if "Speakers:" in (request or "") or not speakers else (
        " Speakers: " + ", ".join(f"{k} = {e}" for k, e in speakers.items()))
    messages = [
        {"role": "system", "content": ACTION_SYSTEM + ACTION_TAIL_NOTE},
        {"role": "user", "content": (
            f"Meeting lines of {passage['passage_id']}:\n\n{action_lines(utterances, shown, labels)}\n\n"
            f"Customer request (use it only for the speaker list): {request}{listed}"
        )},
    ]
    try:
        items = parse_items(ask_model(messages, num_ctx, temperature, seed, schema=ACTION_SCHEMA))
    except Exception:
        return report      # the report keeps the action items from the main call

    existing = []
    for block in split_sections(report):
        if block["name"] == "Action items":
            existing = [t for t in item_texts(block["body"]) if not is_not_stated(t)]
            break
    added = []
    for task, good, owner in valid_items(items, utterances, shown):
        if task_is_covered(task, set(good), existing + added):
            continue
        added.append(f"{task} (owner: {clean_owner(owner, speakers, labels)})"
                     + (f" [{', '.join(good)}]" if show_ids else ""))
    return add_to_section(report, "Action items", added) if added else report


# ----------------------------------------------------------------------------------------------------------------------
# Write the minutes of a meeting for the fixed template.
#
# One model call reads the meeting and returns the opening, the topics with who led each one, the actions and the
# closing, every bullet with the lines it comes from. Code then checks each bullet against those lines, checks who
# led each topic, fills the header and the attendee grid, and hands the rows to the Word builder.
# ----------------------------------------------------------------------------------------------------------------------

REACH = {"topic": 2, "action": 1, "edge": 3}   # lines either side of a cited line where a bullet's words may be found
WINDOW_SIZE = 120   # lines in one part of a meeting that does not fit one prompt
LEAD_NEAR = 3       # the lead has to speak within this many lines of a line the topic cites
SAME_TOPIC = 0.5    # word overlap of two titles that makes consecutive topics one
NO_LEAD = ("", "none", "n/a", "nobody", "no one", "unknown", "not stated", "unclear", "everyone", "the group")
NO_ACTIONS = "No action items were identified in the transcript."
SCHEMA_ERROR = re.compile(r"schema|grammar|format", re.IGNORECASE)   # Ollama refused the length limits in the schema
PERSON_DOES = re.compile(r"^((?:[A-Z][a-z]+ )*[A-Z][a-z]+) (?:to|will|presented|suggested|proposed|asked|reported|raised|noted|"
                         r"said|agreed|confirmed|volunteered|offered|explained)\b")   # 'Rose to send ...', 'Rose suggested ...'
FIRST_PERSON = re.compile(r"\bI(?:'ll| will| can| shall|'m going to| am going to)\b")
TITLES = {"dr", "prof", "professor", "mr", "mrs", "ms", "miss"}
GROUP_SUBJECT = re.compile(r"^(?:each|every|all|both|everyone|everybody|anyone|members?|the (?:members|group|team|department))\b", re.I)
LIVE_INTERVAL = 0.25  # seconds between two pictures of the live view
METHODS = ("agent", "chatbot")
SAME_TASK = 0.6     # share of a new action's words that one existing action already has


def ask_minutes(messages, num_ctx, temperature, seed, on_text=None):
    """One call for the minutes. With on_text the answer is read while the model writes it."""
    def ask(**kwargs):
        if on_text:
            return ask_model_stream(messages, num_ctx, temperature, seed, on_text=on_text, **kwargs)
        return ask_model(messages, num_ctx, temperature, seed, **kwargs)
    try:
        return ask(schema=schema())
    except Exception as exc:
        if not SCHEMA_ERROR.search(str(exc)):
            raise
        return ask(schema=schema(plain=True))


def parse_answer(answer):
    data = json.loads(answer)
    if not isinstance(data, dict):
        raise ValueError("the answer is not a JSON object")
    return {key: (data.get(key) if isinstance(data.get(key), list) else []) for key in
            ("opening", "topics", "actions", "closing")}


class Cleaner:
    """Checks what the model wrote against the lines of the meeting."""

    def __init__(self, utterances, speakers, labels, meeting_day=None):
        self.meeting_day = meeting_day
        self.utterances = utterances
        self.by_id = {u["line_id"]: u["text"] for u in utterances}
        self.index = {u["line_id"]: i for i, u in enumerate(utterances)}
        self.words = [stems(u["text"]) for u in utterances]
        self.common = common_words(self.words, utterances)
        self.speakers, self.labels = speakers or {}, labels or {}
        # every word of the meeting and every name of the people in it: a person named outside these was made up
        self.known = set(re.findall(r"[a-z]+", " ".join(u["text"] for u in utterances).lower()))
        for name in [speaker_name(entry) for entry in self.speakers.values()] + list(self.labels.values()):
            self.known |= set(re.findall(r"[a-z]+", name.lower()))

    def made_up_person(self, text):
        """'Rose to send the slides': the bullet starts with a person, and no word of that name is in the meeting."""
        found = PERSON_DOES.match(text)
        names = [w.lower() for w in found.group(1).split()] if found else []
        names = [w for w in names if w not in TITLES]
        return bool(names) and not any(w in self.known for w in names)

    def bullet(self, item, shown, need_commit=False, reach=REACH["topic"]):
        if not isinstance(item, dict):
            return None
        text = day_first(clean_text(item.get("text")))
        raw = item.get("line_ids") or []
        ids = list(dict.fromkeys(LINE_ID.findall(" ".join(map(str, raw)) if isinstance(raw, list) else str(raw))))
        good = [i for i in ids if i in shown]
        if not text or not good or self.made_up_person(text):
            return None
        near, around = set(), set()
        for i in good:
            at = self.index[i]
            for j in range(max(0, at - reach), min(len(self.words), at + reach + 1)):
                near |= self.words[j]
                around.add(j)
        text = fix_weekday_dates(text, self.meeting_day, " ".join(self.utterances[j]["text"] for j in sorted(around)))
        mine = stems(text) - self.common
        if mine and not mine & near:
            return None
        if need_commit and not any(ACTION_COMMIT.search(self.by_id[i]) for i in good):
            return None
        return {"text": text, "ids": good}

    def fix_owner(self, text, ids, owner):
        """'Grace Liu to put the deadlines in the calendar', when the lines it cites are Lena saying 'I'll put them in the
        calendar': the person who said 'I'll ...' in the cited lines is the owner. Only changed when that is clear: one person
        says 'I'll' in the lines, the named person is not mentioned or speaking in them. Returns (text, owner)."""
        found = PERSON_DOES.match(text)
        named = self.letter_of(found.group(1)) if found else None
        promised = {self.utterances[self.index[i]]["speaker"] for i in ids if FIRST_PERSON.search(self.by_id[i])}
        if named is None or len(promised) != 1:
            return text, owner
        (speaker,) = promised
        if speaker == named or speaker not in self.speakers:
            return text, owner
        cited = " ".join(self.by_id[i] for i in ids).lower()
        speaking = {self.utterances[self.index[i]]["speaker"] for i in ids}
        words = re.findall(r"[a-z]{3,}", self.display(named).lower())
        if named in speaking or any(re.search(rf"\b{w}\b", cited) for w in words):
            return text, owner
        shown = self.display(speaker)
        return shown + text[len(found.group(1)):], shown

    def letter_of(self, name):
        wanted = clean_text(re.split(r"[,(]", name)[0]).lower()
        if not wanted:
            return None
        spoken = {u["speaker"] for u in self.utterances}
        said = re.fullmatch(r"(?:speaker\s+)?([a-z])", wanted)
        if said and said.group(1).upper() in spoken:
            return said.group(1).upper()
        for letter, entry in self.speakers.items():
            full = speaker_name(entry).lower()
            options = {full, self.labels.get(letter, "").lower(), full.split()[0] if full.split() else ""}
            if wanted in options:
                return letter
        return None

    def display(self, letter):
        return speaker_name(self.speakers[letter]) if letter in self.speakers else f"Speaker {letter}"

    def lead(self, name, ids):
        name = clean_text(name)
        if name.lower() in NO_LEAD:
            return ""
        letter = self.letter_of(name)
        if letter is None:
            return ""
        near = [j for i in ids for j in range(max(0, self.index[i] - LEAD_NEAR),
                                              min(len(self.utterances), self.index[i] + LEAD_NEAR + 1))]
        if not any(self.utterances[j]["speaker"] == letter for j in near):
            return ""
        return self.display(letter)

    def owner_note(self, owner, text):
        """The text already starts with who does the task. If it does not name the owner, add the owner in brackets."""
        raw = clean_owner(owner, self.speakers, self.labels)
        if raw == "not stated":
            return text
        if GROUP_SUBJECT.match(text.strip()):
            return text
        letter = self.letter_of(raw) or self.letter_of(clean_text(owner))
        if letter is None:
            return text
        shown = self.display(letter)
        mentioned = re.findall(r"[A-Za-z]{3,}", shown.lower())
        if any(re.search(rf"\b{re.escape(w)}\b", text.lower()) for w in mentioned):
            return text
        return f"{text} ({shown})"

    def part(self, data, shown, first, last):
        """Clean one answer. first/last say whether the lines include the start / the end of the meeting."""
        edges = {}
        for key, allowed in (("opening", first), ("closing", last)):
            given = [i for i in data[key][:MAX_EDGE]]
            if allowed:
                edges[key] = [b for b in (self.bullet(i, shown, reach=REACH["edge"]) for i in given) if b]
            else:
                edges[key] = []
        topics = []
        for topic in data["topics"][:MAX_TOPICS]:
            listed = topic.get("bullets") if isinstance(topic, dict) else None
            if not isinstance(listed, list):
                continue
            bullets = [b for b in (self.bullet(i, shown) for i in listed[:MAX_BULLETS]) if b]
            title = clean_text(topic.get("title")).strip(" .:")[:80]
            if not title or not bullets:
                continue
            ids = [i for b in bullets for i in b["ids"]]
            topics.append({"title": title, "lead": self.lead(topic.get("lead"), ids), "bullets": bullets})
        actions = []
        for item in data["actions"][:MAX_ACTIONS]:
            kept = self.bullet(item, shown, need_commit=True, reach=REACH["action"])
            if kept:
                kept["text"], owner = self.fix_owner(kept["text"], kept["ids"], item.get("owner"))
                kept["text"] = self.owner_note(owner, kept["text"])
                actions.append(kept)
        return {"opening": edges["opening"], "topics": topics, "actions": actions, "closing": edges["closing"]}


def same_topic(first, second):
    a, b = stems(first), stems(second)
    return bool(a and b) and len(a & b) / len(a | b) >= SAME_TOPIC


def merge_parts(parts):
    """Join the cleaned parts: the opening from the first, the closing from the last, topics that run on are one."""
    merged = {"opening": parts[0]["opening"], "topics": [], "actions": [], "closing": parts[-1]["closing"]}
    for part in parts:
        for topic in part["topics"]:
            last = merged["topics"][-1] if merged["topics"] else None
            if last and same_topic(last["title"], topic["title"]):
                have = [b["text"] for b in last["bullets"]]
                for bullet in topic["bullets"]:
                    if not is_duplicate(bullet["text"], have, loose=True):
                        last["bullets"].append(bullet)
                        have.append(bullet["text"])
                last["lead"] = last["lead"] or topic["lead"]
            else:
                merged["topics"].append({**topic, "bullets": list(topic["bullets"])})
        for action in part["actions"]:
            texts = [a["text"] for a in merged["actions"]]
            if not is_duplicate(action["text"], texts, loose=True) and not task_is_covered(
                    action["text"], set(action["ids"]), [a["text"] + " [" + ", ".join(a["ids"]) + "]" for a in merged["actions"]]):
                merged["actions"].append(action)
    return merged


def write_part(passage, first, last, body, number, total, legend, num_ctx, temperature, seed, style, live, facts=""):
    """One model call that writes the minutes from the lines in `body`. Returns what the model wrote, as data."""
    messages = [
        {"role": "system", "content": SYSTEM + (STYLE if style else "") + window_note(number, total) + legend},
        {"role": "user", "content": f"Meeting lines {first} to {last} of {passage['passage_id']}:\n\n{body}\n\n{facts}"
                                    "Customer request: write the minutes of this meeting."
                                    + (f"\n{STYLE_REMINDER}" if style else "")},
    ]
    if live:
        live.part(number, total)
    answer = ask_minutes(messages, num_ctx, temperature, seed, on_text=live.text if live else None)
    try:
        data = parse_answer(answer)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"the model's answer for lines {first}-{last} could not be read ({exc})") from exc
    if live:
        live.finish(data)
    return data


def part_ranges(n_lines, num_ctx, method="chatbot"):
    """(start, end) of each part of the meeting: one part when it fits the prompt, else overlapping windows. An agent can be
    given fewer lines than a chatbot prompt holds, so its parts and its limit are a little smaller."""
    if method == "agent":
        fits, size = n_lines <= line_budget(num_ctx), max(WINDOW_FOLD, min(WINDOW_SIZE, line_budget(num_ctx) - WINDOW_FOLD))
    else:
        fits, size = not needs_parts(n_lines, num_ctx), WINDOW_SIZE
    return [(0, n_lines)] if fits else window_ranges(n_lines, size, WINDOW_OVERLAP)


def count_parts(n_lines, num_ctx, method="agent"):
    """In how many parts the meeting is read."""
    return len(part_ranges(n_lines, num_ctx, method))


def read_meeting(passage, labels, legend, num_ctx, temperature, seed, progress=None, style=True, live=None):
    """The chatbot way: the whole transcript is in the prompt. One model call when the meeting fits, else one call per part."""
    utterances = passage["utterances"]
    ranges = part_ranges(len(utterances), num_ctx, "chatbot")
    parts = []
    for number, (start, end) in enumerate(ranges, 1):
        body = "\n".join(line_text(u, labels) for u in utterances[start:end])
        first, last = utterances[start]["line_id"], utterances[end - 1]["line_id"]
        if progress:
            progress(number - 1, len(ranges), "Writing the minutes" if len(ranges) == 1 else
                     f"Reading part {number} of {len(ranges)} (lines {int(first[1:])}-{int(last[1:])})")
        data = write_part(passage, first, last, body, number, len(ranges), legend, num_ctx, temperature, seed, style, live)
        shown = {u["line_id"] for u in utterances[start:end]}
        parts.append({"data": data, "shown": shown, "first": number == 1, "last": number == len(ranges)})
    return parts


def read_meeting_with_tools(passage, labels, legend, info, num_ctx, temperature, seed, progress=None, style=True, live=None,
                            trace=None):
    """The agent way: the prompt holds the line count and the speakers, the model asks for lines with tools, and the minutes
    are written from the lines it was given. Same parts as read_meeting, so the checks after it are the same."""
    utterances = passage["utterances"]
    ranges = part_ranges(len(utterances), num_ctx, "agent")
    parts = []
    for number, (start, end) in enumerate(ranges, 1):
        toolbox, run, record = investigate(passage, start, end, number, len(ranges), labels, legend, info, num_ctx,
                                           temperature, seed, progress)
        if trace is not None:
            trace["parts"].append(record)
        if not toolbox.seen:
            raise ValueError("The agent did not read any line of the meeting: the model never asked for the lines. "
                             "Try again, or choose the chatbot method.")
        first, last = utterances[start]["line_id"], utterances[end - 1]["line_id"]
        if progress:
            progress(len(toolbox.seen), end - start, "Writing the minutes" if len(ranges) == 1 else
                     f"Writing part {number} of {len(ranges)}")
        notes = toolbox.notes()
        facts = AGENT_FACTS.format(facts="\n".join(f"- {n}" for n in notes)) if notes else ""
        data = write_part(passage, first, last, toolbox.evidence(), number, len(ranges), legend, num_ctx, temperature, seed,
                          style, live, facts)
        shown = {utterances[n - 1]["line_id"] for n in toolbox.seen}
        parts.append({"data": data, "shown": shown, "first": number == 1, "last": number == len(ranges)})
    return parts


def tail_actions(passage, actions, speakers, labels, num_ctx, temperature, seed):
    """The existing tail pass: the last lines of the meeting are read again for tasks that were handed out there."""
    lines = "\n".join(f"- {a['text']} [{', '.join(a['ids'])}]" for a in actions) or "- Not stated"
    report = add_action_items(
        passage, "### Action items\n" + lines, "Write the minutes of this meeting.", num_ctx, temperature, seed,
        show_ids=True, speakers=speakers, labels=labels)
    added = []
    for item in section_items(report, "Action items"):
        found = re.match(r"^(?P<task>.*?)\s*\(owner:\s*(?P<owner>.*?)\)\s*(?:\[(?P<ids>[^\]]*)\])?\s*$", item)
        if not found:
            continue
        ids = LINE_ID.findall(found.group("ids") or "")
        added.append({"text": clean_text(found.group("task")), "ids": ids, "owner": found.group("owner")})
    return added


def repeats_action(text, actions):
    """True when one existing action already says the same task: most of the new words are in it."""
    words = task_words(text)
    if not words:
        return False
    return any(is_duplicate(text, [a["text"]], loose=True) or len(words & task_words(a["text"])) / len(words) >= SAME_TASK
               for a in actions)


def people(attendance, speakers, utterances):
    if attendance and attendance.get("rows"):
        names = {"present": [], "excused": []}
        for row in attendance["rows"]:
            if row.get("status") in names:
                names[row["status"]].append(row["name"])
        return names["present"], names["excused"]
    letters = sorted({u["speaker"] for u in utterances})
    return [speaker_name(speakers[x]) if x in speakers else f"Speaker {x}" for x in letters], []


def minutes_frame(fields, attendance, speakers, utterances):
    """Everything in the minutes that does not come from the model: header, attendees, apologies."""
    attendees, apologies = people(attendance, speakers, utterances)
    iso = clean_text(fields.get("date_iso")) or clean_text((attendance or {}).get("date"))
    header = blank_header(title=fields.get("title"), chair_role=fields.get("chair_role"), chair=fields.get("chair"),
                          recorded_by=fields.get("recorded_by"), date_iso=iso, time=fields.get("time"), location=fields.get("location"))
    return {"header": header, "attendees": attendees, "apologies": apologies}


def day_of(iso):
    try:
        return date.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


def meeting_info(frame, speakers, utterances):
    """What the get_meeting_info tool tells the model: the header of the minutes, who attended, who spoke."""
    header = frame["header"]
    return {"date_iso": header.get("date_iso"), "time": header.get("time"), "location": header.get("location"),
            "chair": header.get("chair"), "attendees": frame["attendees"], "apologies": frame["apologies"],
            "speakers": [speaker_name(speakers[x]) if x in speakers else f"Speaker {x}"
                         for x in sorted({u["speaker"] for u in utterances})]}


def build_minutes(passage, fields=None, attendance=None, num_ctx=32768, temperature=0, seed=0, tail_pass=True,
                  progress=None, style=True, live=None, method="agent"):
    """Return {'passage_id': ..., 'minutes': ..., 'trace': ...}.
    method: 'agent' (the model reads the meeting with tools) or 'chatbot' (the baseline: the whole transcript is in the prompt,
    and the last lines are read again for tasks when tail_pass is on).
    live(preview) is called while the model writes, with the minutes as far as they are written (the model's raw text)."""
    if method not in METHODS:
        raise ValueError(f"method must be one of {', '.join(METHODS)}")
    fields = fields or {}
    utterances = passage["utterances"]
    speakers = speaker_entries(passage)
    labels = speaker_labels(speakers) if speakers else {}
    legend = speaker_legend(speakers, labels)
    frame = minutes_frame(fields, attendance, speakers, utterances)

    view = Live(live, frame, LIVE_INTERVAL) if live else None
    trace = {"method": method, "parts": []}
    if method == "agent":
        parts = read_meeting_with_tools(passage, labels, legend, meeting_info(frame, speakers, utterances), num_ctx,
                                        temperature, seed, progress, style, view, trace)
    else:
        parts = read_meeting(passage, labels, legend, num_ctx, temperature, seed, progress, style, view)
    cleaner = Cleaner(utterances, speakers, labels, day_of(frame["header"].get("date_iso")))
    merged = merge_parts([cleaner.part(p["data"], p["shown"], p["first"], p["last"]) for p in parts])

    if tail_pass and method == "chatbot":      # the agent finds the tasks itself, with find_commitments
        if progress:
            progress(0, 1, "Reading the last lines again for tasks")
        for action in tail_actions(passage, merged["actions"], speakers, labels, num_ctx, temperature, seed):
            if repeats_action(action["text"], merged["actions"]):
                continue
            kept = cleaner.bullet({"text": action["text"], "line_ids": action["ids"]}, set(cleaner.index), need_commit=False, reach=REACH["action"])
            if kept:
                kept["text"] = cleaner.owner_note(action["owner"], kept["text"])
                merged["actions"].append(kept)

    rows = [{"title": OPENING_TITLE, "lead": "", "bullets": merged["opening"]}]
    rows += [{"title": t["title"], "lead": t["lead"], "bullets": t["bullets"]} for t in merged["topics"]]
    rows += [{"title": ACTIONS_TITLE, "lead": "", "bullets": merged["actions"] or [{"text": NO_ACTIONS, "ids": []}]},
             {"title": CLOSING_TITLE, "lead": "", "bullets": merged["closing"]}]
    for row in rows:
        row["bullets"] = [b["text"] for b in row["bullets"]]
    return {"passage_id": passage["passage_id"], "minutes": dict(frame, rows=rows), "trace": trace}
