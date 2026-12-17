import json
import re

from meeting.passages import LINE_ID
from meeting.speakers import parse_speakers
from model.ask import RESERVE, ask_model
from report.merge import _stem, _words
from report.owners import clean_owner
from report.sections import add_to_section, is_not_stated, item_texts, split_sections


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


def _task_words(text):
    return {_stem(w) for w in _words(text) if len(w) > 1 and w not in ACTION_STOP}


def task_is_covered(task, ids, kept):
    words = _task_words(task)
    if not words:
        return False
    nearby = []
    for other in kept:
        other_ids = set(LINE_ID.findall(other))
        if not other_ids or ids & other_ids:
            nearby.append(_task_words(other))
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
    kept, counts = [], {"dropped": 0, "ids_removed": 0, "weak": 0}
    for item in items:
        if not isinstance(item, dict):
            counts["dropped"] += 1
            continue
        task = " ".join(str(item.get("task") or "").split()).rstrip(".")
        raw = item.get("line_ids") or []
        ids = list(dict.fromkeys(LINE_ID.findall(" ".join(map(str, raw)) if isinstance(raw, list) else str(raw))))
        good = [i for i in ids if i in shown_ids]
        counts["ids_removed"] += len(ids) - len(good)
        if not task or not good:
            counts["dropped"] += 1
            continue
        if not any(ACTION_COMMIT.search(text_by_id[i]) for i in good):
            counts["weak"] += 1
            continue
        kept.append((task, good, item.get("owner")))
    return kept, counts


def add_action_items(tools, report, request, num_ctx, temperature, seed, show_ids=True, speakers=None, labels=None):
    utterances = tools.utterances
    shown = tail_lines(utterances, num_ctx)
    info = {"ran": False, "scope": "tail", "shown_lines": len(shown),
            "range": f"{utterances[shown[0]]['line_id']}-{utterances[shown[-1]]['line_id']}" if shown else ""}
    turns, flags = [], []
    if not shown:
        info["reason"] = "the passage has no lines"
        return report, info, turns, flags
    if speakers is None:
        speakers = parse_speakers(request)
    listed = "" if "Speakers:" in (request or "") or not speakers else (
        " Speakers: " + ", ".join(f"{k} = {e}" for k, e in speakers.items()))
    messages = [
        {"role": "system", "content": ACTION_SYSTEM + ACTION_TAIL_NOTE},
        {"role": "user", "content": (
            f"Meeting lines of {tools.passage_id}:\n\n{action_lines(utterances, shown, labels)}\n\n"
            f"Customer request (use it only for the speaker list): {request}{listed}"
        )},
    ]
    try:
        answer, turns, _ = ask_model(messages, num_ctx, temperature, seed, schema=ACTION_SCHEMA)
        items = parse_items(answer)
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
    kept, counts = valid_items(items, utterances, shown)
    added, duplicates = [], 0
    for task, good, owner in kept:
        if task_is_covered(task, set(good), existing + added):
            duplicates += 1
            continue
        added.append(f"{task} (owner: {clean_owner(owner, speakers, labels)})"
                     + (f" [{', '.join(good)}]" if show_ids else ""))
    last = turns[-1] if turns else {}
    info.update({
        "ran": True, "returned": len(items), "added": len(added), "already_in_report": duplicates,
        "dropped": counts["dropped"], "line_ids_removed": counts["ids_removed"],
        "left_out_no_commitment": counts["weak"],
        "prompt_tokens": last.get("prompt_tokens"), "output_tokens": last.get("output_tokens"),
    })
    flags.append(f"info: tail pass: last {len(shown)} lines ({info['range']}), {len(items)} item(s) returned, "
                 f"{len(added)} added, {duplicates} already in the report, {counts['weak']} left out because no cited "
                 "line has a phrase like 'I'll' or 'you will'")
    if counts["dropped"] or counts["ids_removed"]:
        flags.append(f"action-item pass: {counts['dropped']} item(s) dropped and {counts['ids_removed']} line ID(s) "
                     "removed because they were not in the lines the model was shown")
    return (add_to_section(report, "Action items", added) if added else report), info, turns, flags
