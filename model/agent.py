import json
import math
import re
import time

from config import MODEL
from model import llm
from model.llm import RESERVE, TOKENS_PER_LINE
from model.prompts import AGENT_PART, AGENT_START, AGENT_SYSTEM
from tools.toolbox import MAX_READ, TOOLS, Toolbox

NUDGES = 1
IDLE_LIMIT = 3
REPLY_TOKENS = 200


def requested_calls(message):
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


def run_agent(messages, toolbox, num_ctx, max_steps, check=None, on_step=None, on_wait=None):
    messages, steps, model_calls, nudges, idle, seconds, tokens = list(messages), [], 0, 0, 0, 0.0, 0
    stopped = "step limit"
    while model_calls < max_steps:
        if on_wait:
            on_wait(model_calls + 1)
        began = time.monotonic()
        try:
            reply = llm.chat(model=MODEL, messages=messages, tools=toolbox.schemas,
                             options={"num_ctx": num_ctx, **llm.SAMPLING,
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
            if key in asked:
                messages.append({"role": "tool", "tool_name": name, "content": "Same call as one above in this reply: not run again."})
                continue
            asked.add(key)
            text, record = toolbox.call(name, arguments)
            record["from_text"] = was_text
            first = len(asked) == 1
            record["seconds"], record["tokens"] = (took, written) if first else (None, None)
            if first and (written or 0) >= REPLY_TOKENS // 2 and content:
                record["text"] = content[:160]
            steps.append(record)
            messages.append({"role": "tool", "tool_name": name, "content": text})
            brought_something = brought_something or record["new"]
            if on_step:
                on_step(record)
        if toolbox.complete():
            stopped = "it had read everything"
            break
        idle = 0 if brought_something else idle + 1
        if idle >= IDLE_LIMIT:
            stopped = "the model repeated itself"
            break
    return {"messages": messages, "steps": steps, "model_calls": model_calls, "seconds": round(seconds, 1),
            "tokens": tokens, "stopped": stopped}


CONTEXT_FOR_TOOLS = 2200


def line_budget(num_ctx):
    return max(40, (num_ctx - RESERVE - CONTEXT_FOR_TOOLS) // TOKENS_PER_LINE)


def describe(record):
    arguments = record.get("arguments")
    if isinstance(arguments, dict):
        order = list(TOOLS.get(record["tool"], {}).get("args", {}))
        keys = sorted(arguments, key=lambda k: order.index(k) if k in order else len(order))
        inside = ", ".join(f"{k}={arguments[k]}" for k in keys)
    else:
        inside = str(arguments)
    return f"{record['tool']}({inside})"


def investigate(passage, start, end, number, total, labels, legend, info, num_ctx, progress=None):
    utterances = passage["utterances"]
    first, last = start + 1, end
    count = last - first + 1
    toolbox = Toolbox(utterances, first, last, labels, info, line_budget(num_ctx))
    part = AGENT_PART.format(number=number, total=total, first=first, last=last) if total > 1 else ""
    messages = [
        {"role": "system", "content": AGENT_SYSTEM + legend},
        {"role": "user", "content": AGENT_START.format(passage_id=passage["passage_id"], count=count, first=first, last=last,
                                                       part=part, info=toolbox.meeting_info())},
    ]
    where = f"part {number} of {total}: " if total > 1 else ""
    latest = [""]
    max_steps = 10 + 2 * math.ceil(count / MAX_READ)

    def on_step(record):
        latest[0] = describe(record)

    def on_wait(n):
        if progress:
            after = f" after {latest[0]}" if latest[0] else ""
            progress(len(toolbox.seen), count, f"Agent, {where}waiting for the model, call {n} (at most {max_steps}){after}")

    if progress:
        progress(0, count, f"The agent is deciding what to read{' (' + where.strip(': ') + ')' if where else ''}")
    run = run_agent(messages, toolbox, num_ctx, max_steps=max_steps, check=toolbox.unread_message,
                    on_step=on_step, on_wait=on_wait)
    trace = {"part": number, "lines": [first, last], "read": len(toolbox.seen), "of": count, "model_calls": run["model_calls"],
             "seconds": run["seconds"], "tokens": run["tokens"], "stopped": run["stopped"], "steps": run["steps"]}
    return toolbox, run, trace
