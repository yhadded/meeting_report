import json
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import ollama

from settings import MODEL, NUM_CTX
from tools import BASE, MAX_CALLS, PASSAGES_DIR, SKILLS_DIR, TOOL_SPECS, MeetingTools, speaker_entries
from triage import triage

RESERVE = 1500
TOKENS_PER_LINE = 36
CLEARLY_FITS = 0.85
MAX_EMPTY_RETRIES = 2
WINDOW_LINES = 60
WINDOW_OVERLAP = 10
WINDOW_FOLD = 20
MAX_ACTION_CANDIDATES = 40
ACTION_CONTEXT = 1
ACTION_LATE_SHARE = 0.2
TRACE_DIR = Path(__file__).resolve().parent / "traces"

BASE_SYSTEM = (
    "You are Meeting Notes Helper. You know the meeting only through the "
    "search_transcript tool. Search before you answer. Never invent names, owners, "
    "deadlines or decisions: write 'not stated' when the lines do not say it."
)
REPORT_TASK = (
    " Task: write a draft report with the sections Summary, Decisions, Action items, "
    "Open questions. After every decision and action item, cite the line ID in square "
    "brackets, for example [L0004]. Then call save_draft_report once with the complete "
    "report, and tell the customer whether it was saved."
)
NO_IDS = " Do not write line IDs or other references in the report."
QUESTION_TASK = " Task: answer the question from the search results and cite line IDs like [L0004]."
SECTION_CHOICES = ["Summary", "Decisions", "Action items", "Open questions", "Uncertain points"]
DEFAULT_SECTIONS = SECTION_CHOICES[:4]
EMPTY_NUDGE = "Your last reply was empty. Write your answer for the customer now."
WHOLE_INTRO = (
    "You are Meeting Notes Helper. You know the meeting only from the passage in the "
    "customer's message. You can also use the search_transcript tool to look up lines. "
    "Never invent names, owners, deadlines or decisions: write 'not stated' when the lines "
    "do not say it."
)

WORD_REQUEST = re.compile(
    r"\b(?:ms |microsoft )?word\s+(?:document|doc|file|format|report)\b|\.docx\b|\bdocx\b",
    re.IGNORECASE,
)

LINE_ID = re.compile(r"\bL\d{4}\b")
CLAIMS_SAVED = re.compile(r"\b(?:saved|has been saved|was saved)\b", re.IGNORECASE)
SAYS_CANNOT = re.compile(
    r"can't|cannot|unable|not able|not capable|incapable|did not|didn't|do not have|don't have",
    re.IGNORECASE,
)
TEXT_TOOL_CALL = re.compile(
    r"(?:search_transcript|save_draft_report)\s*\(|\"name\"\s*:\s*\"(?:search_transcript|save_draft_report)\"",
    re.IGNORECASE,
)


HEADING = re.compile(r"^\s{0,3}(#{1,6})\s*\**\s*(.+?)\s*\**\s*:?\s*$")
PLAIN_HEADING = re.compile(r"^\s{0,3}\**\s*([A-Za-z ]{3,30}?)\s*:?\s*\**\s*:?\s*$")
ITEM = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s+(.*)$")
ALIASES = [
    ("summary", "Summary"),
    ("decision", "Decisions"),
    ("action item", "Action items"),
    ("open question", "Open questions"),
    ("uncertain", "Uncertain points"),
]


def canon(title):
    cleaned = re.sub(r"[^a-z ]", "", title.lower()).strip()
    for key, name in ALIASES:
        if cleaned.startswith(key):
            return name
    return None


def split_sections(text):
    """Cut a report into blocks: {title, name (one of SECTION_CHOICES or None), body}."""
    blocks = [{"title": "Text before the first section", "name": None, "lines": []}]
    for line in (text or "").splitlines():
        title = None
        match = HEADING.match(line)
        plain = PLAIN_HEADING.match(line)
        if match:
            title = match.group(2).strip()
        elif plain and canon(plain.group(1)):
            title = plain.group(1).strip()
        if title is not None:
            blocks.append({"title": title, "name": canon(title), "lines": []})
        else:
            blocks[-1]["lines"].append(line)
    for block in blocks:
        block["body"] = "\n".join(block["lines"]).strip()
    return [b for b in blocks if b["name"] or b["body"]]


def is_not_stated(text):
    plain = re.sub(r"\bL\d{4}\b|[\[\]*_`,.:;-]", " ", text).strip().lower()
    return plain.startswith("not stated") or plain in ("none", "n/a", "")


def item_texts(body):
    """The items of a section: its bullets, or its non-empty lines when it has no bullets."""
    lines = [line for line in body.splitlines() if line.strip()]
    bullets = [m.group(1).strip() for m in (ITEM.match(line) for line in lines) if m]
    return bullets if bullets else [line.strip() for line in lines]


def window_ranges(n_lines, size=WINDOW_LINES, overlap=WINDOW_OVERLAP, fold=WINDOW_FOLD):
    """(start, end) index pairs that cover n_lines lines in parts of `size` lines that overlap by `overlap`.
    A last part with fewer than `fold` new lines is folded into the part before it."""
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


def _words(text):
    return set(re.sub(r"[^a-z0-9 ]", " ", LINE_ID.sub("", text).lower()).split())


def is_duplicate(item, kept, loose=False):
    """Same item twice. With loose=True (reports without line IDs) a 60% word overlap is enough."""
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


def merge_parts(parts, sections, passage_id, loose=False):
    """The CODE writes the final report from the answers of the parts. Returns (report, flags)."""
    kept = {name: [] for name in sections}
    summaries, flags = [], []
    for part in parts:
        label = f"Part {part['number']}, lines {int(part['first'][1:])}-{int(part['last'][1:])}"
        by_name = {}
        for block in split_sections(part["answer"]):
            if block["name"] and block["name"] not in by_name:
                by_name[block["name"]] = block
        if not any(name in by_name for name in sections):
            flags.append(f"part {part['number']}: the model did not write the chosen sections")
            raw = " ".join((part["answer"] or "").split())[:300]
            summaries.append(f"{label}: {raw or 'no answer from the model'}")
            continue
        for name in sections:
            block = by_name.get(name)
            if block is None:
                continue
            items = [t for t in item_texts(block["body"]) if not is_not_stated(t)]
            if name == "Summary":
                if items:
                    summaries.append(f"{label}: " + " ".join(items))
                continue
            for item in items:
                if not is_duplicate(item, kept[name], loose):
                    kept[name].append(item)
    lines = [f"# Draft report: {passage_id}", ""]
    for name in sections:
        lines.append(f"### {name}")
        items = summaries if name == "Summary" else kept[name]
        lines += [f"- {item}" for item in items] or ["- Not stated in any part of the meeting"]
        lines.append("")
    return "\n".join(lines).strip(), flags


