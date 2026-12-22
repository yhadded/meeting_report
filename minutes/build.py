"""Investigate a meeting with the agent, write evidence-based minutes, and check the result."""
import json
import re
import time
from datetime import date
from functools import partial

from minutes.document import (
    ACTIONS_TITLE,
    CLOSING_TITLE,
    OPENING_TITLE,
    Live,
    blank_header,
    clean_text,
)
from model.agent import investigate, line_budget
from model.llm import ask_model, ask_model_stream
from model.prompts import (
    ACTION_SYSTEM,
    AGENT_FACTS,
    MAX_ACTIONS,
    MAX_BULLETS,
    MAX_EDGE,
    MAX_TOPICS,
    STYLE,
    STYLE_REMINDER,
    SYSTEM,
    action_schema,
    schema,
    window_note,
)
from tools.text import (
    ACTION_COMMIT,
    clean_owner,
    common_words,
    day_first,
    drop_unsaid_deadline,
    fix_weekday_dates,
    is_duplicate,
    stems,
)
from tools.transcript import (
    LINE_ID,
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
# Write the minutes of a meeting for the fixed template.
#
# The agent gathers transcript evidence first. The shared writer then returns the opening, topics, actions and closing,
# with line IDs for every bullet. Code checks the bullets, checks topic leads, fills the header and attendee grid, and
# hands the rows to the Word builder.
# ----------------------------------------------------------------------------------------------------------------------

REACH = {"topic": 2, "action": 1, "edge": 3}   # lines either side of a cited line where a bullet's words may be found
WINDOW_SIZE = 120   # lines in one part of a meeting that does not fit one prompt
TASK_BEFORE, TASK_AFTER = 2, 3   # lines around a task line that the action writer also sees
ACTION_BATCH = 6    # task lines one action call gets: with all of them at once a small model loses some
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


def ask_minutes(messages, num_ctx, temperature, seed, on_text=None, shape=schema):
    """One call for the minutes. With on_text the answer is read while the model writes it."""
    def ask(**kwargs):
        if on_text:
            return ask_model_stream(messages, num_ctx, temperature, seed, on_text=on_text, **kwargs)
        return ask_model(messages, num_ctx, temperature, seed, **kwargs)
    try:
        return ask(schema=shape())
    except Exception as exc:
        if not SCHEMA_ERROR.search(str(exc)):
            raise
        return ask(schema=shape(plain=True))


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
        if need_commit:
            if not any(ACTION_COMMIT.search(self.by_id[i]) for i in good):
                return None
            text = drop_unsaid_deadline(text, " ".join(self.utterances[j]["text"] for j in sorted(around)))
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


def topics_can_merge(first, second):
    """Do not merge similarly titled agenda items led by different speakers (notably presentations)."""
    first_lead, second_lead = clean_text(first.get("lead")), clean_text(second.get("lead"))
    if first_lead and second_lead and first_lead.casefold() != second_lead.casefold():
        return False
    return same_topic(first.get("title", ""), second.get("title", ""))


def merge_parts(parts):
    """Join the cleaned parts: the opening from the first, the closing from the last, topics that run on are one."""
    merged = {"opening": parts[0]["opening"], "topics": [], "actions": [], "closing": parts[-1]["closing"]}
    for part in parts:
        for topic in part["topics"]:
            last = merged["topics"][-1] if merged["topics"] else None
            if last and topics_can_merge(last, topic):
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
            # Only collapse genuinely similar action wording. Broad word overlap can erase
            # distinct deliverables such as "upload minutes" and "upload own work".
            if not is_duplicate(action["text"], texts, loose=True):
                merged["actions"].append(action)
    return merged


def write_part(passage, first, last, body, number, total, legend, num_ctx, temperature, seed, live, facts="",
               actions=None):
    """One model call that writes the minutes from the lines in `body`. Returns what the model wrote, as data. With `actions`
    (a list: they have their own calls) this call writes everything else."""
    messages = [
        {"role": "system", "content": SYSTEM + STYLE + window_note(number, total) + legend},
        {"role": "user", "content": f"Meeting lines {first} to {last} of {passage['passage_id']}:\n\n{body}\n\n{facts}"
                                    "Customer request: write the minutes of this meeting."
                                    + f"\n{STYLE_REMINDER}"
                                    + ("" if actions is None else " The actions are written separately: leave them out.")},
    ]
    if live:
        live.part(number, total)
    shape = schema if actions is None else partial(schema, actions=False)
    answer = ask_minutes(messages, num_ctx, temperature, seed, on_text=live.text if live else None, shape=shape)
    try:
        data = parse_answer(answer)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"the model's answer for lines {first}-{last} could not be read ({exc})") from exc
    if actions is not None:
        data["actions"] = actions
    if live:
        live.finish(data)
    return data


