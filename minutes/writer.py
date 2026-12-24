import json
import re

from model.llm import ask_model
from model.prompts import (ACTIONS_SYSTEM, actions_schema, CLOSING_NOTE, OPENING_SYSTEM, opening_schema, schema, STYLE,
                           STYLE_REMINDER, SYSTEM, window_note)


SCHEMA_ERROR = re.compile(r"schema|grammar|format", re.IGNORECASE)



def ask_minutes(messages, num_ctx, shape, on_text=None):
    try:
        return ask_model(messages, num_ctx, schema=shape(False), on_text=on_text)
    except Exception as exc:
        if not SCHEMA_ERROR.search(str(exc)):
            raise
        return ask_model(messages, num_ctx, schema=shape(True), on_text=on_text)


def parse_answer(answer):
    data = json.loads(answer)
    if not isinstance(data, dict):
        raise ValueError("the answer is not a JSON object")
    out = {key: (data.get(key) if isinstance(data.get(key), list) else []) for key in
           ("speakers", "opening", "topics", "actions", "closing")}
    out["chair"] = data.get("chair") if isinstance(data.get("chair"), str) else ""
    return out


def answered(messages, num_ctx, shape, live, number, total, first, last):
    if live:
        live.part(number, total)
    answer = ask_minutes(messages, num_ctx, shape, live.text if live else None)
    try:
        data = parse_answer(answer)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"the model's answer for lines {first}-{last} could not be read ({exc})") from exc
    if live:
        live.finish(data)
    return data


def meeting_lines(passage, first, last, body):
    return f"Meeting lines {first} to {last} of {passage['passage_id']}:\n\n{body}\n\n"


def write_opening(passage, first, last, body, letters, labels, invitees, ask_chair, num_ctx, live, number, total):
    listed = f"Invited people: {', '.join(invitees)}.\n" if invitees else ""
    who = f"Name these speakers: {', '.join('Speaker ' + x for x in letters)}.\n" if letters else ""
    messages = [
        {"role": "system", "content": OPENING_SYSTEM + STYLE},
        {"role": "user", "content": meeting_lines(passage, first, last, body) + listed + who
                                    + "Customer request: write the opening of the minutes."},
    ]
    return answered(messages, num_ctx, lambda plain: opening_schema(letters, labels, invitees, ask_chair, plain),
                    live, number, total, first, last)


def write_part(passage, first, last, body, number, blocks, labels, legend, num_ctx, live, step, total, written=None):
    messages = [
        {"role": "system", "content": SYSTEM + STYLE + window_note(number, blocks, written or {}) + legend},
        {"role": "user", "content": meeting_lines(passage, first, last, body)
                                    + f"Customer request: write the discussion of this meeting.\n{STYLE_REMINDER}"},
    ]
    return answered(messages, num_ctx, lambda plain: schema(labels, plain), live, step, total, first, last)


def write_actions(passage, first, last, body, legend, closing, num_ctx, live, number, total):
    wanted = "the action items and the closing" if closing else "the action items"
    messages = [
        {"role": "system", "content": ACTIONS_SYSTEM + (CLOSING_NOTE if closing else "") + legend},
        {"role": "user", "content": meeting_lines(passage, first, last, body)
                                    + f"Customer request: write {wanted} of this meeting."},
    ]
    return answered(messages, num_ctx, lambda plain: actions_schema(closing, plain), live, number, total, first, last)
