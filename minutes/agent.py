"""The agent reads one part of a meeting with tools.

The prompt tells it only how many lines there are and who spoke. It decides what to read, search or look up, asks for it
with tool calls, and gets the answers back, until it says READY. What it was given is what the minutes are written from."""
import math
import time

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
    where = f"part {number} of {total}: " if total > 1 else ""
    program_steps, program_seconds = [], 0.0

    # When the full part fits the model context, run the deterministic evidence tools
    # directly. This avoids spending one Ollama round-trip per 60-line read.
    if count <= toolbox.budget:
        began = time.monotonic()
        info_text, info_record = toolbox.call("get_meeting_info", {})
        info_record.update(seconds=0, tokens=0, source="program")
        program_steps.append(info_record)
        for chunk_start in range(first, last + 1, MAX_READ):
            chunk_end = min(chunk_start + MAX_READ - 1, last)
            _, record = toolbox.call("read_lines", {"start": chunk_start, "end": chunk_end})
            record.update(seconds=0, tokens=0, source="program")
            program_steps.append(record)
            if progress:
                progress(len(toolbox.seen), count, f"Preparing transcript evidence ({where.strip()})")
        for name, pending_attr in (("find_commitments", "tasks_more_from"),
                                   ("find_decisions", "decisions_more_from")):
            scan_start = first
            while scan_start <= last:
                _, record = toolbox.call(name, {"start": scan_start, "end": last})
                record.update(seconds=0, tokens=0, source="program")
                program_steps.append(record)
                pending = getattr(toolbox, pending_attr)
                if not pending or pending <= scan_start:
                    break
                scan_start = pending
        program_seconds = round(time.monotonic() - began, 2)
        evidence = toolbox.evidence()
        notes = toolbox.notes()
        preloaded = (
            f"PRELOADED EVIDENCE for meeting {passage['passage_id']} (lines {first}-{last}, {count} lines). "
            "The program has already retrieved the meeting information, read every transcript line in order, "
            "and checked the full part for task and decision candidates. Do not repeat get_meeting_info, "
            "read_lines, find_commitments, or find_decisions. Use only the evidence below. "
            "Resolve a date phrase only when needed; use search_transcript only if you need to locate context. "
            "When finished, reply READY.\n\nMEETING INFORMATION\n" + info_text +
            "\n\nCOMPLETE TRANSCRIPT EVIDENCE\n" + evidence +
            "\n\nTASK AND DECISION CANDIDATES\n" + ("\n".join(notes) if notes else "No candidate notes.")
        )
        user_message = preloaded
    else:
        user_message = AGENT_START.format(passage_id=passage["passage_id"], count=count, first=first, last=last,
                                          part=part)
    messages = [
        {"role": "system", "content": AGENT_SYSTEM + legend},
        {"role": "user", "content": user_message},
    ]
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
             "seconds": run["seconds"], "program_seconds": program_seconds, "tokens": run["tokens"],
             "stopped": run["stopped"], "steps": program_steps + run["steps"]}
    return toolbox, run, trace
