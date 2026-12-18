"""Talking to the model: one call to Ollama, the same call streamed, and whether a meeting fits one prompt."""
import ollama

from config import KEEP_ALIVE, MODEL

EMPTY_NUDGE = "Your last reply was empty. Write your answer for the customer now."
RESERVE = 1500
TOKENS_PER_LINE = 36
MAX_EMPTY_RETRIES = 2


def chat(**kwargs):
    return ollama.chat(keep_alive=KEEP_ALIVE, **kwargs)


def ask_model(messages, num_ctx, temperature, seed, schema=None):
    """The model's answer. An empty answer is asked for again, up to MAX_EMPTY_RETRIES times."""
    retries = 0
    extra = {"format": schema} if schema else {}
    while True:
        response = chat(
            model=MODEL,
            messages=messages,
            options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
            **extra,
        )
        answer = response.message.content or ""
        if answer.strip() or retries >= MAX_EMPTY_RETRIES:
            return answer
        retries += 1
        messages = messages + [{"role": "user", "content": EMPTY_NUDGE}]


def ask_model_stream(messages, num_ctx, temperature, seed, schema=None, on_text=None):
    """Like ask_model, but the answer is read while the model writes it: on_text(the text so far) is called for every piece."""
    retries = 0
    extra = {"format": schema} if schema else {}
    while True:
        answer = ""
        for piece in chat(
            model=MODEL,
            messages=messages,
            stream=True,
            options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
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


def needs_parts(n_lines, num_ctx):
    return TOKENS_PER_LINE * n_lines + 600 + RESERVE > num_ctx
