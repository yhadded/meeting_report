"""Write the minutes of a meeting for the fixed template.

One model call reads the meeting and returns the opening, the topics with who led each one, the actions and the
closing, every bullet with the lines it comes from. Code then checks each bullet against those lines, checks who
led each topic, fills the header and the attendee grid, and hands the rows to the Word builder.
"""
import json
import re
import time
from collections import Counter
from datetime import datetime

from config import MODEL, OUTPUT_DIR, TRACE_DIR
from meeting.attendance import speaker_name
from meeting.passages import LINE_ID, line_text
from meeting.speakers import speaker_entries, speaker_labels, speaker_legend
from meeting.tools import MeetingTools
from minutes.template import (
    ACTIONS_TITLE, CLOSING_TITLE, OPENING_TITLE, blank_header, clean_text,
)
from minutes.dates import day_first, weekday_date_mismatches
from minutes.live import Live
from model.ask import RESERVE, ask_model, ask_model_stream, needs_parts, tag
from passes.action_items import ACTION_COMMIT, _task_words, add_action_items, task_is_covered
from passes.uncertain import _common, _stems
from passes.windows import window_ranges
from report.merge import is_duplicate
from report.owners import clean_owner
from report.sections import section_items
from scoring.new_words import new_words


MAX_TOPICS = 12     # topics one call may return
MAX_BULLETS = 4     # bullets under one topic
MAX_ACTIONS = 12
MAX_EDGE = 2        # bullets for the opening and for the closing
REACH = {"topic": 2, "action": 1, "edge": 3}   # lines either side of a cited line where a bullet's words may be found
WINDOW_SIZE = 120   # lines in one part of a meeting that does not fit one prompt
WINDOW_OVERLAP = 10
LEAD_NEAR = 3       # the lead has to speak within this many lines of a line the topic cites
SAME_TOPIC = 0.5    # word overlap of two titles that makes consecutive topics one
NO_LEAD = ("", "none", "n/a", "nobody", "no one", "unknown", "not stated", "unclear", "everyone", "the group")
NO_ACTIONS = "No action items were identified in the transcript."
SCHEMA_ERROR = re.compile(r"schema|grammar|format", re.IGNORECASE)   # Ollama refused the length limits in the schema
GROUP_SUBJECT = re.compile(r"^(?:each|every|all|both|everyone|everybody|anyone|members?|the (?:members|group|team|department))\b", re.I)
LIVE_INTERVAL = 0.25  # seconds between two pictures of the live view
SAME_TASK = 0.6     # share of a new action's words that one existing action already has

SYSTEM = (
    "You are Meeting Notes Helper. You write the minutes of a meeting, as a careful minute-taker would. You know the "
    "meeting only from the lines in the customer's message. Each line starts with its ID and the speaker. "
    "Write these parts. opening: how the meeting started (called to order, welcome, purpose or agenda), at most 2 "
    "bullets, an empty list if the lines show nothing of it. topics: the subjects discussed, in the order they came up. "
    "Talk about the same subject that follows on is one topic. Give each topic a short title of 2 to 6 words, like "
    f"'Remote control budget', and 1 to {MAX_BULLETS} bullets; at most {MAX_TOPICS} topics. actions: what a speaker "
    "takes on or is given to do after the meeting. One bullet per task, starting with who does it, like 'Rose to send "
    "the slides by Friday'. An idea that nobody takes on is not an action. An empty list if there are none. closing: "
    "how the meeting ended (thanks, next meeting, adjourned), at most 2 bullets, an empty list if the lines show "
    "nothing of it. "
    "A bullet is formal and neutral, in the third person and the past tense, one or two sentences of at most 35 words "
    "that say what was presented, discussed, agreed or decided, like 'The group agreed to ...', 'Rose presented ...' "
    "or 'It was noted that ...'. Do not quote the speakers and do not write in the first person. A wish or an "
    "opinion is reported as one ('Rose suggested ...'), never as a decision. "
    "lead: for each topic, the speaker who introduced or presented it, written as the name that starts their lines. "
    "Leave it empty when nobody led the topic or you cannot tell. "
    "line_ids: for each bullet the IDs of 1 to 4 lines it comes from. "
    "Never invent names, numbers, dates or decisions. Write only what the lines show."
)


