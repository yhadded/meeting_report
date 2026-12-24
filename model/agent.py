import json
import math
import re
import time
from collections.abc import Mapping
from datetime import date

from config import MODEL
from meeting.dates import long_day
from meeting.transcript import line_text
from model import llm
from model.llm import RESERVE, TOKENS_PER_LINE
from model.prompts import AGENT_PART, AGENT_START, AGENT_SYSTEM


MAX_READ = 120

TOOLS = {
    "read_lines": {
        "does": f"Read lines of the transcript, in order, with the speaker of each line. At most {MAX_READ} lines per call.",
        "args": {"start": ("integer", "number of the first line to read", True),
                 "end": ("integer", "number of the last line to read", True)},
    },
}



class ToolError(Exception):
    pass



def schemas():
    return [{"type": "function", "function": {
        "name": name,
        "description": spec["does"],
        "parameters": {"type": "object",
                       "properties": {arg: {"type": kind, "description": what} for arg, (kind, what, _) in spec["args"].items()},
                       "required": [arg for arg, (_, _, required) in spec["args"].items() if required]},
    }} for name, spec in TOOLS.items()]



def whole_number(value, arg):
    if isinstance(value, bool):
        raise ToolError(f"'{arg}' must be a whole number, like 12.")
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        found = re.fullmatch(r"\s*L?0*(\d+)\s*", value)
        if found:
            return int(found.group(1))
    raise ToolError(f"'{arg}' must be a whole number, like 12 (a line number), not {value!r}.")



def evidence_text(utterances, numbers, labels=None):
    out, previous = [], None
    for n in sorted(numbers):
        if previous is not None and n != previous + 1:
            out.append("...")
        out.append(line_text(utterances[n - 1], labels))
        previous = n
    return "\n".join(out)



class Toolbox:

    def __init__(self, utterances, first, last, labels=None, info=None, budget=10**9):
        self.utterances, self.first, self.last = utterances, first, last
        self.labels, self.info, self.budget = labels or {}, info or {}, budget
        self.schemas = schemas()
        self.seen = set()


    def call(self, name, arguments):
        entry = {"tool": name, "arguments": dict(arguments) if isinstance(arguments, Mapping) else arguments,
                 "ok": False, "new": False}
        try:
            args = self.check(name, arguments)
            text, summary, new = getattr(self, "tool_" + name)(**args)
            entry.update(ok=True, new=new)
        except ToolError as exc:
            text = summary = f"error: {exc}"
        entry["summary"] = summary
        return text, entry

    def check(self, name, arguments):
        spec = TOOLS.get(name)
        if spec is None:
            raise ToolError(f"there is no tool called '{name}'. The tools are: {', '.join(TOOLS)}.")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments or "{}")
            except ValueError:
                raise ToolError("the arguments are not valid JSON.")
        arguments = {} if arguments is None else arguments
        if not isinstance(arguments, Mapping):
            raise ToolError("the arguments must be a JSON object, like {\"start\": 1, \"end\": 40}.")
        unknown = [a for a in arguments if a not in spec["args"]]
        if unknown:
            listed = ", ".join(spec["args"]) or "none"
            raise ToolError(f"{name} has no argument {', '.join(map(repr, unknown))}. Its arguments are: {listed}.")
        args = {}
        for arg, (kind, what, required) in spec["args"].items():
            value = arguments.get(arg)
            if value is None or value == "":
                if required:
                    raise ToolError(f"{name} needs the argument '{arg}' ({what}).")
                continue
            args[arg] = whole_number(value, arg)
        return args


    def room(self):
        return max(0, self.budget - len(self.seen))

    def complete(self):
        return not self.unread() or self.room() <= 0

    def unread(self):
        ranges, start = [], None
        for n in range(self.first, self.last + 2):
            missing = n <= self.last and n not in self.seen
            if missing and start is None:
                start = n
            elif not missing and start is not None:
                ranges.append((start, n - 1))
                start = None
        return ranges

    def unread_message(self):
        ranges = self.unread()
        if ranges and self.room() > 0:
            shown = ", ".join(f"{a}-{b}" if a != b else str(a) for a, b in ranges[:6]) + (" ..." if len(ranges) > 6 else "")
            count = sum(b - a + 1 for a, b in ranges)
            return (f"You have not read lines {shown} ({count} lines). The minutes must cover the whole meeting: read them "
                    f"with read_lines, then reply READY.")
        return None

    def give(self, numbers):
        fresh = [n for n in numbers if n not in self.seen][:self.room()]
        self.seen.update(fresh)
        return fresh

    def lines_text(self, numbers):
        return "\n".join(line_text(self.utterances[n - 1], self.labels) for n in numbers)

    def clamp(self, start, end):
        if end < start:
            raise ToolError("'end' must not be smaller than 'start'.")
        if start > self.last or end < self.first:
            raise ToolError(f"you can read lines {self.first} to {self.last} of this meeting. "
                            f"Lines {start} to {end} are not in it.")
        return max(start, self.first), min(end, self.last)


    def meeting_info(self):
        info = self.info
        day = self.meeting_day()
        given = lambda value: value or "not given"
        return "\n".join([
            f"Date of the meeting: {long_day(day) + ' (' + day.isoformat() + ')' if day else 'not given'}",
            f"Time: {given(info.get('time'))}",
            f"Location: {given(info.get('location'))}",
            f"Chair: {given(info.get('chair'))}",
            f"Attendees: {', '.join(info.get('attendees') or []) or 'not given'}",
            f"Apologies: {', '.join(info.get('apologies') or []) or 'none'}",
            f"Speakers: {', '.join(info.get('speakers') or []) or 'not given'}."])

    def meeting_day(self):
        try:
            return date.fromisoformat(self.info.get("date_iso") or "")
        except ValueError:
            return None


    def tool_read_lines(self, start, end):
        if end < start:
            raise ToolError("'end' must not be smaller than 'start'.")
        start, end = self.clamp(start, end)
        note = ""
        if end - start + 1 > MAX_READ:
            end = start + MAX_READ - 1
            note = f" (at most {MAX_READ} lines per call: this is lines {start} to {end}, call again for the rest)"
        wanted = list(range(start, end + 1))
        before = sum(1 for n in wanted if n in self.seen)
        given = self.give(wanted)
        if not given:
            if before < len(wanted):
                return "You have read as many lines as the context of the model allows. Reply READY.", "budget used up", False
            return (f"Lines {start} to {end} were already read. Read lines you have not read yet.",
                    f"lines {start}-{end} already read", False)
        text = f"Lines {start} to {end}{note}:\n{self.lines_text(given)}"
        if before:
            text += f"\n({before} of these lines were read before and are not repeated.)"
        if len(given) < len(wanted) - before:
            text += "\n(The context of the model is full: no more lines can be read. Reply READY.)"
        text += f"\nYou have read {len(self.seen)} of {self.last - self.first + 1} lines."
        return text, f"lines {given[0]}-{given[-1]}: {len(given)} new lines", True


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
