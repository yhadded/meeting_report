"""Write the minutes of a meeting for the fixed template: the model call, the checks on what it wrote, and the action-item pass."""
import json
import re

from meeting import (
    LINE_ID,
    line_text,
    load_passage,
    parse_speakers,
    speaker_entries,
    speaker_labels,
    speaker_legend,
    speaker_name,
)
from minutes.document import (
    ACTIONS_TITLE,
    CLOSING_TITLE,
    OPENING_TITLE,
    Live,
    blank_header,
    clean_text,
)
from model import (
    RESERVE,
    add_to_section,
    ask_model,
    ask_model_stream,
    clean_owner,
    is_not_stated,
    item_texts,
    needs_parts,
    section_items,
    split_sections,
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
# Word-level comparisons the minutes rely on: whether two bullets say the same thing, and whether a bullet's words
# can be found near the lines it cites.
# ----------------------------------------------------------------------------------------------------------------------

STOP = {
    "the", "an", "will", "be", "to", "of", "and", "or", "for", "in", "on", "that", "this", "it", "is", "are", "with",
    "as", "at", "by", "if", "their", "its", "should", "how", "what", "include", "about", "into", "from", "can", "may",
    "use", "exact", "whether", "there", "have", "has", "was", "were", "not", "more", "some",
}


def stem(word):
    for suffix in ("ing", "ed", "s"):
        if len(word) >= len(suffix) + 4 and word.endswith(suffix) and not word.endswith("ss"):
            word = word[:-len(suffix)]
            break
    return word.rstrip("e")


def stems(text):
    return {stem(w) for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 2 and w not in STOP}


def common_words(words, utterances):
    """Words that are in more than 5% of the lines are the topic of the whole meeting, not of one point."""
    counts = {}
    for line_words in words:
        for w in line_words:
            counts[w] = counts.get(w, 0) + 1
    limit = max(10, int(0.05 * len(utterances)))
    return {w for w, n in counts.items() if n > limit}


def _words(text):
    return set(re.sub(r"[^a-z0-9 ]", " ", LINE_ID.sub("", text).lower()).split())


def is_duplicate(item, kept, loose=False):
    words, ids = _words(item), set(LINE_ID.findall(item))
    for other in kept:
        other_words = _words(other)
        if words == other_words:
            return True
        if loose and words and other_words and len(words & other_words) / len(words | other_words) >= 0.6:
            return True
        if ids and ids == set(LINE_ID.findall(other)) and words and other_words:
            if len(words & other_words) / len(words | other_words) >= 0.5:
                return True
    return False


# ----------------------------------------------------------------------------------------------------------------------
# Dates in the minutes: one style (15 January).
# ----------------------------------------------------------------------------------------------------------------------

MONTHS = "January February March April May June July August September October November December".split()
MONTH = "(?:" + "|".join(MONTHS) + ")"
DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
MONTH_FIRST = re.compile(rf"\b({MONTH})\s+{DAY}\b(?!:)")                       # January 15th
DAY_FIRST_ORDINAL = re.compile(rf"\b(?:the\s+)?{DAY}\s+(?:of\s+)?({MONTH})\b")   # 15th January, the 15th of January


def day_first(text):
    """'January 15th' and '15th of January' become '15 January', the style of the rest of the minutes."""
    text = MONTH_FIRST.sub(lambda m: f"{int(m.group(2))} {m.group(1)}", text)
    return DAY_FIRST_ORDINAL.sub(lambda m: f"{int(m.group(1))} {m.group(2)}", text)


# ----------------------------------------------------------------------------------------------------------------------
# The pass that reads the last lines of the meeting again for tasks.
# ----------------------------------------------------------------------------------------------------------------------

ACTION_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "task": {"type": "string"},
            "owner": {"type": "string"},
            "line_ids": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["task", "owner", "line_ids"],
    }}},
    "required": ["items"],
}
ACTION_SYSTEM = (
    "You are Meeting Notes Helper. You know the meeting only from the lines in the customer's "
    "message. They are the lines of a meeting that may contain tasks, with '...' where other lines "
    "were left out. Task: list the action items. An action item is a task that a speaker says they "
    "will do, or that a speaker asks or tells someone to do. A plan for what everyone does is one "
    "action item with the owner 'everyone'. A suggestion or an idea that nobody takes on ('maybe', "
    "'could', 'should', 'we need to look at') is not an action item. What the meeting itself will cover, an agenda point, a topic to discuss and a fact the speaker tells are not action items. One item per task. Never invent "
    "names, owners or deadlines. The owner is the person the lines show: the speaker when they say "
    "'I will', or the person or role they ask. Use the names and roles from the speaker list in the "
    "customer's request when there is one. Otherwise write the speaker letter, like 'A', or 'not "
    "stated'. In line_ids give the IDs of the lines the item comes from. If there are no action "
    "items, return an empty list."
)
ACTION_TAIL_NOTE = (
    " These are the last lines of the meeting, where tasks are usually handed out. Look for what each "
    "person does next, including the work each role is given and anything everyone has to do. Write each "
    "person's own task as its own item with that person as the owner. Do not write one item that lists the "
    "tasks of several people."
)