STYLE = (" Write the bullets of the opening, the topics and the closing in the past tense, also for deadlines and plans, "
         "like 'The deadline was set for 15 January' or 'The sign-up sheet was to open on 20 December'. Write dates day first "
         "without ordinal endings, like '15 January', never 'January 15th'. Actions keep the form 'Rose to send the slides "
         "by Friday'.")
STYLE_REMINDER = ("Reminder: past tense for every bullet except the actions, dates like '15 January', and only what the "
                  "lines show.")


def window_note(number, total):
    if total <= 1:
        return ""
    return (f" These lines are part {number} of {total} of the meeting. Write opening only if they include the start "
            f"of the meeting and closing only if they include its end.")


def _bullet_schema(plain, owner=False):
    ids = {"type": "array", "items": {"type": "string"}} if plain else {
        "type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 4}
    props = {"text": {"type": "string"} if plain else {"type": "string", "maxLength": 320}, "line_ids": ids}
    if owner:
        props["owner"] = {"type": "string"}
    return {"type": "object", "properties": props, "required": ["text", "line_ids"] + (["owner"] if owner else [])}


def _list(item, cap, plain):
    return {"type": "array", "items": item} if plain else {"type": "array", "items": item, "maxItems": cap}


def schema(plain=False):
    topic = {"type": "object", "properties": {
        "title": {"type": "string"} if plain else {"type": "string", "maxLength": 80},
        "lead": {"type": "string"},
        "bullets": _list(_bullet_schema(plain), MAX_BULLETS, plain)},
        "required": ["title", "lead", "bullets"]}
    return {"type": "object", "properties": {
        "opening": _list(_bullet_schema(plain), MAX_EDGE, plain),
        "topics": _list(topic, MAX_TOPICS, plain),
        "actions": _list(_bullet_schema(plain, owner=True), MAX_ACTIONS, plain),
        "closing": _list(_bullet_schema(plain), MAX_EDGE, plain)},
        "required": ["opening", "topics", "actions", "closing"]}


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

    def __init__(self, utterances, speakers, labels):
        self.utterances = utterances
        self.by_id = {u["line_id"]: u["text"] for u in utterances}
        self.index = {u["line_id"]: i for i, u in enumerate(utterances)}
        self.words = [_stems(u["text"]) for u in utterances]
        self.common = _common(self.words, utterances)
        self.speakers, self.labels = speakers or {}, labels or {}
        self.counts = Counter()

    def bullet(self, item, shown, need_commit=False, reach=REACH["topic"]):
        if not isinstance(item, dict):
            self.counts["dropped"] += 1
            return None
        text = day_first(clean_text(item.get("text")))
        raw = item.get("line_ids") or []
        ids = list(dict.fromkeys(LINE_ID.findall(" ".join(map(str, raw)) if isinstance(raw, list) else str(raw))))
        good = [i for i in ids if i in shown]
        self.counts["ids_removed"] += len(ids) - len(good)
        if not text or not good:
            self.counts["dropped"] += 1
            return None
        near = set()
        for i in good:
            at = self.index[i]
            for j in range(max(0, at - reach), min(len(self.words), at + reach + 1)):
                near |= self.words[j]
        mine = _stems(text) - self.common
        if mine and not mine & near:
            self.counts["no_shared_word"] += 1
            return None
        if need_commit and not any(ACTION_COMMIT.search(self.by_id[i]) for i in good):
            self.counts["no_commitment"] += 1
            return None
        return {"text": text, "ids": good}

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
            self.counts["lead_unknown"] += 1
            return ""
        near = [j for i in ids for j in range(max(0, self.index[i] - LEAD_NEAR),
                                              min(len(self.utterances), self.index[i] + LEAD_NEAR + 1))]
        if not any(self.utterances[j]["speaker"] == letter for j in near):
            self.counts["lead_not_speaking"] += 1
            return ""
        return self.display(letter)

    def owner_note(self, owner, text):
        """The text already starts with who does the task. If it does not name the owner, add the owner in brackets."""
        raw = clean_owner(owner, self.speakers, self.labels)
        if raw == "not stated":
            return text
        if GROUP_SUBJECT.match(text.strip()):
            self.counts["group_task"] += 1
            return text
        letter = self.letter_of(raw) or self.letter_of(clean_text(owner))
        if letter is None:
            self.counts["owner_unknown"] += 1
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
                self.counts["edge_outside"] += len(given)
        topics = []
        for topic in data["topics"][:MAX_TOPICS]:
            listed = topic.get("bullets") if isinstance(topic, dict) else None
            if not isinstance(listed, list):
                self.counts["dropped"] += 1
                continue
            bullets = [b for b in (self.bullet(i, shown) for i in listed[:MAX_BULLETS]) if b]
            title = clean_text(topic.get("title")).strip(" .:")[:80]
            if not title or not bullets:
                self.counts["dropped"] += 1
                continue
            ids = [i for b in bullets for i in b["ids"]]
            topics.append({"title": title, "lead": self.lead(topic.get("lead"), ids), "bullets": bullets})
        actions = []
        for item in data["actions"][:MAX_ACTIONS]:
            kept = self.bullet(item, shown, need_commit=True, reach=REACH["action"])
            if kept:
                kept["text"] = self.owner_note(item.get("owner"), kept["text"])
                actions.append(kept)
        return {"opening": edges["opening"], "topics": topics, "actions": actions, "closing": edges["closing"]}


def same_topic(first, second):
    a, b = _stems(first), _stems(second)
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


def read_meeting(tools, labels, legend, num_ctx, temperature, seed, progress=None, style=True, live=None):
    """One model call when the meeting fits the prompt, else one call per part."""
    utterances = tools.utterances
    parts, turns, info = [], [], {"windows": []}
    if not needs_parts(len(utterances), num_ctx):
        info["mode"] = "one_call"
        ranges = [(0, len(utterances), "\n".join(line_text(u, labels) for u in utterances))]
    else:
        info["mode"] = "windows"
        ranges = [(a, b, "\n".join(line_text(u, labels) for u in utterances[a:b]))
                  for a, b in window_ranges(len(utterances), WINDOW_SIZE, WINDOW_OVERLAP)]
    for number, (start, end, body) in enumerate(ranges, 1):
        first, last = utterances[start]["line_id"], utterances[end - 1]["line_id"]
        if progress:
            progress(number - 1, len(ranges), "Writing the minutes" if len(ranges) == 1 else
                     f"Reading part {number} of {len(ranges)} (lines {int(first[1:])}-{int(last[1:])})")
        messages = [
            {"role": "system", "content": SYSTEM + (STYLE if style else "") + window_note(number, len(ranges)) + legend},
            {"role": "user", "content": f"Meeting lines {first} to {last} of {tools.passage_id}:\n\n{body}\n\n"
                                        "Customer request: write the minutes of this meeting."
                                        + (f"\n{STYLE_REMINDER}" if style else "")},
        ]
        if live:
            live.part(number, len(ranges))
        answer, answer_turns, retries = ask_minutes(messages, num_ctx, temperature, seed, on_text=live.text if live else None)
        turns += tag(answer_turns, "minutes" if len(ranges) == 1 else f"minutes part {number}")
        try:
            data = parse_answer(answer)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"the model's answer for lines {first}-{last} could not be read ({exc})") from exc
        if live:
            live.finish(data)
        shown = {u["line_id"] for u in utterances[start:end]}
        parts.append({"data": data, "shown": shown, "first": number == 1, "last": number == len(ranges)})
        info["windows"].append({"part": number, "first": first, "last": last, "empty_retries": retries,
                                "prompt_tokens": answer_turns[-1].get("prompt_tokens")})
    return parts, turns, info


