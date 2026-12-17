import ollama

from config import KEEP_ALIVE, MODEL


EMPTY_NUDGE = "Your last reply was empty. Write your answer for the customer now."

RESERVE = 1500
TOKENS_PER_LINE = 36
MAX_EMPTY_RETRIES = 2


def chat(**kwargs):
    return ollama.chat(keep_alive=KEEP_ALIVE, **kwargs)


def turn_record(response, text):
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


def tag(turns, step):
    for turn in turns:
        turn["step"] = step
    return turns


def ask_model(messages, num_ctx, temperature, seed, schema=None):
    turns, retries = [], 0
    extra = {"format": schema} if schema else {}
    while True:
        response = chat(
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


class _NoStats:
    """Stands in for the last piece of a stream that never came."""
    prompt_eval_count = None


def ask_model_stream(messages, num_ctx, temperature, seed, schema=None, on_text=None):
    """Like ask_model, but the answer is read while the model writes it: on_text(the text so far) is called for every piece."""
    turns, retries = [], 0
    extra = {"format": schema} if schema else {}
    while True:
        answer, last = "", None
        for piece in chat(
            model=MODEL,
            messages=messages,
            stream=True,
            options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
            **extra,
        ):
            last = piece
            text = getattr(getattr(piece, "message", None), "content", None) or ""
            if text:
                answer += text
                if on_text:
                    on_text(answer)
        turns.append(turn_record(last if last is not None else _NoStats(), answer))
        if answer.strip() or retries >= MAX_EMPTY_RETRIES:
            return answer, turns, retries
        retries += 1
        messages = messages + [{"role": "user", "content": EMPTY_NUDGE}]


def needs_parts(n_lines, num_ctx):
    return TOKENS_PER_LINE * n_lines + 600 + RESERVE > num_ctx
