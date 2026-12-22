"""The agent loop: the model asks for tools, the program checks and runs them, the results go back, and the model is called
again until it stops asking.

    model call (with tools=)  ->  tool_calls?  ->  toolbox.call(...) for each  ->  "tool" messages  ->  model call ...

The loop knows nothing about meetings. It needs a toolbox with `.schemas`, `.call(name, arguments)` -> (text, record) and
whatever the caller wants to check when the model says it is done.

investigate() runs that loop for one part of a meeting. What the model was given is what the minutes are written from.
"""
import json
import math
import re
import time

from config import MODEL
from model import llm
from model.llm import RESERVE, TOKENS_PER_LINE
from model.prompts import AGENT_PART, AGENT_START, AGENT_SYSTEM
from tools.toolbox import MAX_READ, TOOLS, Toolbox

NUDGES = 1       # times the loop may send the model back to work when it says it is done too early
IDLE_LIMIT = 3   # replies in a row whose tool calls bring nothing new: the model is going round in circles
REPLY_TOKENS = 200  # the most the model may write in one reply: a tool call is about 30 tokens, so more is prose, and prose is slow
IDLE_DONE = 2    # the same, when the toolbox has given everything it can: more calls can only repeat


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


def run_agent(messages, toolbox, num_ctx, temperature, seed, max_steps, check=None, on_step=None, on_wait=None):
    """Let the model use the toolbox until it stops asking for tools.

    messages: the conversation so far (system and first user message).
    max_steps: the most model calls. check(): called when the model stops asking; it returns a message to send the model back
    to work, or None to accept that it is done. on_step(record): called after every tool call. on_wait(n): called before
    model call n. Every record has 'seconds' and 'tokens': what the model call that asked for it took and wrote (on the first
    call of a reply only). Returns {'messages': the whole conversation, 'steps': the records, 'model_calls': n, 'seconds':
    the time the model calls took in all, 'tokens': what it wrote in all, 'stopped': why it ended}."""
    messages, steps, model_calls, nudges, idle, seconds, tokens = list(messages), [], 0, 0, 0, 0.0, 0
    stopped = "step limit"
    while model_calls < max_steps:
        if on_wait:
            on_wait(model_calls + 1)
        began = time.monotonic()
        try:
            reply = llm.chat(model=MODEL, messages=messages, tools=toolbox.schemas,
                             options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed,
                                      "num_predict": REPLY_TOKENS})
        except Exception as exc:
            if "support tools" in str(exc).lower():
                raise RuntimeError(f"The model {MODEL} cannot use tools in this version of Ollama. Update Ollama to a version that supports tool calling.") from exc
            raise
        elapsed = time.monotonic() - began
        took, seconds = round(elapsed, 1), seconds + elapsed
        model_calls += 1
        written = getattr(reply, "eval_count", None)
        tokens += written or 0
        cut = getattr(reply, "done_reason", None) == "length"
        message = reply.message
        calls = requested_calls(message)
        from_text = any(c[2] for c in calls)
        messages.append({"role": "assistant", "content": "" if from_text else (message.content or ""),
                         **({"tool_calls": [{"function": {"name": n, "arguments": a if isinstance(a, dict) else {}}}
                                            for n, a, _ in calls]} if calls else {})})
        if not calls:
            nudge = check() if check and nudges < NUDGES else None
            if nudge is None:
                stopped = (f"the model wrote text instead of asking for a tool (cut at {REPLY_TOKENS} tokens)" if cut
                           else "the model said it was done")
                break
            nudges += 1
            steps.append({"tool": "(program)", "arguments": {}, "ok": True, "new": True, "summary": "sent back to read more",
                          "seconds": took, "tokens": written})
            messages.append({"role": "user", "content": nudge})
            continue
        brought_something = False
        asked, content = set(), (message.content or "").strip()
        for name, arguments, was_text in calls:
            key = (name, json.dumps(arguments, sort_keys=True, default=str))
            if key in asked:      # the same call again in one reply: a model that repeats itself, run once
                messages.append({"role": "tool", "tool_name": name, "content": "Same call as one above in this reply: not run again."})
                continue
            asked.add(key)
            text, record = toolbox.call(name, arguments)
            record["from_text"] = was_text
            first = len(asked) == 1
            record["seconds"], record["tokens"] = (took, written) if first else (None, None)
            if first and (written or 0) >= REPLY_TOKENS // 2 and content:
                record["text"] = content[:160]       # what a long reply held, to see why it was long
            steps.append(record)
            messages.append({"role": "tool", "tool_name": name, "content": text})
            brought_something = brought_something or record["new"]
            if on_step:
                on_step(record)
        # everything was read and looked for, and there is no date to work out: another call could bring nothing new
        if toolbox.complete() and not any(s["function"]["name"] == "resolve_date" for s in toolbox.schemas):
            stopped = "it had read everything and looked for tasks and decisions"
            break
        idle = 0 if brought_something else idle + 1
        if idle >= (IDLE_DONE if toolbox.complete() else IDLE_LIMIT):
            stopped = "it had everything and only repeated itself" if toolbox.complete() else "the model repeated itself"
            break
    return {"messages": messages, "steps": steps, "model_calls": model_calls, "seconds": round(seconds, 1),
            "tokens": tokens, "stopped": stopped}