def action_batches(tasks):
    """The task lines in order, in groups of at most ACTION_BATCH. Lines that are next to each other stay together."""
    runs = []
    for n in sorted(tasks):
        if runs and n - runs[-1][-1] <= TASK_AFTER:
            runs[-1].append(n)
        else:
            runs.append([n])
    batches = []
    for run in runs:
        for at in range(0, len(run), ACTION_BATCH):
            piece = run[at:at + ACTION_BATCH]
            if batches and len(batches[-1]) + len(piece) <= ACTION_BATCH:
                batches[-1] += piece
            else:
                batches.append(list(piece))
    return batches


def write_actions(toolbox, legend, num_ctx, temperature, seed, facts="", live=None):
    """Short model calls that write the actions from the task lines alone, a few task lines at a time. None if there are no
    task lines or no answer can be read. live shows the actions while they are written."""
    actions, seen, read = [], set(), False
    for batch in action_batches(toolbox.tasks):
        near = {n + step for n in batch for step in range(-TASK_BEFORE, TASK_AFTER + 1)}
        out, previous = [], None
        for n in sorted(near & toolbox.seen):
            if previous is not None and n != previous + 1:
                out.append("...")
            out.append(toolbox.lines_text([n]))
            previous = n
        messages = [{"role": "system", "content": ACTION_SYSTEM + legend},
                    {"role": "user", "content": "\n".join(out) + f"\n\n{facts}Customer request: list the action items."}]
        on_text = partial(live.action_text, list(actions)) if live else None
        try:
            answer = ask_minutes(messages, num_ctx, temperature, seed, on_text=on_text, shape=action_schema)
            found = json.loads(answer).get("actions")
        except (ValueError, TypeError, AttributeError):
            continue
        if not isinstance(found, list):
            continue
        read = True
        for item in found:
            words = clean_text(item.get("text")).casefold() if isinstance(item, dict) else ""
            if words and words not in seen:     # a model that repeats itself says each action once here
                seen.add(words)
                actions.append(item)
        if live:
            live.actions(actions)
    return actions if read else None


def part_ranges(n_lines, num_ctx):
    """Return overlapping transcript windows sized for the agent's tool-call context."""
    fits = n_lines <= line_budget(num_ctx)
    size = max(WINDOW_FOLD, min(WINDOW_SIZE, line_budget(num_ctx) - WINDOW_FOLD))
    return [(0, n_lines)] if fits else window_ranges(n_lines, size, WINDOW_OVERLAP)


def count_parts(n_lines, num_ctx):
    """How many agent investigation parts are needed for this meeting."""
    return len(part_ranges(n_lines, num_ctx))


