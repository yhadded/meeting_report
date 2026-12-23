import json
import re

from model.llm import ask_model
from model.prompts import ACTIONS_SYSTEM, actions_schema, schema, STYLE, STYLE_REMINDER, SYSTEM, window_note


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
    return {key: (data.get(key) if isinstance(data.get(key), list) else []) for key in
            ("opening", "topics", "actions", "closing")}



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


def write_part(passage, first, last, body, number, total, legend, num_ctx, live, titles=(), points=()):
    messages = [
        {"role": "system", "content": SYSTEM + STYLE + window_note(number, total, titles, points) + legend},
        {"role": "user", "content": meeting_lines(passage, first, last, body)
                                    + f"Customer request: write the minutes of this meeting.\n{STYLE_REMINDER}"},
    ]
    return answered(messages, num_ctx, lambda plain: schema(plain, number, total), live, number, total, first, last)


def write_actions(passage, first, last, body, legend, num_ctx, live, number, total):
    messages = [
        {"role": "system", "content": ACTIONS_SYSTEM + legend},
        {"role": "user", "content": meeting_lines(passage, first, last, body)
                                    + "Customer request: write the action items of this meeting."},
    ]
    return answered(messages, num_ctx, actions_schema, live, number, total, first, last)
