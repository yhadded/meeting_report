"""The agent loop: the model asks for tools, the program checks and runs them, the results go back, and the model is called
again until it stops asking.

    model call (with tools=)  ->  tool_calls?  ->  toolbox.call(...) for each  ->  "tool" messages  ->  model call ...

The loop knows nothing about meetings. It needs a toolbox with `.schemas`, `.call(name, arguments)` -> (text, record) and
whatever the caller wants to check when the model says it is done."""
import json
import re

from config import MODEL
from model import llm

NUDGES = 1       # times the loop may send the model back to work when it says it is done too early
IDLE_LIMIT = 3   # replies in a row whose tool calls bring nothing new: the model is going round in circles


def requested_calls(message):
    """[(name, arguments, from_text)] the model asked for. Some small models write the call as JSON in their text instead of
    using the tool-call format; that text is read as a call too, and marked."""
    calls = [(call.function.name, call.function.arguments, False) for call in (getattr(message, "tool_calls", None) or [])]
    if calls:
        return calls
    text = getattr(message, "content", None) or ""
    text = re.sub(r"</?tool_call>", " ", text)
    decoder, found, i = json.JSONDecoder(), [], 0
    while True:
        i = text.find("{", i)
        if i < 0:
            return found
        try:
            data, end = decoder.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        i = end
        if isinstance(data, dict) and isinstance(data.get("name"), str) and "arguments" in data:
            found.append((data["name"], data["arguments"], True))


def run_agent(messages, toolbox, num_ctx, temperature, seed, max_steps, check=None, on_step=None):
    """Let the model use the toolbox until it stops asking for tools.

    messages: the conversation so far (system and first user message).
    max_steps: the most model calls. check(): called when the model stops asking; it returns a message to send the model back
    to work, or None to accept that it is done. on_step(record): called after every tool call.
    Returns {'messages': the whole conversation, 'steps': the records, 'model_calls': n, 'stopped': why it ended}."""
    messages, steps, model_calls, nudges, idle = list(messages), [], 0, 0, 0
    stopped = "step limit"
    while model_calls < max_steps:
        try:
            reply = llm.chat(model=MODEL, messages=messages, tools=toolbox.schemas,
                             options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed})
        except Exception as exc:
            if "support tools" in str(exc).lower():
                raise RuntimeError(f"The model {MODEL} cannot use tools in this version of Ollama. Update Ollama, or choose "
                                   f"the chatbot method.") from exc
            raise
        model_calls += 1
        message = reply.message
        calls = requested_calls(message)
        from_text = any(c[2] for c in calls)
        messages.append({"role": "assistant", "content": "" if from_text else (message.content or ""),
                         **({"tool_calls": [{"function": {"name": n, "arguments": a if isinstance(a, dict) else {}}}
                                            for n, a, _ in calls]} if calls else {})})
        if not calls:
            nudge = check() if check and nudges < NUDGES else None
            if nudge is None:
                stopped = "the model said it was done"
                break
            nudges += 1
            steps.append({"tool": "(program)", "arguments": {}, "ok": True, "new": True, "summary": "sent back to read more"})
            messages.append({"role": "user", "content": nudge})
            continue
        brought_something = False
        for name, arguments, was_text in calls:
            text, record = toolbox.call(name, arguments)
            record["from_text"] = was_text
            steps.append(record)
            messages.append({"role": "tool", "tool_name": name, "content": text})
            brought_something = brought_something or record["new"]
            if on_step:
                on_step(record)
        idle = 0 if brought_something else idle + 1
        if idle >= IDLE_LIMIT:
            stopped = "the model repeated itself"
            break
    return {"messages": messages, "steps": steps, "model_calls": model_calls, "stopped": stopped}