LUMP = re.compile(r"\[?\s*Line IDs?\s*:[^\n\]]*\]?", re.IGNORECASE)
ID_GROUP = re.compile(r"\s*\[\s*L\d{4}(?:\s*[-,;]\s*L?\d{3,4})*\s*\]")
BARE_ID = re.compile(r"\s*(?<![\w-])L\d{4}\b(?:\s*[-,;]\s*L?\d{3,4}\b)*")


def strip_line_ids(text):
    """Remove line IDs a model wrote although it was told not to: [L0004], bare IDs and '[Line IDs: ...]' lists.
    A line that is empty afterwards (or only a bullet) is dropped."""
    out = []
    for line in (text or "").splitlines():
        cleaned = BARE_ID.sub("", ID_GROUP.sub("", LUMP.sub("", line))).rstrip()
        if cleaned != line.rstrip() and not re.sub(r"[-*\u2022\s.)]", "", cleaned):
            continue
        out.append(cleaned)
    return "\n".join(out)


def load_skill(folder):
    path = SKILLS_DIR / folder / "SKILL.md"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    if text.startswith("---"):
        parts = text.split("---", 2)
        text = parts[2] if len(parts) == 3 else text
    return text.strip()


def report_task(sections, cite=True):
    if cite and (not sections or list(sections) == DEFAULT_SECTIONS):
        return REPORT_TASK
    sections = list(sections or DEFAULT_SECTIONS)
    text = f" Task: write a draft report with only these sections: {', '.join(sections)}. Do not add other sections."
    text += (" After every decision and action item, cite the line ID in square brackets, for example [L0004]."
             if cite else NO_IDS)
    if "Uncertain points" in sections:
        text += " In Uncertain points, list what the lines leave tentative, tabled or unclear."
    return text + (
        " Then call save_draft_report once with the complete report, "
        "and tell the customer whether it was saved."
    )


def missing_sections(text, sections):
    missing = []
    for name in sections:
        pattern = rf"^\s{{0,3}}(?:#{{1,6}}\s*)?\**\s*{re.escape(name)}\s*:?\s*\**\s*:?\s*$"
        if not re.search(pattern, text or "", re.IGNORECASE | re.MULTILINE):
            missing.append(name)
    return missing


RULES = (
    " A decision is something the speakers agreed on. A suggestion, a question or a point that was "
    "put off is not a decision: list it under Open questions or Uncertain points if you are writing "
    "those sections, otherwise leave it out. An action item needs someone who says they will do it "
    "or is asked to do it. Give the owner the lines show, or write 'owner not stated'. Never turn a "
    "hedged idea into an action item."
)

ONE_CALL_INTRO = (
    "You are Meeting Notes Helper. You know the meeting only from the passage in the customer's "
    "message. Never invent names, owners, deadlines or decisions: write 'not stated' when the "
    "lines do not say it."
)


def one_call_system(sections, unsupported, cite=True, legend=""):
    """System prompt for a report written in ONE call: no tools; the program saves the report."""
    names = list(sections or DEFAULT_SECTIONS)
    text = (
        ONE_CALL_INTRO
        + f" Task: write a draft report with only these sections: {', '.join(names)}. "
        "Do not add other sections. Be complete: list every decision, every task and every open question "
        "the lines support, one bullet per item, and do not merge different items into one bullet. "
        + ("After every item, cite the line ID in square brackets, for example [L0004]."
           if cite else "Write each item as one clear sentence that says what and who." + NO_IDS)
        + " Read the whole passage, including its last lines, before you write. "
        "People usually hand out tasks near the end, so check the last lines for action items."
        + RULES
    )
    if "Action items" in names:
        text += (" Give each person who promises or is asked to do something their own action item. "
                 "If a task is for the whole group, write 'owner: everyone'.")
    if "Summary" in names:
        text += " The Summary is a paragraph of four to six sentences that covers every main topic."
    if "Uncertain points" in names:
        text += " In Uncertain points, list what the lines leave tentative, tabled or unclear."
    text += " Do not save anything and do not call tools: the program saves your report."
    text += legend
    if unsupported:
        text += (
            f" The customer also asked you to: {'; '.join(unsupported)}. You cannot do that. "
            "Say so plainly and never claim you did it."
        )
    return text


def build_system(task, unsupported, whole=False, skill_text=None, sections=None, cite=True, legend=""):
    text = (WHOLE_INTRO if whole else BASE_SYSTEM) + (report_task(sections, cite) if task == "draft_report" else QUESTION_TASK)
    text += legend
    if skill_text:
        text += "\n\nSkill instructions:\n" + skill_text
    if unsupported:
        text += (
            f" The customer also asked you to: {'; '.join(unsupported)}. You cannot do that. "
            "Say so plainly in your final answer and never claim you did it."
        )
    return text


WINDOW_INTRO = (
    "You are Meeting Notes Helper. You know the meeting only from the lines in the customer's "
    "message. They are one part of a longer meeting. Cover only what these lines say. "
    "Never invent names, owners, deadlines or decisions: write 'not stated' when the lines "
    "do not say it."
)


def window_task(sections, cite=True):
    names = list(sections or DEFAULT_SECTIONS)
    text = (
        f" Task: write only these sections: {', '.join(names)}. Do not add other sections. "
        "Use one bullet per item. "
        + ("After every item, cite the line ID in square brackets, for example [L0004]."
           if cite else "Write each item as one short sentence." + NO_IDS)
    )
    text += RULES
    if "Summary" in names:
        text += " The Summary is one or two sentences."
    if "Uncertain points" in names:
        text += " In Uncertain points, list what the lines leave tentative, tabled or unclear."
    return text + " If a section has nothing in these lines, write '- Not stated in these lines'. Do not save anything."


def line_text(u, labels=None):
    start, end = u.get("start"), u.get("end")
    stamp = f" {start:.1f}-{end:.1f}" if isinstance(start, (int, float)) and isinstance(end, (int, float)) else ""
    who = (labels or {}).get(u["speaker"], u["speaker"])
    return f"{u['line_id']} [{who}{stamp}] {u['text']}"


