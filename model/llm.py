import ollama

from config import KEEP_ALIVE, MODEL, NUM_THREAD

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