TAIL_LINES = 60
ACTION_COMMIT = re.compile(
    r"\b(?:i'?ll|i will|i'?m (?:gonna|going to)|i am going to|i can(?!'?t|not)|let me|you'?ll|you will|"
    r"you each|each of you|you (?:need|have) to|can you|could you|would you|please|"
    r"if (?:everyone|you) could|make sure)\b",
    re.IGNORECASE,
)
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
    return {stem(w) for w in _words(text) if len(w) > 1 and w not in ACTION_STOP}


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

MAX_TOPICS = 12     # topics one call may return
MAX_BULLETS = 4     # bullets under one topic
MAX_ACTIONS = 12
MAX_EDGE = 2        # bullets for the opening and for the closing
REACH = {"topic": 2, "action": 1, "edge": 3}   # lines either side of a cited line where a bullet's words may be found
WINDOW_SIZE = 120   # lines in one part of a meeting that does not fit one prompt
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
        self.words = [stems(u["text"]) for u in utterances]
        self.common = common_words(self.words, utterances)
        self.speakers, self.labels = speakers or {}, labels or {}

    def bullet(self, item, shown, need_commit=False, reach=REACH["topic"]):
        if not isinstance(item, dict):
            return None
        text = day_first(clean_text(item.get("text")))
        raw = item.get("line_ids") or []
        ids = list(dict.fromkeys(LINE_ID.findall(" ".join(map(str, raw)) if isinstance(raw, list) else str(raw))))
        good = [i for i in ids if i in shown]
        if not text or not good:
            return None
        near = set()
        for i in good:
            at = self.index[i]
            for j in range(max(0, at - reach), min(len(self.words), at + reach + 1)):
                near |= self.words[j]
        mine = stems(text) - self.common
        if mine and not mine & near:
            return None
        if need_commit and not any(ACTION_COMMIT.search(self.by_id[i]) for i in good):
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
                kept["text"] = self.owner_note(item.get("owner"), kept["text"])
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


def read_meeting(passage, labels, legend, num_ctx, temperature, seed, progress=None, style=True, live=None):
    """One model call when the meeting fits the prompt, else one call per part."""
    utterances = passage["utterances"]
    parts = []
    if not needs_parts(len(utterances), num_ctx):
        ranges = [(0, len(utterances), "\n".join(line_text(u, labels) for u in utterances))]
    else:
        ranges = [(a, b, "\n".join(line_text(u, labels) for u in utterances[a:b]))
                  for a, b in window_ranges(len(utterances), WINDOW_SIZE, WINDOW_OVERLAP)]
    for number, (start, end, body) in enumerate(ranges, 1):
        first, last = utterances[start]["line_id"], utterances[end - 1]["line_id"]
        if progress:
            progress(number - 1, len(ranges), "Writing the minutes" if len(ranges) == 1 else
                     f"Reading part {number} of {len(ranges)} (lines {int(first[1:])}-{int(last[1:])})")
        messages = [
            {"role": "system", "content": SYSTEM + (STYLE if style else "") + window_note(number, len(ranges)) + legend},
            {"role": "user", "content": f"Meeting lines {first} to {last} of {passage['passage_id']}:\n\n{body}\n\n"
                                        "Customer request: write the minutes of this meeting."
                                        + (f"\n{STYLE_REMINDER}" if style else "")},
        ]
        if live:
            live.part(number, len(ranges))
        answer = ask_minutes(messages, num_ctx, temperature, seed, on_text=live.text if live else None)
        try:
            data = parse_answer(answer)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"the model's answer for lines {first}-{last} could not be read ({exc})") from exc
        if live:
            live.finish(data)
        shown = {u["line_id"] for u in utterances[start:end]}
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


def build_minutes(passage_id, fields=None, attendance=None, num_ctx=32768, temperature=0, seed=0, tail_pass=True,
                  progress=None, style=True, live=None):
    """Return {'passage_id': ..., 'minutes': ...}.
    live(preview) is called while the model writes, with the minutes as far as they are written (the model's raw text)."""
    fields = fields or {}
    passage = load_passage(passage_id)
    passage.setdefault("passage_id", passage_id)
    utterances = passage["utterances"]
    speakers = speaker_entries(passage_id)
    labels = speaker_labels(speakers) if speakers else {}
    legend = speaker_legend(speakers, labels)
    frame = minutes_frame(fields, attendance, speakers, utterances)

    parts = read_meeting(passage, labels, legend, num_ctx, temperature, seed, progress, style,
                         Live(live, frame, LIVE_INTERVAL) if live else None)
    cleaner = Cleaner(utterances, speakers, labels)
    merged = merge_parts([cleaner.part(p["data"], p["shown"], p["first"], p["last"]) for p in parts])

    if tail_pass:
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
    return {"passage_id": passage_id, "minutes": dict(frame, rows=rows)}
