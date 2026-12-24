import json
import re

import ollama

from config import KEEP_ALIVE, MODEL, NUM_THREAD
from model.prompts import (actions_schema, ACTIONS_SYSTEM, CLOSING_NOTE, opening_schema, OPENING_SYSTEM, schema,
    STYLE, STYLE_REMINDER, SYSTEM, window_note)


EMPTY_NUDGE = "Your last reply was empty. Write your answer for the customer now."
RESERVE = 1500
TOKENS_PER_LINE = 36
MAX_EMPTY_RETRIES = 2
SAMPLING = {"temperature": 0, "seed": 0}


def chat(**kwargs):
    if NUM_THREAD:
        kwargs["options"] = {**kwargs.get("options", {}), "num_thread": NUM_THREAD}
    return ollama.chat(keep_alive=KEEP_ALIVE, **kwargs)


def ask_model(messages, num_ctx, schema=None, on_text=None):
    retries = 0
    extra = {"format": schema} if schema else {}
    while True:
        answer = ""
        for piece in chat(
            model=MODEL,
            messages=messages,
            stream=True,
            options={"num_ctx": num_ctx, **SAMPLING},
            **extra,
        ):
            text = getattr(getattr(piece, "message", None), "content", None) or ""
            if text:
                answer += text
                if on_text:
                    on_text(answer)
        if answer.strip() or retries >= MAX_EMPTY_RETRIES:
            return answer
        retries += 1
        messages = messages + [{"role": "user", "content": EMPTY_NUDGE}]


SCHEMA_ERROR = re.compile(r"schema|grammar|format", re.IGNORECASE)
SIZE_LIMITS = ("maxLength", "minItems", "maxItems")



def without_limits(shape):
    if isinstance(shape, list):
        return [without_limits(item) for item in shape]
    if not isinstance(shape, dict):
        return shape
    return {key: without_limits(value) for key, value in shape.items() if key not in SIZE_LIMITS}


def ask_minutes(messages, num_ctx, shape, on_text=None):
    try:
        return ask_model(messages, num_ctx, schema=shape, on_text=on_text)
    except Exception as exc:
        if not SCHEMA_ERROR.search(str(exc)):
            raise
        return ask_model(messages, num_ctx, schema=without_limits(shape), on_text=on_text)


def parse_answer(answer):
    data = json.loads(answer)
    if not isinstance(data, dict):
        raise ValueError("the answer is not a JSON object")
    out = {key: (data.get(key) if isinstance(data.get(key), list) else []) for key in
           ("speakers", "opening", "main_topics", "topics", "actions", "closing")}
    out["chair"] = data.get("chair") if isinstance(data.get("chair"), str) else ""
    return out


def answered(messages, num_ctx, shape, live, first, last):
    if live:
        live.part()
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


def write_opening(passage, first, last, body, letters, labels, invitees, ask_chair, num_ctx, live):
    listed = f"Invited people: {', '.join(invitees)}.\n" if invitees else ""
    who = f"Name these speakers: {', '.join('Speaker ' + x for x in letters)}.\n" if letters else ""
    messages = [
        {"role": "system", "content": OPENING_SYSTEM + STYLE},
        {"role": "user", "content": meeting_lines(passage, first, last, body) + listed + who
                                    + "Customer request: write the opening of the minutes."},
    ]
    return answered(messages, num_ctx, opening_schema(letters, labels, invitees, ask_chair), live, first, last)


def write_part(passage, first, last, body, number, blocks, labels, legend, num_ctx, live, written=None, main_topics=()):
    listed = f"Main topics: {'; '.join(main_topics)}.\n" if main_topics else ""
    messages = [
        {"role": "system", "content": SYSTEM + STYLE + window_note(number, blocks, written or {}) + legend},
        {"role": "user", "content": meeting_lines(passage, first, last, body) + listed
                                    + f"Customer request: write the discussion of this meeting.\n{STYLE_REMINDER}"},
    ]
    return answered(messages, num_ctx, schema(labels, main_topics), live, first, last)


def write_actions(passage, first, last, body, legend, closing, num_ctx, live):
    wanted = "the action items and the closing" if closing else "the action items"
    messages = [
        {"role": "system", "content": ACTIONS_SYSTEM + (CLOSING_NOTE if closing else "") + legend},
        {"role": "user", "content": meeting_lines(passage, first, last, body)
                                    + f"Customer request: write {wanted} of this meeting."},
    ]
    return answered(messages, num_ctx, actions_schema(closing), live, first, last)