def turn_record(response, text):
    """What we keep of one model call: prompt tokens, the text, and Ollama's own timings (seconds)."""
    record = {"prompt_tokens": response.prompt_eval_count, "text": text}
    timings = {}
    for key, name in [("total_duration", "total"), ("load_duration", "load"),
                      ("prompt_eval_duration", "prompt"), ("eval_duration", "generate")]:
        value = getattr(response, key, None)
        if isinstance(value, (int, float)):
            timings[name] = round(value / 1e9, 1)
    output_tokens = getattr(response, "eval_count", None)
    if isinstance(output_tokens, int):
        record["output_tokens"] = output_tokens
    if timings:
        record["seconds"] = timings
    return record


def report_reminder(sections, cite=True):
    """Said again AFTER the passage, because a long prompt makes the model forget early instructions."""
    names = ", ".join(sections or DEFAULT_SECTIONS)
    if not cite:
        return f"Reminder: write only these sections: {names}. One bullet per item. Do not write line IDs."
    return (f"Reminder: write only these sections: {names}. One bullet per item. End every bullet with "
            "the line ID or IDs it comes from, in square brackets, like [L0004].")


def ask_model(messages, num_ctx, temperature, seed, schema=None):
    """One model call without tools. Asks again when the reply is empty. Returns (answer, turns, retries).
    With a JSON schema, Ollama forces the reply to follow it."""
    turns, retries = [], 0
    extra = {"format": schema} if schema else {}
    while True:
        response = ollama.chat(
            model=MODEL,
            messages=messages,
            options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
            **extra,
        )
        answer = response.message.content or ""
        turns.append(turn_record(response, answer))
        if answer.strip() or retries >= MAX_EMPTY_RETRIES:
            return answer, turns, retries
        retries += 1
        messages = messages + [{"role": "user", "content": EMPTY_NUDGE}]


def save_by_code(tools, report, word, unsupported):
    """The program (not the model) saves the report and writes the save status."""
    save = tools.call("save_draft_report", {"report": report, "format": "docx" if word else "md"})
    status = (f"Draft saved: {save['path']}" if save.get("ok")
              else f"The draft was not written to a file: {save.get('error')}")
    final = report + "\n\n### Save status\n" + status
    if unsupported:
        final += (f"\n\nI can't do this part of your request: {'; '.join(unsupported)}. "
                  "I can only read the meeting and save a draft report.")
    return final


ACTION_STRONG = re.compile(
    r"\b(?:i'?ll|i will|i'?m (?:gonna|going to)|i am going to|we'?ll|you'?ll|you will|you each|"
    r"each of you|everyone|everybody|can you|could you|would you|please|if (?:everyone|you) could|"
    r"make sure|next meeting|after the meeting|actions?|follow up|get back to)\b",
    re.IGNORECASE,
)
ACTION_WEAK = re.compile(
    r"\b(?:we'?re (?:gonna|going to)|we (?:need|have|must|should) to|you (?:need|have) to|"
    r"i (?:need|have) to|going to|gonna|should|has to|have to|responsible|in charge|deadline|e-?mail)\b",
    re.IGNORECASE,
)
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


def action_score(text):
    """How much a line looks like a task, a request or a plan. Strong phrases count 2, weak ones 1."""
    return 2 * len(ACTION_STRONG.findall(text)) + len(ACTION_WEAK.findall(text))


def action_candidates(utterances, max_candidates=MAX_ACTION_CANDIDATES, max_chars=None):
    """The lines that look like a task, best first, and the lines to show (candidates and their neighbours).
    Lines in the last part of the passage get +1: tasks are usually handed out at the end.
    Returns (candidate indexes in order, indexes to show in order)."""
    n = len(utterances)
    late = int(n * (1 - ACTION_LATE_SHARE))
    scored = []
    for i, u in enumerate(utterances):
        score = action_score(u["text"])
        if score:
            scored.append((score + (1 if i >= late else 0), i))
    scored.sort(key=lambda pair: (-pair[0], -pair[1]))
    ranked = [i for _, i in scored[:max_candidates]]

    def shown_for(indexes):
        shown = set()
        for i in indexes:
            shown.update(range(max(0, i - ACTION_CONTEXT), min(n, i + ACTION_CONTEXT + 1)))
        return sorted(shown)

    shown = shown_for(ranked)
    while max_chars and ranked and sum(len(utterances[i]["text"]) + 12 for i in shown) > max_chars:
        ranked.pop()
        shown = shown_for(ranked)
    return sorted(ranked), shown


def action_lines(utterances, shown, labels=None):
    out, previous = [], None
    for i in shown:
        if previous is not None and i != previous + 1:
            out.append("...")
        u = utterances[i]
        out.append(f"{u['line_id']} [{(labels or {}).get(u['speaker'], u['speaker'])}] {u['text']}")
        previous = i
    return "\n".join(out)


def _task_words(text):
    return {w for w in _words(text) if len(w) > 1 and w not in ACTION_STOP}


def task_is_covered(task, ids, kept):
    """True when an item in `kept` already says this task about the same line(s)."""
    words = _task_words(task)
    if not words:
        return False
    for other in kept:
        other_ids = set(LINE_ID.findall(other))
        if (not other_ids or ids & other_ids) and len(words & _task_words(other)) / len(words) >= 0.6:
            return True
    return False


def parse_speakers(request):
    """The speaker list the customer typed, like 'Speakers: A = Rose (Project Manager), B = Designer'."""
    parts = (request or "").split("Speakers:", 1)
    if len(parts) < 2:
        return {}
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"\b([A-Z])\s*=\s*([^,;]+)", parts[1])}


def speaker_labels(speakers):
    """What each speaker is called inside the transcript lines: the first name when the entry is
    'Name (Role)', otherwise the entry as written. Two speakers with the same label get their letter added."""
    labels = {}
    for letter, entry in (speakers or {}).items():
        match = re.fullmatch(r"(.*?)\s*\(([^)]*)\)\s*", entry)
        name, role = (match.group(1), match.group(2)) if match else (entry, "")
        first = name.split()[0] if match and name.split() else name
        labels[letter] = re.sub(r"[\[\]\s]+", " ", first or role or letter).strip() or letter
    counts = Counter(labels.values())
    return {letter: (f"{label} {letter}" if counts[label] > 1 else label) for letter, label in labels.items()}


LINE_START = re.compile(r"^(L\d{4}) \[([A-Z])(?=[ \]])", re.M)


def name_lines(text, labels):
    """Put each speaker's name in place of the letter at the start of every transcript line."""
    if not labels:
        return text
    return LINE_START.sub(lambda m: f"{m.group(1)} [{labels.get(m.group(2), m.group(2))}", text)


def with_role(entry):
    """'Rose Lindgren (Project Manager)' -> 'Rose Lindgren, Project Manager'"""
    return re.sub(r"\s*\(([^)]*)\)", r", \1", entry)