def tail_actions(tools, actions, speakers, labels, num_ctx, temperature, seed):
    """The existing tail pass: the last lines of the meeting are read again for tasks that were handed out there."""
    lines = "\n".join(f"- {a['text']} [{', '.join(a['ids'])}]" for a in actions) or "- Not stated"
    report, info, turns, flags = add_action_items(
        tools, "### Action items\n" + lines, "Write the minutes of this meeting.", num_ctx, temperature, seed,
        show_ids=True, speakers=speakers, labels=labels)
    added = []
    for item in section_items(report, "Action items"):
        found = re.match(r"^(?P<task>.*?)\s*\(owner:\s*(?P<owner>.*?)\)\s*(?:\[(?P<ids>[^\]]*)\])?\s*$", item)
        if not found:
            continue
        ids = LINE_ID.findall(found.group("ids") or "")
        added.append({"text": clean_text(found.group("task")), "ids": ids, "owner": found.group("owner")})
    return added, info, tag(turns, "tail pass"), flags


def repeats_action(text, actions):
    """True when one existing action already says the same task: most of the new words are in it."""
    words = _task_words(text)
    if not words:
        return False
    return any(is_duplicate(text, [a["text"]], loose=True) or len(words & _task_words(a["text"])) / len(words) >= SAME_TASK
               for a in actions)


