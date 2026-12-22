"""The tools the model can call.

A tool is a function of this program. The model never runs anything: it only asks ("read_lines, 1 to 40"). `Toolbox.call`
checks the request, runs the function and gives the result back as text. A request that is not valid (an unknown tool, a
missing or wrong argument, lines that do not exist) comes back as an error message the model can correct, never as a crash.

The transcript is not in the prompt of the agent. Every line it knows, it got from one of these tools."""
import json
import re
from calendar import monthrange
from collections.abc import Mapping
from datetime import date, timedelta

from tools.text import ACTION_COMMIT, DECISION_SIGNAL, stems
from tools.transcript import line_text

MAX_READ = 120    # lines one read_lines call returns
MAX_HITS = 8      # lines one search returns
MAX_TASKS = 30    # lines find_commitments returns in one call
MAX_DECISIONS = 30  # candidate lines find_decisions returns in one call

# name -> what the model is told, and its arguments: {name: (type, what it is, required)}
TOOLS = {
    "get_meeting_info": {
        "does": "The date, time, place, chair and attendees of the meeting, and how many lines the transcript has. "
                "Call it first.",
        "args": {},
    },
    "read_lines": {
        "does": f"Read lines of the transcript, in order, with the speaker of each line. At most {MAX_READ} lines per call.",
        "args": {"start": ("integer", "number of the first line to read", True),
                 "end": ("integer", "number of the last line to read", True)},
    },
    "search_transcript": {
        "does": f"Find the lines that contain some words, for example to see where a topic or a name comes up. "
                f"Returns at most {MAX_HITS} lines.",
        "args": {"query": ("string", "the words to look for, like 'budget' or 'deadline report'", True)},
    },
    "find_commitments": {
        "does": "Find the lines where a speaker takes on a task or asks somebody to do one ('I will', 'can you', 'please'). "
                "Use it on the whole meeting to check that no task was missed. A long list continues in the next call.",
        "args": {"start": ("integer", "first line to look in (default: the first line)", False),
                 "end": ("integer", "last line to look in (default: the last line)", False)},
    },
    "find_decisions": {
        "does": "Find candidate lines where a decision may have been made: for example, something was agreed, decided, "
                "approved, rejected, selected, confirmed or postponed. These are candidates, not guaranteed decisions; "
                "read the surrounding lines and include only decisions the meeting actually made. A long list continues "
                "in the next call.",
        "args": {"start": ("integer", "first line to look in (default: the first line)", False),
                 "end": ("integer", "last line to look in (default: the last line)", False)},
    },
    "resolve_date": {
        "does": "Turn a date phrase that was said in the meeting, without a month (a weekday, for example), into the real "
                "date, counted from the date of the meeting. A date said with its day and month needs no call.",
        "args": {"phrase": ("string", "the date phrase exactly as it was said in the meeting", True)},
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


def short_text(value, arg):
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"'{arg}' must be some words.")
    return " ".join(value.split())[:200]


# ----------------------------------------------------------------------------------------------------------------------
# Dates: 'next Friday' counted from the date of the meeting.
# ----------------------------------------------------------------------------------------------------------------------

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
               "december"]
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                "nine": 9, "ten": 10, "twelve": 12}
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9,
            "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14, "fifteenth": 15, "sixteenth": 16,
            "seventeenth": 17, "eighteenth": 18, "nineteenth": 19, "twentieth": 20, "thirtieth": 30}
ORDINAL_WORDS = r"(?:(?:twenty|thirty) (?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth)|" + "|".join(ORDINALS) + ")"
MONTH_WORDS = "|".join(m[:3] + r"[a-z]*" for m in MONTH_NAMES)
SUPPORTED = ("today, tomorrow, yesterday, a weekday (Friday, next Friday), next week, end of the week / month / year, "
             "the end of a month (end of January), in N days / weeks / months, or a date like 15 January or "
             "the thirty first of January")


def ordinal_number(words):
    """'thirty first' -> 31, 'ninth' -> 9"""
    parts = words.split()
    return {"twenty": 20, "thirty": 30}[parts[0]] + ORDINALS[parts[1]] if len(parts) == 2 else ORDINALS[parts[0]]


def spoken_numbers(text):
    """A day said in words next to a month becomes digits: 'thirty first of january' -> '31 of january'."""
    text = re.sub(rf"\b({ORDINAL_WORDS}) (?=(?:of )?(?:{MONTH_WORDS})\b)", lambda m: f"{ordinal_number(m.group(1))} ", text)
    return re.sub(rf"\b({MONTH_WORDS}) ({ORDINAL_WORDS})\b", lambda m: f"{m.group(1)} {ordinal_number(m.group(2))}", text)