CONTEXT_FOR_TOOLS = 2200    # tokens kept for the tool schemas, the prompt and the calls, besides the lines


def line_budget(num_ctx):
    """The most lines an agent can be given: they stay in its context, next to the tools and the answer it has to write."""
    return max(40, (num_ctx - RESERVE - CONTEXT_FOR_TOOLS) // TOKENS_PER_LINE)


def describe(record):
    """'read_lines(start=1, end=60)': the arguments in the order the tool lists them."""
    arguments = record.get("arguments")
    if isinstance(arguments, dict):
        order = list(TOOLS.get(record["tool"], {}).get("args", {}))
        keys = sorted(arguments, key=lambda k: order.index(k) if k in order else len(order))
        inside = ", ".join(f"{k}={arguments[k]}" for k in keys)
    else:
        inside = str(arguments)
    return f"{record['tool']}({inside})"


def investigate(passage, start, end, number, total, labels, legend, info, num_ctx, temperature, seed, progress=None):
    """One agent reads the lines start..end-1 (counted from 0) of the meeting. Returns (toolbox, run, trace of the part)."""
    utterances = passage["utterances"]
    first, last = start + 1, end                      # line numbers, from 1
    count = last - first + 1
    toolbox = Toolbox(utterances, first, last, labels, info, line_budget(num_ctx))
    part = AGENT_PART.format(number=number, total=total, first=first, last=last) if total > 1 else ""
    messages = [
        {"role": "system", "content": AGENT_SYSTEM + legend},
        {"role": "user", "content": AGENT_START.format(passage_id=passage["passage_id"], count=count, first=first, last=last,
                                                       part=part)},
    ]
    where = f"part {number} of {total}: " if total > 1 else ""
    if not any(s["function"]["name"] == "resolve_date" for s in toolbox.schemas):
        messages[0]["content"] += " The date of this meeting is not known, so resolve_date is not offered: write dates as they were said."

    latest = [""]       # the tool the model last asked for, for the waiting label
    max_steps = 10 + 2 * math.ceil(count / MAX_READ)

    def on_step(record):
        latest[0] = describe(record)

    def on_wait(n):
        if progress:
            after = f" after {latest[0]}" if latest[0] else ""
            progress(len(toolbox.seen), count, f"Agent, {where}waiting for the model, call {n} (at most {max_steps}){after}")

    if progress:
        progress(0, count, f"The agent is deciding what to read{' (' + where.strip(': ') + ')' if where else ''}")
    run = run_agent(messages, toolbox, num_ctx, temperature, seed, max_steps=max_steps, check=toolbox.unread_message,
                    on_step=on_step, on_wait=on_wait)
    trace = {"part": number, "lines": [first, last], "read": len(toolbox.seen), "of": count, "model_calls": run["model_calls"],
             "seconds": run["seconds"], "tokens": run["tokens"], "stopped": run["stopped"], "steps": run["steps"]}
    return toolbox, run, trace
