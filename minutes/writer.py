"""The call to the model that writes the minutes."""
import json
import re

from model.llm import ask_model, ask_model_stream
from model.prompts import schema, STYLE, STYLE_REMINDER, SYSTEM, window_note


SCHEMA_ERROR = re.compile(r"schema|grammar|format", re.IGNORECASE)   # Ollama refused the length limits in the schema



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



def write_part(passage, first, last, body, number, total, legend, num_ctx, temperature, seed, live, facts=""):
    """One model call that writes the minutes from the lines in `body`. Returns what the model wrote, as data."""
    messages = [
        {"role": "system", "content": SYSTEM + STYLE + window_note(number, total) + legend},
        {"role": "user", "content": f"Meeting lines {first} to {last} of {passage['passage_id']}:\n\n{body}\n\n{facts}"
                                    "Customer request: write the minutes of this meeting."
                                    + f"\n{STYLE_REMINDER}"},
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
