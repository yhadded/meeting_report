"""The agent reads one part of a meeting with tools.

The prompt tells it only how many lines there are and who spoke. It decides what to read, search or look up, asks for it
with tool calls, and gets the answers back, until it says READY. What it was given is what the minutes are written from."""
import math

from model.agent import run_agent
from model.llm import RESERVE, TOKENS_PER_LINE
from model.prompts import AGENT_PART, AGENT_START, AGENT_SYSTEM
from tools.toolbox import MAX_READ, TOOLS, Toolbox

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