def phrase_key(text):
    """A date phrase or a line of the meeting, so that 'the fifteenth of January' and '15 January' are the same words."""
    text = spoken_numbers(re.sub(r"[^a-z0-9 ]", " ", text.lower()))
    text = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", text)
    return " ".join(w for w in text.split() if w not in ("the", "on", "by", "before", "until", "till", "at", "of", "coming", "upcoming"))


def month_end(month_number, today):
    """The last day of that month, in the year in which it is next (or just was: up to 60 days ago)."""
    found = date(today.year, month_number, monthrange(today.year, month_number)[1])
    return found if (found - today).days >= -60 else date(today.year + 1, month_number, monthrange(today.year + 1, month_number)[1])


def long_day(day):
    return f"{day.strftime('%A')} {day.day} {day.strftime('%B %Y')}"


def add_months(day, months):
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def resolve_phrase(phrase, today):
    """(what the phrase means in words, ISO date or '') counted from the day `today`."""
    text = re.sub(r"[^a-z0-9 ]", " ", phrase.lower())
    text = re.sub(r"\b(?:the|on|by|before|until|till|at|coming|upcoming)\b", " ", text)
    text = spoken_numbers(" ".join(text.split()))
    monday = today - timedelta(days=today.weekday())
    exact = lambda day: (long_day(day), day.isoformat())

    if text in ("today", "tonight", "this morning", "this afternoon", "this evening"):
        return exact(today)
    if text == "tomorrow":
        return exact(today + timedelta(days=1))
    if text == "yesterday":
        return exact(today - timedelta(days=1))
    if text == "day after tomorrow":
        return exact(today + timedelta(days=2))
    weekday = re.fullmatch(r"(?:(next|this|last) )?(" + "|".join(WEEKDAYS) + ")", text)
    if weekday:
        which, target = weekday.group(1), WEEKDAYS.index(weekday.group(2))
        if which == "next":
            return exact(monday + timedelta(days=7 + target))      # the weekday of next week
        if which == "last":
            return exact(today - timedelta(days=(today.weekday() - target - 1) % 7 + 1))      # the last one before today
        return exact(today + timedelta(days=(target - today.weekday() - 1) % 7 + 1))   # the next one after today
    if text == "next week":
        following = monday + timedelta(days=7)
        return f"the week of Monday {following.day} {following.strftime('%B %Y')}", following.isoformat()
    if text in ("end of week", "end of this week", "this week"):
        return exact(monday + timedelta(days=4))
    if text == "end of next week":
        return exact(monday + timedelta(days=11))
    if text in ("end of month", "end of this month"):
        return exact(date(today.year, today.month, monthrange(today.year, today.month)[1]))
    if text == "end of next month":
        later = add_months(today, 1)
        return exact(date(later.year, later.month, monthrange(later.year, later.month)[1]))
    if text == "next month":
        later = add_months(today, 1)
        return f"{later.strftime('%B %Y')} (no day given)", ""
    if text in ("end of year", "end of this year"):
        return exact(date(today.year, 12, 31))
    if text == "next year":
        return f"{today.year + 1} (no day given)", ""
    ahead = re.fullmatch(r"in (\d+|" + "|".join(NUMBER_WORDS) + r") (day|week|month)s?", text) or \
        re.fullmatch(r"(\d+|" + "|".join(NUMBER_WORDS) + r") (day|week|month)s? (?:from now|later)", text)
    if ahead:
        count = int(ahead.group(1)) if ahead.group(1).isdigit() else NUMBER_WORDS[ahead.group(1)]
        unit = ahead.group(2)
        return exact(today + timedelta(days=count * (1 if unit == "day" else 7)) if unit != "month" else add_months(today, count))
    month = MONTH_WORDS
    end_of = re.fullmatch(r"end of (" + month + ")", text)
    if end_of:
        return exact(month_end([m[:3] for m in MONTH_NAMES].index(end_of.group(1)[:3]) + 1, today))
    alone = re.fullmatch(r"(?:in )?(" + month + ")", text)
    if alone:
        last_day = month_end([m[:3] for m in MONTH_NAMES].index(alone.group(1)[:3]) + 1, today)
        return f"{last_day.strftime('%B %Y')} (no day given)", ""
    explicit = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)? (?:of )?(" + month + ")", text) or \
        re.fullmatch(r"(" + month + r") (\d{1,2})(?:st|nd|rd|th)?", text)
    if explicit:
        parts = explicit.groups()
        day_text, month_text = (parts[0], parts[1]) if parts[0].isdigit() else (parts[1], parts[0])
        month_number = [m[:3] for m in MONTH_NAMES].index(month_text[:3]) + 1
        try:
            found = date(today.year, month_number, int(day_text))
        except ValueError:
            raise ToolError(f"'{phrase}' is not a real date.")
        if (found - today).days < -60:
            found = date(today.year + 1, month_number, int(day_text))
        return exact(found)
    raise ToolError(f"I cannot work out '{phrase}'. I understand: {SUPPORTED}.")