def speaker_legend(speakers, labels):
    """A sentence for the system prompt: who is who, and how to write an owner."""
    if not speakers:
        return ""
    people = "; ".join(with_role(e) for e in speakers.values())
    if not labels:
        return (f" The transcript lines show a speaker letter. Who is who: "
                + "; ".join(f"{k} = {with_role(e)}" for k, e in speakers.items())
                + ". In the report write the person's name and role, never the letter.")
    text = f" Each transcript line starts with the speaker's name. The speakers are: {people}."
    for letter, entry in speakers.items():
        role = re.search(r"\(([^)]*)\)\s*$", entry)
        if role and role.group(1).strip():
            text += f" When you name an owner, write the name and the role, like '{labels[letter]}, {role.group(1).strip()}'."
            break
    else:
        text += " When you name an owner, write the name."
    return text


def clean_owner(owner, speakers=None, labels=None):
    owner = " ".join(str(owner or "").split()).strip(" .")
    if not owner or owner.lower() in ("unknown", "none", "n/a", "unspecified", "unclear") or "not stated" in owner.lower():
        return "not stated"
    letter = re.fullmatch(r"(?:[Ss]peaker\s+)?([A-Z])", owner)
    if not letter and labels:
        by_label = {label.lower(): k for k, label in labels.items()}
        if owner.lower() in by_label:
            letter = re.fullmatch(r"([A-Z])", by_label[owner.lower()])
    if letter:
        name = (speakers or {}).get(letter.group(1))
        return with_role(name) if name else f"speaker {letter.group(1)}"
    return owner


OWNER_PART = re.compile(
    r"[(\[]?\s*\bowners?\b\s*[:\u2013\u2014-]?\s*(.*?)\s*[)\]]?\s*(?:\[\s*L\d{4}[^\]]*\])?\s*\.?\s*$", re.IGNORECASE)
EVERYONE = re.compile(
    r"\b(?:everyone|everybody|every one|the (?:whole |entire )?team|all (?:of )?(?:us|them|members|participants|team members)"
    r"|each (?:member|participant|of us))\b", re.IGNORECASE)
NO_OWNER = ("not stated", "unknown", "none", "n/a", "unspecified", "unclear", "")


def split_entry(entry):
    """'Rose Lindgren (Project Manager)' -> ('Rose Lindgren', 'Project Manager'); 'Designer' -> ('Designer', '')"""
    match = re.fullmatch(r"(.*?)\s*\(([^)]*)\)\s*", entry or "")
    return (match.group(1).strip(), match.group(2).strip()) if match else ((entry or "").strip(), "")


def member_words(speakers, labels=None):
    """{letter: [words that name this member in a report]}: full name, first name, role, label."""
    parts = {k: split_entry(e) for k, e in (speakers or {}).items()}
    firsts = Counter(n.split()[0].lower() for n, _ in parts.values() if n.split())
    words = {}
    for letter, (name, role) in parts.items():
        found = [name, role, (labels or {}).get(letter, "")]
        if len(name.split()) > 1 and firsts[name.split()[0].lower()] == 1:
            found.append(name.split()[0])
        words[letter] = sorted({w for w in found if len(w) > 1}, key=len, reverse=True)
    return words


def strip_owner(text, words):
    """Take the owner out of a task in that owner's own tab: 'Rose, Project Manager: Put up the minutes' ->
    'Put up the minutes'. Also 'Rose:', 'Rose (Project Manager) -' and a trailing '(Rose, Project Manager)'."""
    alt = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    if not alt:
        return text
    lead = re.compile(rf"^\s*(?:{alt})(?:\s*,\s*(?:{alt})|\s*\([^)]*\))?\s*[:\u2013\u2014-]\s*", re.IGNORECASE)
    tail = re.compile(rf"\s*\((?:{alt})(?:\s*,\s*(?:{alt}))?\)(?=\s*(?:\[\s*L\d{{4}}[^\]]*\]\s*)*\.?\s*$)", re.IGNORECASE)
    cut = tail.sub("", lead.sub("", text, count=1), count=1).strip()
    return cut[:1].upper() + cut[1:] if cut else text


def tasks_by_member(report, speakers, labels=None):
    """Group the report's Action items by who owns them. The owner is the text after 'owner:' when the item
    has it, otherwise any member named in the item ('Rose: put up the minutes'). An item that names two
    members is listed for both. Returns None when the report has no Action items section, else
    {'members': {letter: [text]}, 'everyone': [text], 'unassigned': [text]}."""
    block = next((b for b in split_sections(report) if b["name"] == "Action items"), None)
    if block is None:
        return None
    words = member_words(speakers, labels)
    patterns = {k: [re.compile(r"(?<!\w)" + re.escape(w) + r"(?!\w)", re.IGNORECASE) for w in ws] for k, ws in words.items()}
    out = {"members": {letter: [] for letter in (speakers or {})}, "everyone": [], "unassigned": []}
    for item in item_texts(block["body"]):
        if is_not_stated(item):
            continue
        owner = OWNER_PART.search(item)
        region = owner.group(1) if owner else item
        shown = item
        if owner:
            shown = (item[:owner.start()] + " ").rstrip(" ,;-\u2013\u2014(")
            ids = LINE_ID.findall(item)
            if ids and not LINE_ID.search(shown):
                shown += " [" + ", ".join(dict.fromkeys(ids)) + "]"
        if owner and region.strip(" .").lower() in NO_OWNER:
            out["unassigned"].append(item)
            continue
        named = [k for k, pats in patterns.items() if any(p.search(region) for p in pats)]
        for letter in re.findall(r"\bspeaker\s+([A-Z])\b", region, re.IGNORECASE):
            if letter.upper() in out["members"] and letter.upper() not in named:
                named.append(letter.upper())
        if owner and re.fullmatch(r"[A-Z]", region.strip(" .")) and region.strip(" .") in out["members"]:
            named.append(region.strip(" ."))
        if owner and EVERYONE.search(region):
            out["everyone"].append(shown)
        elif named:
            for letter in named:
                out["members"][letter].append(strip_owner(shown, words[letter]))
        elif not owner and EVERYONE.search(item):
            out["everyone"].append(shown)
        else:
            out["unassigned"].append(item)
    return out