def people(attendance, speakers, utterances):
    if attendance and attendance.get("rows"):
        names = {"present": [], "excused": []}
        for row in attendance["rows"]:
            if row.get("status") in names:
                names[row["status"]].append(row["name"])
        return names["present"], names["excused"], "the calendar file"
    letters = sorted({u["speaker"] for u in utterances})
    return [speaker_name(speakers[x]) if x in speakers else f"Speaker {x}" for x in letters], [], "the speakers in the transcript"


def minutes_frame(fields, attendance, speakers, utterances):
    """Everything in the minutes that does not come from the model: header, attendees, apologies."""
    attendees, apologies, people_from = people(attendance, speakers, utterances)
    iso = clean_text(fields.get("date_iso")) or clean_text((attendance or {}).get("date"))
    header = blank_header(title=fields.get("title") or "", chair=fields.get("chair"), recorded_by=fields.get("recorded_by"),
                          date_iso=iso, time=fields.get("time"), location=fields.get("location"))
    if not header["title"]:
        header["title"] = blank_header()["title"]
    frame = {"header": header, "attendees": attendees, "apologies": apologies}
    return frame, people_from


def minutes_text(minutes):
    """The words the model wrote, for the new-names-and-numbers check: the fixed row titles are the template's own."""
    fixed = {OPENING_TITLE, ACTIONS_TITLE, CLOSING_TITLE}
    return "\n".join((f"### {row['title']}\n" if row["title"] not in fixed else "### Section\n")
                      + "\n".join(f"- {b}" for b in row["bullets"]) for row in minutes["rows"])


