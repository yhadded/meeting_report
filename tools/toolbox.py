import json
import re
from collections.abc import Mapping
from datetime import date

from meeting.dates import long_day
from meeting.transcript import line_text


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

    def evidence(self):
        return evidence_text(self.utterances, self.seen, self.labels)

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