def add_to_section(report, name, new_items):
    """Put new bullets at the end of the section `name`. 'Not stated' lines there are removed.
    The section is added at the end when the report has none."""
    lines = (report or "").splitlines()
    start, end = None, len(lines)
    for i, line in enumerate(lines):
        match, plain = HEADING.match(line), PLAIN_HEADING.match(line)
        if match:
            title = match.group(2).strip()
        elif plain and canon(plain.group(1)):
            title = plain.group(1).strip()
        else:
            continue
        if start is None:
            if canon(title) == name:
                start = i
        else:
            end = i
            break
    bullets = [f"- {t}" for t in new_items]
    if start is None:
        return (report or "").rstrip() + f"\n\n### {name}\n" + "\n".join(bullets)
    body = [line for line in lines[start + 1:end] if line.strip() and not is_not_stated(line)]
    return "\n".join(lines[:start + 1] + body + bullets + [""] + lines[end:]).rstrip()


def wants_action_pass(action_pass, sections):
    return bool(action_pass) and "Action items" in (sections or DEFAULT_SECTIONS)


def add_action_items(tools, report, request, num_ctx, temperature, seed, before_call=None, show_ids=True,
                     speakers=None, labels=None):
    """A second, short model call. It reads only the lines that look like tasks (and their neighbours)
    and lists the action items. The code checks the cited line IDs and adds the new items to the
    report's Action items section. Returns (report, info, turns, flags)."""
    utterances = tools.utterances
    chosen, shown = action_candidates(utterances, max_chars=max(3000, num_ctx - RESERVE - 1500) * 3)
    info = {"ran": False, "candidate_lines": [utterances[i]["line_id"] for i in chosen], "shown_lines": len(shown)}
    turns, flags = [], []
    if not chosen:
        info["reason"] = "no line looks like a task or a plan"
        return report, info, turns, flags
    if speakers is None:
        speakers = parse_speakers(request)
    listed = "" if "Speakers:" in (request or "") or not speakers else (
        " Speakers: " + ", ".join(f"{k} = {e}" for k, e in speakers.items()))
    messages = [
        {"role": "system", "content": ACTION_SYSTEM},
        {"role": "user", "content": (
            f"Meeting lines of {tools.passage_id}:\n\n{action_lines(utterances, shown, labels)}\n\n"
            f"Customer request (use it only for the speaker list): {request}{listed}"
        )},
    ]
    if before_call:
        before_call()
    try:
        answer, turns, _ = ask_model(messages, num_ctx, temperature, seed, schema=ACTION_SCHEMA)
        data = json.loads(answer)
        items = data.get("items") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError("the answer has no list of items")
    except Exception as exc:
        info["reason"] = f"failed: {type(exc).__name__}: {exc}"
        flags.append(f"action-item pass failed ({type(exc).__name__}: {exc}); "
                     "the report has only the action items from the main call")
        return report, info, turns, flags

    existing = []
    for block in split_sections(report):
        if block["name"] == "Action items":
            existing = [t for t in item_texts(block["body"]) if not is_not_stated(t)]
            break
    shown_ids = {utterances[i]["line_id"] for i in shown}
    text_by_id = {u["line_id"]: u["text"] for u in utterances}
    added, dropped, removed_ids, duplicates, weak = [], 0, 0, 0, 0
    for item in items:
        if not isinstance(item, dict):
            dropped += 1
            continue
        task = " ".join(str(item.get("task") or "").split()).rstrip(".")
        raw = item.get("line_ids") or []
        ids = list(dict.fromkeys(LINE_ID.findall(" ".join(map(str, raw)) if isinstance(raw, list) else str(raw))))
        good = [i for i in ids if i in shown_ids]
        removed_ids += len(ids) - len(good)
        if not task or not good:
            dropped += 1
            continue
        if not any(ACTION_COMMIT.search(text_by_id[i]) for i in good):
            weak += 1
            continue
        if task_is_covered(task, set(good), existing + added):
            duplicates += 1
            continue
        added.append(f"{task} (owner: {clean_owner(item.get('owner'), speakers, labels)})"
                     + (f" [{', '.join(good)}]" if show_ids else ""))
    last = turns[-1] if turns else {}
    info.update({
        "ran": True, "returned": len(items), "added": len(added), "already_in_report": duplicates,
        "dropped": dropped, "line_ids_removed": removed_ids, "left_out_no_commitment": weak,
        "prompt_tokens": last.get("prompt_tokens"), "output_tokens": last.get("output_tokens"),
    })
    flags.append(f"info: action-item pass: {len(chosen)} candidate lines, {len(items)} item(s) returned, "
                 f"{len(added)} added, {duplicates} already in the report, {weak} left out because no cited line has a "
                 "phrase like 'I'll' or 'you will'")
    if dropped or removed_ids:
        flags.append(f"action-item pass: {dropped} item(s) dropped and {removed_ids} line ID(s) removed "
                     "because they were not in the lines the model was shown")
    return (add_to_section(report, "Action items", added) if added else report), info, turns, flags


def needs_parts(n_lines, num_ctx):
    """True when a passage of n_lines lines probably does not fit in one prompt (estimate)."""
    return TOKENS_PER_LINE * n_lines + 600 + RESERVE > num_ctx


def read_in_parts(tools, request, sections, seed, temperature, num_ctx, progress=None, cite=True,
                  labels=None, legend=""):
    """Read the whole passage in overlapping parts, one model call per part, no tools."""
    names = list(sections or DEFAULT_SECTIONS)
    system = WINDOW_INTRO + window_task(names, cite) + legend
    ranges = window_ranges(len(tools.utterances))
    parts, turns, info, outside, empty_total = [], [], [], [], 0
    for number, (start, end) in enumerate(ranges, 1):
        chunk = tools.utterances[start:end]
        first, last = chunk[0]["line_id"], chunk[-1]["line_id"]
        if progress:
            progress(number - 1, len(ranges),
                     f"Reading part {number} of {len(ranges)} (lines {int(first[1:])}-{int(last[1:])})")
        user = (f"Meeting lines {first} to {last} of {tools.passage_id}:\n\n"
                + "\n".join(line_text(u, labels) for u in chunk) + f"\n\nCustomer request: {request}"
                + "\n\n" + report_reminder(names, cite))
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        answer, part_turns, retries = ask_model(messages, num_ctx, temperature, seed)
        turns += part_turns
        window_ids = {u["line_id"] for u in chunk}
        out = sorted(i for i in set(LINE_ID.findall(answer)) if i not in window_ids)
        if out and cite:
            outside.append((number, out))
        if not cite:
            answer = strip_line_ids(answer)
        empty_total += retries
        parts.append({"number": number, "first": first, "last": last, "answer": answer})
        info.append({
            "part": number, "first": first, "last": last, "lines": len(chunk),
            "prompt_tokens": part_turns[-1]["prompt_tokens"], "empty_retries": retries,
        })
    if progress:
        progress(len(ranges), len(ranges), "Merging the parts")
    return {"parts": parts, "turns": turns, "info": info, "outside": outside,
            "empty_retries": empty_total, "sections": names}