def build_minutes(passage_id, fields=None, attendance=None, num_ctx=32768, temperature=0, seed=0, tail_pass=True,
                  progress=None, style=True, live=None):
    """Return {'minutes': ..., 'flags': [...], 'info': {...}, 'turns': [...], 'seconds': {...}}.
    live(preview) is called while the model writes, with the minutes as far as they are written (the model's raw text)."""
    clock, seconds = time.perf_counter(), {}
    fields = fields or {}
    tools = MeetingTools(passage_id)
    utterances = tools.utterances
    speakers = speaker_entries(passage_id)
    labels = speaker_labels(speakers) if speakers else {}
    legend = speaker_legend(speakers, labels)
    flags, info, turns = [], {}, []
    frame, people_from = minutes_frame(fields, attendance, speakers, utterances)

    started = time.perf_counter()
    parts, read_turns, read_info = read_meeting(tools, labels, legend, num_ctx, temperature, seed, progress, style,
                                                Live(live, frame, LIVE_INTERVAL) if live else None)
    turns += read_turns
    info.update(read_info)
    seconds["minutes"] = round(time.perf_counter() - started, 1)
    flags.append("info: " + ("the whole meeting was read in one call" if read_info["mode"] == "one_call"
                             else f"the meeting was read in {len(parts)} parts of up to {WINDOW_SIZE} lines"))

    cleaner = Cleaner(utterances, speakers, labels)
    repeats = []
    merged = merge_parts([cleaner.part(p["data"], p["shown"], p["first"], p["last"]) for p in parts])

    if tail_pass:
        started = time.perf_counter()
        if progress:
            progress(0, 1, "Reading the last lines again for tasks")
        added, tail_info, tail_turns, tail_flags = tail_actions(tools, merged["actions"], speakers, labels, num_ctx, temperature, seed)
        for action in added:
            if repeats_action(action["text"], merged["actions"]):
                cleaner.counts["tail_repeat"] += 1
                repeats.append(action["text"])
                continue
            kept = cleaner.bullet({"text": action["text"], "line_ids": action["ids"]}, set(cleaner.index), need_commit=False, reach=REACH["action"])
            if kept:
                kept["text"] = cleaner.owner_note(action["owner"], kept["text"])
                merged["actions"].append(kept)
        turns += tail_turns
        flags += tail_flags
        info["tail_pass"] = tail_info
        seconds["tail_pass"] = round(time.perf_counter() - started, 1)

    rows = [{"title": OPENING_TITLE, "lead": "", "bullets": merged["opening"]}]
    rows += [{"title": t["title"], "lead": t["lead"], "bullets": t["bullets"]} for t in merged["topics"]]
    action_bullets = merged["actions"]

    rows += [{"title": ACTIONS_TITLE, "lead": "", "bullets": action_bullets or [{"text": NO_ACTIONS, "ids": []}]},
             {"title": CLOSING_TITLE, "lead": "", "bullets": merged["closing"]}]
    mixed = weekday_date_mismatches([(b["text"], [cleaner.by_id[i] for i in b["ids"] if i in cleaner.by_id])
                                     for row in rows for b in row["bullets"]])
    for row in rows:
        row["lines"] = sorted({i for b in row["bullets"] for i in b["ids"]})
        row["bullets"] = [b["text"] for b in row["bullets"]]

    header = frame["header"]
    minutes = dict(frame, rows=rows)

    c = cleaner.counts
    if c["dropped"] or c["no_shared_word"] or c["no_commitment"]:
        flags.append(f"info: bullets left out: {c['dropped']} without a valid cited line, {c['no_shared_word']} sharing no word "
                     f"with the lines they cite, {c['no_commitment']} actions where no cited line has a phrase like 'I'll' or 'you will'")
    if c["tail_repeat"]:
        flags.append(f"info: tail pass: {c['tail_repeat']} item(s) left out because an action already in the minutes says the "
                     f"same task: " + "; ".join(repeats))
    if c["owner_unknown"]:
        flags.append(f"info: {c['owner_unknown']} action owner(s) not written after the task because they are not a speaker")
    if c["lead_unknown"] or c["lead_not_speaking"]:
        flags.append(f"info: {c['lead_unknown'] + c['lead_not_speaking']} lead(s) left empty: {c['lead_unknown']} not a speaker, "
                     f"{c['lead_not_speaking']} not speaking near the topic's lines")
    if c["edge_outside"]:
        flags.append(f"info: {c['edge_outside']} opening or closing bullet(s) ignored because their part is not the start or the end")
    unseen = new_words(minutes_text(minutes), utterances, speakers)
    if unseen["names"]:
        flags.append("names in the minutes that the meeting never says: " + ", ".join(unseen["names"]))
    if unseen["numbers"]:
        flags.append("numbers in the minutes that the meeting never says: " + ", ".join(unseen["numbers"]))
    if mixed:
        flags.append("a weekday and a date put together that no single cited line says together: " + "; ".join(mixed))
    empty_header = [k for k, v in (("Chair", header["chair"]), ("Minutes recorded by", header["recorded_by"]),
                                   ("Date", header["date_iso"]), ("Time", header["time"]), ("Location", header["location"])) if not v]
    if empty_header:
        flags.append("info: left empty because the meeting does not give them: " + ", ".join(empty_header))
    info["people_from"] = people_from
    info["speakers_from"] = "data/speakers.json or the upload" if speakers else "none (speaker letters)"
    seconds["total"] = round(time.perf_counter() - clock, 1)
    return {"kind": "minutes", "passage_id": passage_id, "model": MODEL, "num_ctx": num_ctx, "created": datetime.now().isoformat(timespec="seconds"),
            "settings": {"tail_pass": bool(tail_pass), "style": bool(style)},
            "minutes": minutes, "flags": flags, "info": info, "turns": turns, "seconds": seconds,
            "reserve": RESERVE}


def _free_path(directory, stem, suffix):
    directory.mkdir(exist_ok=True)
    for attempt in range(100):
        path = directory / f"{stem}{'' if attempt == 0 else f'-{attempt}'}{suffix}"
        if not path.exists():
            return path
    raise OSError(f"no free file name for {stem} in {directory}")


def save_minutes(result):
    """Write the Word file to outputs/ and the run record to traces/. Returns both paths."""
    from minutes.docx_export import build_minutes_docx
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    docx_path = _free_path(OUTPUT_DIR, f"minutes_{result['passage_id']}_{stamp}", ".docx")
    build_minutes_docx(result["minutes"], docx_path)
    trace_path = _free_path(TRACE_DIR, f"minutes_{stamp}", ".json")
    with open(trace_path, "w", encoding="utf-8") as f:
        json.dump(dict(result, docx=str(docx_path)), f, ensure_ascii=False, indent=1)
    return docx_path, trace_path