def read_meeting_with_tools(passage, labels, legend, info, num_ctx, temperature, seed, progress=None, live=None,
                            trace=None):
    """The agent investigates the transcript with tools, then the shared writer writes minutes from its evidence."""
    utterances = passage["utterances"]
    ranges = part_ranges(len(utterances), num_ctx)
    parts = []
    for number, (start, end) in enumerate(ranges, 1):
        toolbox, run, record = investigate(passage, start, end, number, len(ranges), labels, legend, info, num_ctx,
                                           temperature, seed, progress)
        if not toolbox.seen:
            raise ValueError("The agent did not read any transcript lines. Check that the model supports tool calling in your Ollama version, then try again.")
        first, last = utterances[start]["line_id"], utterances[end - 1]["line_id"]
        if progress:
            progress(len(toolbox.seen), end - start, "Writing the minutes" if len(ranges) == 1 else
                     f"Writing part {number} of {len(ranges)}")
        notes = toolbox.notes()
        facts = AGENT_FACTS.format(facts="\n".join(f"- {n}" for n in notes)) if notes else ""
        writer_started = time.monotonic()
        # the minutes first, so the live view starts at once. Actions that have task lines are written after, in their
        # own calls, and the long call does not write them.
        write = partial(write_part, passage, first, last, toolbox.evidence(), number, len(ranges), legend, num_ctx,
                        temperature, seed, facts=facts)
        data = write(live=live, actions=[] if toolbox.tasks else None)
        if toolbox.tasks:
            if progress:
                progress(len(toolbox.seen), end - start, "Writing the action items")
            actions = write_actions(toolbox, legend, num_ctx, temperature, seed, facts, live)
            if actions is None:     # none could be read: ask once more for the minutes with their actions
                actions = write(live=None)["actions"]
            data["actions"] = actions
            if live:
                live.actions(actions)
        record["writer_seconds"] = round(time.monotonic() - writer_started, 1)
        record["total_seconds"] = round(record["seconds"] + record["writer_seconds"], 1)
        if trace is not None:
            trace["parts"].append(record)
        shown = {utterances[n - 1]["line_id"] for n in toolbox.seen}
        parts.append({"data": data, "shown": shown, "first": number == 1, "last": number == len(ranges)})
    return parts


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


def build_minutes(passage, fields=None, attendance=None, num_ctx=32768, temperature=0, seed=0,
                  progress=None, live=None):
    """Return the agent-generated minutes, evidence trace and editable document data.
    The agent investigates the transcript with tools; the shared writer and evidence checks produce the minutes.
    live(preview) is called while the model writes, with the minutes as far as they are written."""
    fields = fields or {}
    utterances = passage["utterances"]
    speakers = speaker_entries(passage)
    labels = speaker_labels(speakers) if speakers else {}
    legend = speaker_legend(speakers, labels)
    frame = minutes_frame(fields, attendance, speakers, utterances)

    view = Live(live, frame, LIVE_INTERVAL) if live else None
    trace = {"method": "agent", "parts": []}
    parts = read_meeting_with_tools(passage, labels, legend, meeting_info(frame, speakers, utterances), num_ctx,
                                    temperature, seed, progress, view, trace)
    cleaner = Cleaner(utterances, speakers, labels, day_of(frame["header"].get("date_iso")))
    merged = merge_parts([cleaner.part(p["data"], p["shown"], p["first"], p["last"]) for p in parts])

    rows = [{"title": OPENING_TITLE, "lead": "", "bullets": merged["opening"]}]
    rows += [{"title": t["title"], "lead": t["lead"], "bullets": t["bullets"]} for t in merged["topics"]]
    rows += [{"title": ACTIONS_TITLE, "lead": "", "bullets": merged["actions"] or [{"text": NO_ACTIONS, "ids": []}]},
             {"title": CLOSING_TITLE, "lead": "", "bullets": merged["closing"]}]
    # each bullet with the lines it came from, for evaluate.py
    cited = [{"action": row["title"] == ACTIONS_TITLE, "text": b["text"], "ids": b["ids"]}
             for row in rows for b in row["bullets"] if b["ids"]]
    for row in rows:
        row["bullets"] = [b["text"] for b in row["bullets"]]
    return {"passage_id": passage["passage_id"], "minutes": dict(frame, rows=rows), "trace": trace, "cited": cited}