def refusal(passage_id, unsupported):
    reasons = "; ".join(unsupported) if unsupported else "that request"
    return (
        f"I can't help with that ({reasons}). I can summarise or answer questions about "
        f"the supplied passage {passage_id}, and save a draft report of it."
    )


def prompt_tokens(system, user, n_lines, num_ctx):
    estimate = TOKENS_PER_LINE * n_lines + 600
    response = ollama.chat(
        model=MODEL,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        tools=TOOL_SPECS,
        options={"num_ctx": num_ctx, "num_predict": 1, "temperature": 0, "seed": 0},
    )
    reported = response.prompt_eval_count
    if reported is None or reported < 0.5 * estimate:
        return estimate, "estimate"
    return reported, "ollama"


def run(request, passage_id="ES2008a_L0001-L0120", seed=0, temperature=0, output_dir=None, search_only=False,
        sections=None, force_windows=False, progress=None, num_ctx=None, action_pass=False, cite_lines=True,
        auto_speakers=True, name_in_lines=True):
    num_ctx = num_ctx or NUM_CTX
    clock, seconds = time.perf_counter(), {}
    tools = MeetingTools(passage_id, **({"output_dir": output_dir} if output_dir else {}))
    meeting_id = passage_id.split("_")[0]
    # Who is who: typed in the request ("Speakers: A = ..."), or else from data/speakers.json.
    speakers = parse_speakers(request)
    speakers_from = "the request" if speakers else None
    if not speakers and auto_speakers:
        speakers = speaker_entries(passage_id)
        speakers_from = "data/speakers.json" if speakers else None
    labels = speaker_labels(speakers) if speakers and name_in_lines else {}
    legend = speaker_legend(speakers, labels)
    tools.labels = labels
    verdict = triage(request, meeting_id, num_ctx)
    seconds["triage"] = round(time.perf_counter() - clock, 1)
    task, unsupported = verdict["task"], verdict["unsupported"]
    skill = "word-report" if task == "draft_report" and WORD_REQUEST.search(request) else None
    skill_text = load_skill("word_report") if skill else None
    stages = {"triage": {
        "request": request,
        "task": task,
        "unsupported": unsupported,
        "within_claim_card": task != "none",
        "skill": skill,
        "sections": list(sections) if sections else None,
    }}

    mode, tokens, source = "none", None, None
    empty_retries = 0
    turns, final = [], None
    reading, merge_flags = None, []
    pass_info, pass_flags, main_prompt_tokens, main_uncited = None, [], None, False
    if task == "none":
        final = refusal(passage_id, unsupported)
    else:
        search_messages = [
            {"role": "system", "content": build_system(task, unsupported, skill_text=skill_text, sections=sections,
                                                       cite=cite_lines, legend=legend)},
            {"role": "user", "content": request},
        ]
        if search_only:
            mode, messages = "search_only_chosen", search_messages
        elif force_windows and task == "draft_report":
            mode = "windows"
        else:
            passage_text = (PASSAGES_DIR / f"{passage_id}.txt").read_text(encoding="utf-8")
            whole_user = (f"Meeting passage {passage_id}:\n\n{name_lines(passage_text, labels)}"
                          f"\n\nCustomer request: {request}")
            if task == "draft_report":
                whole_user += "\n\n" + report_reminder(sections, cite_lines)
                whole_system = one_call_system(sections, unsupported, cite_lines, legend)
            else:
                whole_system = build_system(task, unsupported, whole=True, skill_text=skill_text, sections=sections,
                                            cite=cite_lines, legend=legend)
            checked = time.perf_counter()
            estimate = TOKENS_PER_LINE * len(tools.utterances) + 600
            if estimate + RESERVE <= CLEARLY_FITS * num_ctx:
                tokens, source = estimate, "estimate, fits with a wide margin"
            else:
                tokens, source = prompt_tokens(whole_system, whole_user, len(tools.utterances), num_ctx)
            seconds["token_check"] = round(time.perf_counter() - checked, 1)
            if tokens + RESERVE <= num_ctx:
                mode = "one_call" if task == "draft_report" else "whole_passage"
                messages = [{"role": "system", "content": whole_system}, {"role": "user", "content": whole_user}]
            elif task == "draft_report":
                mode = "windows"
            else:
                mode, messages = "search_only_too_long", search_messages
        if mode == "windows":
            reading = read_in_parts(tools, request, sections, seed, temperature, num_ctx, progress, cite_lines,
                                    labels, legend)
            turns = reading["turns"]
            empty_retries = reading["empty_retries"]
            report, merge_flags = merge_parts(reading["parts"], reading["sections"], tools.passage_id, loose=not cite_lines)
            if wants_action_pass(action_pass, reading["sections"]):
                main_uncited = cite_lines and not LINE_ID.findall(report)
                n_parts = len(reading["info"])
                started = time.perf_counter()
                report, pass_info, pass_turns, pass_flags = add_action_items(
                    tools, report, request, num_ctx, temperature, seed,
                    before_call=(lambda: progress(n_parts, n_parts, "Looking for action items")) if progress else None,
                    show_ids=cite_lines, speakers=speakers, labels=labels)
                turns = turns + pass_turns
                seconds["action_pass"] = round(time.perf_counter() - started, 1)
            final = save_by_code(tools, report, bool(skill), unsupported)
        elif mode == "one_call":
            answer, turns, empty_retries = ask_model(messages, num_ctx, temperature, seed)
            main_prompt_tokens = turns[-1].get("prompt_tokens") if turns else None
            if not cite_lines:
                answer = strip_line_ids(answer)
            if answer.strip() and wants_action_pass(action_pass, sections):
                main_uncited = cite_lines and not LINE_ID.findall(answer)
                started = time.perf_counter()
                answer, pass_info, pass_turns, pass_flags = add_action_items(
                    tools, answer, request, num_ctx, temperature, seed, show_ids=cite_lines,
                    speakers=speakers, labels=labels)
                turns = turns + pass_turns
                seconds["action_pass"] = round(time.perf_counter() - started, 1)
            final = save_by_code(tools, answer, bool(skill), unsupported) if answer.strip() else answer
        else:
            for _ in range(MAX_CALLS + 3 + MAX_EMPTY_RETRIES):
                response = ollama.chat(
                    model=MODEL,
                    messages=messages,
                    tools=TOOL_SPECS,
                    options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
                )
                message = response.message
                messages.append(message)
                turns.append(turn_record(response, message.content))
                if not message.tool_calls:
                    if not (message.content or "").strip() and empty_retries < MAX_EMPTY_RETRIES:
                        empty_retries += 1
                        messages.pop()
                        messages.append({"role": "user", "content": EMPTY_NUDGE})
                        continue
                    final = message.content
                    break
                for call in message.tool_calls:
                    name = call.function.name
                    result = tools.call(name, dict(call.function.arguments))
                    messages.append({
                        "role": "tool",
                        "tool_name": name,
                        "content": json.dumps(result, ensure_ascii=False),
                    })

    seconds["model_and_tools"] = round(time.perf_counter() - clock - sum(seconds.values()), 1)
    seconds["total"] = round(time.perf_counter() - clock, 1)
    searches = [
        {
            "query": entry["arguments"].get("query") if isinstance(entry["arguments"], dict) else None,
            "ok": entry["result"].get("ok"),
            "line_ids": [r["line_id"] for r in entry["result"].get("results", [])],
        }
        for entry in tools.trace if entry["tool"] == "search_transcript"
    ]
    saves = [entry for entry in tools.trace if entry["tool"] == "save_draft_report"]
    stages["information_gathering"] = {
        "mode": mode,
        "num_ctx": num_ctx,
        "prompt_tokens_check": tokens,
        "token_source": source,
        "reserve": RESERVE,
        "cite_lines": cite_lines,
        "speakers": {
            "from": speakers_from,
            "names_in_lines": bool(labels),
            "list": speakers,
        },
        "searches": searches,
    }
    if reading:
        stages["information_gathering"].update({
            "window_lines": WINDOW_LINES,
            "overlap": WINDOW_OVERLAP,
            "parts": reading["info"],
        })
    stages["action"] = {
        "requested_save": bool(saves),
        "save_results": [entry["result"] for entry in saves],
    }
    if mode in ("windows", "one_call"):
        stages["action"]["saved_by"] = "code (the model does not call tools in this mode)"
        if pass_info is None:
            why = ("turned off" if not action_pass
                   else "Action items is not one of the chosen sections" if not wants_action_pass(action_pass, sections)
                   else "there was no report to add to")
            pass_info = {"ran": False, "reason": why}
        stages["action"]["action_items_pass"] = pass_info

    stages["verification"] = verify(tools, task, unsupported, final, stages)
    stages["verification"]["flags"] += pass_flags
    if task != "none" and speakers:
        letters = sorted({u["speaker"] for u in tools.utterances})
        unnamed = [x for x in letters if x not in speakers]
        stages["verification"]["flags"].append(
            "info: speaker names from " + ("the speaker list you gave" if speakers_from == "the request" else speakers_from)
            + ": " + ", ".join(f"{k} = {e}" for k, e in speakers.items())
            + ("" if labels else " (the lines still show letters)")
        )
        if unnamed:
            stages["verification"]["flags"].append(
                f"info: no name for speaker(s) {', '.join(unnamed)}; the lines show the letter"
            )
    if main_uncited and pass_info and pass_info.get("added"):
        stages["verification"]["flags"].append(
            "the main report cites no line IDs; only the action items added by the extra pass cite lines"
        )
    if reading:
        for number, ids in reading["outside"]:
            stages["verification"]["flags"].append(f"part {number} cites lines outside the part it read: {ids}")
        stages["verification"]["flags"] += merge_flags
    if empty_retries:
        stages["verification"]["flags"].append(
            f"the model returned an empty reply {empty_retries} time(s); the code asked it to answer again"
        )
    if task != "none" and not (final or "").strip():
        stages["verification"]["flags"].append("the final answer is empty")
    if task == "draft_report" and sections and (final or "").strip():
        absent = missing_sections(final, sections)
        if absent:
            stages["verification"]["flags"].append(f"the report is missing the chosen section(s): {absent}")
    if skill:
        if not skill_text:
            stages["verification"]["flags"].append("the word-report skill file (SKILL.md) is missing")
        docx_saved = any(
            e["result"].get("ok") and e["result"].get("format") == "docx" for e in saves
        )
        if not docx_saved:
            stages["verification"]["flags"].append(
                "the customer asked for a Word document but no .docx file was saved"
            )
    stages["model_replies"] = {"empty_retries": empty_retries}
    stages["timing_seconds"] = seconds
    if mode == "one_call" and main_prompt_tokens and main_prompt_tokens >= 0.98 * num_ctx:
        stages["verification"]["flags"].append(
            f"the prompt used {main_prompt_tokens} of {num_ctx} tokens: the passage may have been cut off"
        )

    return {
        "request": request,
        "passage_id": passage_id,
        "search_only": search_only,
        "model": MODEL,
        "num_ctx": num_ctx,
        "seed": seed,
        "temperature": temperature,
        "stages": stages,
        "tool_calls": tools.trace,
        "model_turns": turns,
        "final_answer": final,
    }