# ----------------------------------------------------------------------------------------------------------------------
# The toolbox of one reading of a meeting.
# ----------------------------------------------------------------------------------------------------------------------


class Toolbox:
    """The tools, and what the agent has been given so far. It may read the lines `first` to `last` (line numbers, from 1);
    `budget` is the most lines it may be given in all, so that what it reads still fits the context of the model."""

    def __init__(self, utterances, first, last, labels=None, info=None, budget=10**9):
        self.utterances, self.first, self.last = utterances, first, last
        self.labels, self.info, self.budget = labels or {}, info or {}, budget
        # a tool that cannot work is not offered: without the date of the meeting there is no resolve_date
        self.schemas = [s for s in schemas() if s["function"]["name"] != "resolve_date" or self.info.get("date_iso")]
        self.seen = set()          # numbers of the lines given to the model so far
        self.facts = []            # answers of resolve_date, to carry into the writing
        self.tasks = set()         # numbers of the lines find_commitments found
        self.tasks_more_from = None   # find_commitments was cut off: the line from which it has not looked
        self.looked = set()        # numbers of the lines find_commitments has looked at
        self.decisions = set()     # numbers of candidate decision lines returned to the agent
        self.decisions_more_from = None
        self.looked_decisions = set()  # numbers of the lines find_decisions has checked
        self.looked_up = set()     # one-time tools already called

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
        if entry["ok"] and not entry["new"] and self.complete():
            text += "\n(Nothing new: you have read every line and checked for tasks and decisions. If you have what you need, reply READY.)"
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
            args[arg] = whole_number(value, arg) if kind == "integer" else short_text(value, arg)
        return args

    # -- what the agent has been given -------------------------------------------------------------------------------

    def room(self):
        return max(0, self.budget - len(self.seen))

    def complete(self):
        """Everything the tools can give has been given: every line that fits was read and the task lines were looked for
        in the whole part. What is asked after this brings nothing new."""
        lines = range(self.first, self.last + 1)
        return ((not self.unread() or self.room() <= 0)
                and all(n in self.looked for n in lines)
                and all(n in self.looked_decisions for n in lines))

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
        for checked, tool, label in ((self.looked, "find_commitments", "tasks"),
                                     (self.looked_decisions, "find_decisions", "decisions")):
            missing = next((n for n in range(self.first, self.last + 1) if n not in checked), None)
            if missing is not None:
                end = missing
                while end < self.last and end + 1 not in checked:
                    end += 1
                return (f"You have not checked lines {missing}-{end} for {label}. Call {tool} with "
                        f"start={missing}, end={end}, then reply READY.")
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
            if self.tasks_more_from:
                lines.append(f"That task list is incomplete: lines from {self.tasks_more_from} onward were not checked.")
        if self.decisions:
            ids = ", ".join(f"L{n:04d}" for n in sorted(self.decisions))
            lines.append(f"Candidate decision lines: {ids}. Review context and include only decisions actually made, not suggestions.")
            if self.decisions_more_from:
                lines.append(f"That decision-candidate list is incomplete: lines from {self.decisions_more_from} onward were not checked.")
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

    # -- the tools ---------------------------------------------------------------------------------------------------

    def tool_get_meeting_info(self):
        info = self.info
        day = None
        if info.get("date_iso"):
            try:
                day = date.fromisoformat(info["date_iso"])
            except ValueError:
                day = None
        given = lambda value: value or "not given"
        lines = [f"Date of the meeting: {long_day(day) + ' (' + day.isoformat() + ')' if day else 'not given'}",
                 f"Time: {given(info.get('time'))}",
                 f"Location: {given(info.get('location'))}",
                 f"Chair: {given(info.get('chair'))}",
                 f"Attendees: {', '.join(info.get('attendees') or []) or 'not given'}",
                 f"Apologies: {', '.join(info.get('apologies') or []) or 'none'}",
                 f"Transcript: {self.last - self.first + 1} lines you may read, numbered {self.first} to {self.last}. "
                 f"Speakers: {', '.join(info.get('speakers') or []) or 'not given'}."]
        new = "info" not in self.looked_up
        self.looked_up.add("info")
        return "\n".join(lines), "meeting info", new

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

    def tool_search_transcript(self, query):
        wanted = stems(query)
        if not wanted:
            raise ToolError("'query' needs at least one meaningful word.")
        scored = []
        for n in range(self.first, self.last + 1):
            hits = len(wanted & stems(self.utterances[n - 1]["text"]))
            if hits:
                scored.append((hits, n))
        every = [item for item in scored if item[0] == len(wanted)]
        best = every if every else sorted(scored, key=lambda item: (-item[0], item[1]))
        numbers = sorted(n for _, n in best[:MAX_HITS])
        if not numbers:
            return f"No line contains '{query}'. Try other words.", f"'{query}': no line", False
        given = self.give(numbers)
        shown = [n for n in numbers if n in self.seen]
        more = f"\n({len(best) - len(numbers)} more lines match: use more words to narrow the search.)" if len(best) > len(numbers) else ""
        return (f"Lines that contain '{query}':\n{self.lines_text(shown)}{more}",
                f"'{query}': {len(shown)} lines", bool(given))

    def tool_find_commitments(self, start=None, end=None):
        start, end = self.clamp(start or self.first, end or self.last)
        found = [n for n in range(start, end + 1) if ACTION_COMMIT.search(self.utterances[n - 1]["text"])]
        self.looked.update(range(start, end + 1))
        if not found:
            if self.tasks_more_from and start <= self.tasks_more_from <= end:
                self.tasks_more_from = None
            return f"No line from {start} to {end} looks like a task.", f"lines {start}-{end}: none", False
        numbers = found[:MAX_TASKS]
        self.give(numbers)
        shown = [n for n in numbers if n in self.seen]
        new = bool(set(shown) - self.tasks)
        self.tasks.update(shown)
        more = ""
        if len(found) > len(numbers):
            self.tasks_more_from = numbers[-1] + 1
            self.looked.difference_update(range(numbers[-1] + 1, end + 1))
            more = (f"\n({len(found) - len(numbers)} more task lines follow. Call find_commitments again with "
                    f"start={numbers[-1] + 1} to see them.)")
        elif self.tasks_more_from and start <= self.tasks_more_from <= end:
            self.tasks_more_from = None
        return (f"Lines from {start} to {end} where somebody takes on or is given a task:\n{self.lines_text(shown)}{more}",
                f"lines {start}-{end}: {len(shown)} task lines", new)

    def tool_find_decisions(self, start=None, end=None):
        start, end = self.clamp(start or self.first, end or self.last)
        found = [n for n in range(start, end + 1)
                 if DECISION_SIGNAL.search(self.utterances[n - 1]["text"])]
        self.looked_decisions.update(range(start, end + 1))
        if not found:
            if self.decisions_more_from and start <= self.decisions_more_from <= end:
                self.decisions_more_from = None
            return f"No candidate decision line from {start} to {end}.", f"lines {start}-{end}: no decision candidates", False
        numbers = found[:MAX_DECISIONS]
        self.give(numbers)
        shown = [n for n in numbers if n in self.seen]
        new = bool(set(shown) - self.decisions)
        self.decisions.update(shown)
        more = ""
        if len(found) > len(numbers):
            self.decisions_more_from = numbers[-1] + 1
            self.looked_decisions.difference_update(range(numbers[-1] + 1, end + 1))
            more = (f"\n({len(found) - len(numbers)} more candidate decision lines follow. Call find_decisions again "
                    f"with start={numbers[-1] + 1} to see them.)")
        elif self.decisions_more_from and start <= self.decisions_more_from <= end:
            self.decisions_more_from = None
        return (f"Candidate decision lines from {start} to {end} (check context before treating them as decisions):"
                f"\n{self.lines_text(shown)}{more}",
                f"lines {start}-{end}: {len(shown)} decision candidates", new)

    def tool_resolve_date(self, phrase):
        said = f" {phrase_key(phrase)} "
        if said.strip() and not any(said in f" {phrase_key(u['text'])} " for u in self.utterances[self.first - 1:self.last]):
            raise ToolError(f"'{phrase}' was not said in this part of the meeting. Look up only the date phrases that were "
                            f"said, exactly as they were said.")
        if not self.info.get("date_iso"):
            raise ToolError("the date of the meeting is not known, so a date counted from it cannot be worked out. "
                            "Write the date as it was said.")
        try:
            today = date.fromisoformat(self.info["date_iso"])
        except ValueError:
            raise ToolError("the date of the meeting is not known, so a date counted from it cannot be worked out.")
        words, iso = resolve_phrase(phrase, today)
        fact = f"'{phrase}' means {words}, counted from the meeting on {long_day(today)}."
        new = fact not in self.facts
        if new:
            self.facts.append(fact)
        return fact + (f" ISO date: {iso}." if iso else ""), f"'{phrase}' = {words}", new
