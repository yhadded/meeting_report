"""The tools the model can call.

A tool is a function of this program. The model never runs anything: it only asks ("read_lines, 1 to 40"). `Toolbox.call`
checks the request, runs the function and gives the result back as text. A request that is not valid (an unknown tool, a
missing or wrong argument, lines that do not exist) comes back as an error message the model can correct, never as a crash.

The transcript is not in the prompt of the agent. Every line it knows, it got from one of these tools."""
import json
import re
from collections.abc import Mapping
from datetime import date

from meeting.dates import DATE_SAID, long_day, resolve_phrase, UnknownPhrase
from meeting.text import ACTION_COMMIT, DECISION_SIGNAL
from meeting.transcript import line_text


MAX_READ = 120    # lines one read_lines call returns

# name -> what the model is told, and its arguments: {name: (type, what it is, required)}
TOOLS = {
    "read_lines": {
        "does": f"Read lines of the transcript, in order, with the speaker of each line. At most {MAX_READ} lines per call.",
        "args": {"start": ("integer", "number of the first line to read", True),
                 "end": ("integer", "number of the last line to read", True)},
    },
}



class ToolError(Exception):
    """A request of the model that cannot be run. The message goes back to the model."""



def schemas():
    """The tools as the JSON schema that goes to the model (the `tools=` of the chat call)."""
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



class Toolbox:
    """The tools, and what the agent has been given so far. It may read the lines `first` to `last` (line numbers, from 1);
    `budget` is the most lines it may be given in all, so that what it reads still fits the context of the model."""

    def __init__(self, utterances, first, last, labels=None, info=None, budget=10**9):
        self.utterances, self.first, self.last = utterances, first, last
        self.labels, self.info, self.budget = labels or {}, info or {}, budget
        self.schemas = schemas()
        self.seen = set()          # numbers of the lines given to the model so far
        self.facts = []            # date phrases that were said, worked out from the date of the meeting
        self.tasks = set()         # numbers of the lines where somebody may be taking on or giving a task
        self.decisions = set()     # numbers of the lines where a decision may have been made

    # -- the request, checked and run --------------------------------------------------------------------------------

    def call(self, name, arguments):
        """Run one request of the model. Returns (the text for the model, a record of it for the trace)."""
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

    # -- what the agent has been given -------------------------------------------------------------------------------

    def room(self):
        return max(0, self.budget - len(self.seen))

    def complete(self):
        """Every line that fits was read: what is asked after this brings nothing new."""
        return not self.unread() or self.room() <= 0

    def unread(self):
        """The line numbers not given to the model yet, as [(first, last)] ranges."""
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
        """What to tell the model when it says it is done but has not read everything, or None."""
        ranges = self.unread()
        if ranges and self.room() > 0:
            shown = ", ".join(f"{a}-{b}" if a != b else str(a) for a, b in ranges[:6]) + (" ..." if len(ranges) > 6 else "")
            count = sum(b - a + 1 for a, b in ranges)
            return (f"You have not read lines {shown} ({count} lines). The minutes must cover the whole meeting: read them "
                    f"with read_lines, then reply READY.")
        return None

    def evidence(self):
        """The lines the model was given, in order, with '...' where lines were not given."""
        out, previous = [], None
        for n in sorted(self.seen):
            if previous is not None and n != previous + 1:
                out.append("...")
            out.append(line_text(self.utterances[n - 1], self.labels))
            previous = n
        return "\n".join(out)

    def notes(self):
        """Resolved dates, task lines and candidate decision lines for the minutes writer."""
        lines = list(self.facts)
        if self.tasks:
            ids = ", ".join(f"L{n:04d}" for n in sorted(self.tasks))
            lines.append(f"Lines where somebody takes on or is given a task: {ids}. Review them and include every real task in 'actions'.")
        if self.decisions:
            ids = ", ".join(f"L{n:04d}" for n in sorted(self.decisions))
            lines.append(f"Candidate decision lines: {ids}. Review context and include only decisions actually made, not suggestions.")
        return lines

    def give(self, numbers):
        """Mark the lines as given, as many as the budget allows. Returns the numbers that were given."""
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

    # -- what the program does itself --------------------------------------------------------------------------------

    def meeting_info(self):
        """The header of the meeting, for the first message of the agent."""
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

    def scan(self):
        """After the agent has read: find the task lines, the decision lines and the dates in this part of the meeting.
        A task or decision line the agent did not read is added to what it was given. Returns a record for the trace."""
        lines = range(self.first, self.last + 1)
        for found, signal in ((self.tasks, ACTION_COMMIT), (self.decisions, DECISION_SIGNAL)):
            numbers = [n for n in lines if signal.search(self.utterances[n - 1]["text"])]
            self.give(numbers)
            found.update(n for n in numbers if n in self.seen)
        self.resolve_dates()
        return {"tool": "(program)", "arguments": {}, "ok": True, "new": True, "seconds": None, "tokens": None,
                "summary": f"found {len(self.tasks)} task lines, {len(self.decisions)} decision candidates and "
                           f"{len(self.facts)} dates"}

    def resolve_dates(self):
        day = self.meeting_day()
        if day is None:
            return
        for n in sorted(self.seen):
            for found in DATE_SAID.finditer(self.utterances[n - 1]["text"]):
                phrase = found.group(0)
                try:
                    words, _ = resolve_phrase(phrase, day)
                except UnknownPhrase:
                    continue
                fact = f"'{phrase}' means {words}, counted from the meeting on {long_day(day)}."
                if fact not in self.facts:
                    self.facts.append(fact)

    # -- the tool ----------------------------------------------------------------------------------------------------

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