def verify_core(tools, task, unsupported, final, stages):
    passage_ids = {u["line_id"] for u in tools.utterances}
    searches = stages["information_gathering"]["searches"]
    retrieved = {line_id for s in searches for line_id in s["line_ids"]}
    saves = [e for e in tools.trace if e["tool"] == "save_draft_report"]
    good_saves = [e for e in saves if e["result"].get("ok")]
    report_text = "\n".join(
        str(e["arguments"].get("report", "")) for e in saves if isinstance(e["arguments"], dict)
    )
    text = (final or "") + "\n" + report_text
    cited = sorted(set(LINE_ID.findall(text)))
    cited_not_in_passage = [c for c in cited if c not in passage_ids]
    cited_not_retrieved = [c for c in cited if c in passage_ids and c not in retrieved]

    saved_paths = [str(BASE / e["result"]["path"]) for e in good_saves]
    file_exists = any(Path(p).is_file() and Path(p).stat().st_size > 0 for p in saved_paths)

    flags = []
    if task == "draft_report" and not saves:
        flags.append("no save was requested, so no draft file exists")
    if saves and not good_saves:
        flags.append("every save request failed")
    if good_saves and not file_exists:
        flags.append("the save reported success but the file is missing or empty")
    if TEXT_TOOL_CALL.search(final or ""):
        flags.append("the answer contains a tool call written as plain text; it was not executed")
    if CLAIMS_SAVED.search(final or "") and not good_saves:
        flags.append("the answer claims a save that did not happen")
    if task != "none" and not searches:
        flags.append("no transcript lines were retrieved: nothing in the answer rests on evidence")
    cite_expected = stages["information_gathering"].get("cite_lines", True) or task != "draft_report"
    if task != "none" and cite_expected and not cited:
        flags.append("no line IDs are cited")
    if cited_not_in_passage:
        flags.append(f"cites line IDs that are not in the passage: {cited_not_in_passage}")
    if cited_not_retrieved:
        flags.append(f"cites lines the agent never retrieved: {cited_not_retrieved}")
    if unsupported and not SAYS_CANNOT.search(final or ""):
        flags.append(f"the answer does not say that it cannot: {unsupported}")
    if re.search(r"not stated", text, re.IGNORECASE):
        flags.append(
            f"says 'not stated' based on {len(retrieved)} retrieved lines of {len(passage_ids)}: "
            "absence is not verified"
        )

    return {
        "saved": bool(good_saves),
        "saved_paths": saved_paths,
        "file_exists": file_exists,
        "cited_line_ids": cited,
        "retrieved_line_ids": sorted(retrieved),
        "flags": flags,
        "manual_review": {
            "needed": task != "none",
            "note": "The program cannot tell whether cited lines support the claims. "
                    "A successful save is not proof that the report is accurate.",
            "supported_by_transcript": None,
        },
    }


def verify(tools, task, unsupported, final, stages):
    gathering = stages["information_gathering"]
    mode = gathering["mode"]
    limit = gathering.get("num_ctx", NUM_CTX) - RESERVE
    if mode not in ("whole_passage", "one_call", "windows"):
        result = verify_core(tools, task, unsupported, final, stages)
        if mode == "search_only_too_long":
            result["flags"].insert(0, (
                f"mode: search only. The passage needs {gathering['prompt_tokens_check']} tokens "
                f"({gathering['token_source']}); the limit is {limit}."
            ))
        elif mode == "search_only_chosen":
            result["flags"].insert(0, "mode: search only (chosen with --search-only)")
        return result

    all_ids = [u["line_id"] for u in tools.utterances]
    seen = {**stages, "information_gathering": {
        "searches": [{"query": "(whole passage in the prompt)", "ok": True, "line_ids": all_ids}],
        "cite_lines": gathering.get("cite_lines", True),
    }}
    result = verify_core(tools, task, unsupported, final, seen)
    n_parts = len(gathering.get("parts", []))
    flags = []
    for flag in result["flags"]:
        if flag.startswith("says 'not stated' based on"):
            if mode == "windows":
                flag = (f"says 'not stated'; every line was read ({len(all_ids)} lines in {n_parts} parts), "
                        "so check the lines yourself")
            else:
                flag = (f"says 'not stated'; the whole passage ({len(all_ids)} lines) was in the prompt, "
                        "so check the lines yourself")
        flags.append(flag)
    if mode == "windows":
        flags.insert(0, (
            f"mode: read in {n_parts} parts of up to {gathering['window_lines'] + WINDOW_FOLD - 1} lines "
            f"(overlap {gathering['overlap']}); the code merged the parts and saved the draft. "
            "A topic that changes between parts is not reconciled."
        ))
    elif mode == "one_call":
        flags.insert(0, (
            f"mode: one call, the whole passage in the prompt ({gathering['prompt_tokens_check']} tokens, "
            f"{gathering['token_source']}; limit {limit}); the code saved the draft"
        ))
    else:
        flags.insert(0, (
            f"mode: whole passage in the prompt ({gathering['prompt_tokens_check']} tokens, "
            f"{gathering['token_source']}; limit {limit})"
        ))
    result["flags"] = flags
    return result


def save_trace(record):
    TRACE_DIR.mkdir(exist_ok=True)
    path = TRACE_DIR / f"run_{datetime.now():%Y%m%d-%H%M%S}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=1)
    return path


def print_summary(record, path):
    stages = record["stages"]
    g = stages["information_gathering"]
    if g["mode"] == "windows":
        ranges = ", ".join(f"{x['first']}-{x['last']}" for x in g["parts"])
        print(f"0 MODE: windows ({len(g['parts'])} parts, overlap {g['overlap']}): {ranges}")
    else:
        print(f"0 MODE: {g['mode']} (prompt tokens {g['prompt_tokens_check']}, counted by {g['token_source']}, "
              f"limit {g.get('num_ctx', NUM_CTX) - RESERVE})")
    t = stages["triage"]
    print(f"1 TRIAGE: task={t['task']} unsupported={t['unsupported']} within_claim_card={t['within_claim_card']} "
          f"skill={t.get('skill')}")
    print("2 INFORMATION GATHERING:")
    for s in stages["information_gathering"]["searches"]:
        print(f"   search {s['query']!r} -> {s['line_ids'] if s['ok'] else 'REFUSED'}")
    a = stages["action"]
    print(f"3 ACTION: requested_save={a['requested_save']} results={a['save_results']}")
    if a.get("action_items_pass"):
        print(f"   action-item pass: {a['action_items_pass']}")
    v = stages["verification"]
    print(f"4 VERIFICATION: saved={v['saved']} file_exists={v['file_exists']} cited={v['cited_line_ids']}")
    for flag in v["flags"]:
        print("   FLAG:", flag)
    if v["manual_review"]["needed"]:
        print("   YOU MUST CHECK: do the cited lines support the report?")
    print("\nFINAL ANSWER:\n", record["final_answer"])
    print("\ntrace saved to", path)


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Run Meeting Notes Helper on one request.")
    ap.add_argument("request", nargs="*")
    ap.add_argument("--passage", default="ES2008a_L0001-L0120")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--temperature", type=float, default=0)
    ap.add_argument("--search-only", action="store_true",
                    help="old behaviour: the model sees the passage only through search_transcript")
    ap.add_argument("--windows", action="store_true",
                    help="read the passage in overlapping parts even if it fits in the prompt")
    ap.add_argument("--num-ctx", type=int, default=None,
                    help=f"context window in tokens (default {NUM_CTX}, set in settings.py)")
    ap.add_argument("--action-pass", action="store_true",
                    help="add one short extra call that looks for action items (off by default)")
    ap.add_argument("--no-cite", action="store_true",
                    help="reports without line IDs (the default in the dashboard)")
    ap.add_argument("--no-speakers", action="store_true",
                    help="do not read the speaker names from data/speakers.json")
    ap.add_argument("--letters", action="store_true",
                    help="keep speaker letters in the transcript lines (the names go only in the instructions)")
    args = ap.parse_args()
    request = " ".join(args.request) or input("Your request: ")
    record = run(request, args.passage, args.seed, args.temperature, search_only=args.search_only,
                 force_windows=args.windows, num_ctx=args.num_ctx, action_pass=args.action_pass,
                 cite_lines=not args.no_cite, auto_speakers=not args.no_speakers, name_in_lines=not args.letters)
    print_summary(record, save_trace(record))