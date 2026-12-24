import time
from collections import Counter

from meeting.dates import spoken_time
from meeting.transcript import LINE_ID, speaker_entries, speaker_labels, speaker_legend, speaker_name
from minutes.live import Live, live_rows, LIVE_INTERVAL
from minutes.template import blank_header, clean_text, NO_ACTIONS, NO_OPENING
from minutes.writer import write_actions, write_opening, write_part
from meeting.people import same_person
from model.agent import investigate, line_budget
from model.speakers import resolve_names, unnamed_letters
from tools.toolbox import evidence_text


WINDOW_LINES = 60

WINDOW_OVERLAP = 10

WINDOW_FOLD = 20



def window_ranges(n_lines, size=WINDOW_LINES, overlap=WINDOW_OVERLAP, fold=WINDOW_FOLD):
    if n_lines <= size:
        return [(0, n_lines)]
    ranges, start = [], 0
    while True:
        end = min(start + size, n_lines)
        ranges.append((start, end))
        if end == n_lines:
            break
        start += size - overlap
    if len(ranges) > 1 and ranges[-1][1] - ranges[-2][1] < fold:
        ranges.pop()
        ranges[-1] = (ranges[-1][0], n_lines)
    return ranges

WINDOW_SIZE = 120



def part_ranges(n_lines, num_ctx):
    fits = n_lines <= line_budget(num_ctx)
    size = max(WINDOW_FOLD, min(WINDOW_SIZE, line_budget(num_ctx) - WINDOW_FOLD))
    return [(0, n_lines)] if fits else window_ranges(n_lines, size, WINDOW_OVERLAP)



def count_parts(n_lines, num_ctx):
    return len(part_ranges(n_lines, num_ctx))



BLOCK_LINES = 120

BLOCK_FOLD = 40



def lap(trace, timed, step, started):
    entry = {"step": step, "seconds": round(time.monotonic() - started, 1)}
    trace["timings"].append(entry)
    if timed:
        timed(entry)



def read_meeting_with_tools(passage, speakers, frame, num_ctx, progress, trace, timed):
    utterances = passage["utterances"]
    ranges = part_ranges(len(utterances), num_ctx)
    seen = set()
    for number, (start, end) in enumerate(ranges, 1):
        labels = speaker_labels(speakers)
        legend = speaker_legend(speakers, labels)
        info = meeting_info(frame, speakers, utterances)
        of_part = "" if len(ranges) == 1 else f", part {number} of {len(ranges)}"
        started = time.monotonic()
        toolbox, run, record = investigate(passage, start, end, number, len(ranges), labels, legend, info, num_ctx,
                                           progress)
        if not toolbox.seen:
            raise ValueError("The agent did not read any transcript lines. Check that the model supports tool calling in your Ollama version, then try again.")
        lap(trace, timed, f"Agent reading the transcript{of_part}", started)
        seen |= toolbox.seen
        trace["parts"].append(record)
    return seen



def line_labels(speakers, utterances):
    labels = speaker_labels(speakers)
    return {x: labels.get(x, f"Speaker {x}") for x in sorted({u["speaker"] for u in utterances})}



class Who:

    def __init__(self, passage, speakers, frame, attendance):
        self.passage, self.speakers, self.frame, self.attendance = passage, speakers, frame, attendance
        utterances = passage["utterances"]
        self.invitees = [row["name"] for row in (attendance or {}).get("rows") or []]
        self.letters = unnamed_letters(speakers, utterances)
        self.shown = line_labels(speakers, utterances)
        self.given = frame["header"].get("chair") or ""
        self.found = {}

    def name(self, letter):
        entry = self.found.get(letter) or self.speakers.get(letter)
        return speaker_name(entry) if entry else f"Speaker {letter}"

    def chair(self, opening):
        if self.given:
            return self.given
        picked = opening.get("chair") if isinstance(opening, dict) else ""
        letter = next((x for x, label in self.shown.items() if label == picked), "")
        if not letter:
            return ""
        self.learn(opening)
        self.frame["header"]["chair"] = self.name(letter)
        return self.frame["header"]["chair"]

    def context(self, opening):
        chair = self.chair(opening)
        return {"chair": chair, "names": {x: self.name(x) for x in self.found},
                "everyone": [self.name(x) for x in self.shown]}

    def learn(self, opening):
        if self.found or not self.letters:
            return
        rows = opening.get("speakers")
        self.found = resolve_names(self.passage, self.speakers, rows if isinstance(rows, list) else [],
                                   self.letters, self.invitees)
        if self.found:
            self.speakers.update(self.found)
            self.frame["attendees"], self.frame["apologies"] = people(
                self.attendance, self.speakers, self.passage["utterances"])



def write_minutes(passage, seen, who, num_ctx, progress, live, trace, timed):
    utterances = passage["utterances"]

    def ranges(size):
        found = [sorted(n for n in seen if start < n <= end)
                 for start, end in window_ranges(len(utterances), size, 0, BLOCK_FOLD)]
        return [block for block in found if block]

    blocks = ranges(BLOCK_LINES)
    chunks = ranges(line_budget(num_ctx))
    total = 1 + len(blocks) + len(chunks)
    parts, written = [], {}

    def write(step, block, ask):
        if progress:
            progress(len(parts), total, step)
        started = time.monotonic()
        first, last = utterances[block[0] - 1]["line_id"], utterances[block[-1] - 1]["line_id"]
        data = ask(first, last, evidence_text(utterances, block, line_labels(who.speakers, utterances)))
        lap(trace, timed, f"{step} (lines {block[0]}-{block[-1]})", started)
        parts.append(data)
        return data

    data = write("Writing the opening", chunks[0], lambda first, last, body: write_opening(
        passage, first, last, body, who.letters, who.shown.values(), who.invitees, not who.given, num_ctx, live,
        1, total))
    who.learn(data)
    opened = live_rows([data], **who.context(data))[0]
    if opened["bullets"]:
        written[opened["title"]] = opened["bullets"]
    if who.letters:
        trace["parts"][0]["names"] = {f"Speaker {x}": name for x, name in who.found.items()}

    labels = list(line_labels(who.speakers, utterances).values())
    legend = speaker_legend(who.speakers, speaker_labels(who.speakers))
    for number, block in enumerate(blocks, 1):
        of_block = "" if len(blocks) == 1 else f", block {number} of {len(blocks)}"
        data = write(f"Writing the discussion{of_block}", block, lambda first, last, body: write_part(
            passage, first, last, body, number, len(blocks), labels, legend, num_ctx, live, 1 + number, total,
            {title: list(points) for title, points in written.items()}))
        for row in live_rows([parts[0], data], **who.context(parts[0]))[1:-2]:
            written.setdefault(row["title"], []).extend(row["bullets"])
    for number, chunk in enumerate(chunks, 1):
        of_chunk = "" if len(chunks) == 1 else f", part {number} of {len(chunks)}"
        closing = number == len(chunks)
        step = "Writing the actions and closing" if closing else "Writing the actions"
        write(f"{step}{of_chunk}", chunk, lambda first, last, body: write_actions(
            passage, first, last, body, legend, closing, num_ctx, live, 1 + len(blocks) + number, total))
    return parts



def speaking(speakers, utterances):
    return [speaker_name(speakers[x]) if x in speakers else f"Speaker {x}" for x in sorted({u["speaker"] for u in utterances})]


def people(attendance, speakers, utterances):
    if attendance and attendance.get("rows"):
        names = {"present": [], "excused": []}
        spoke = speaking(speakers, utterances)
        for row in attendance["rows"]:
            status = row.get("status")
            if status == "excused" and any(same_person(row["name"], name) for name in spoke):
                status = "present"
            if status in names:
                names[status].append(row["name"])
        return names["present"], names["excused"]
    return speaking(speakers, utterances), []


def minutes_frame(fields, attendance, speakers, utterances):
    attendees, apologies = people(attendance, speakers, utterances)
    iso = clean_text(fields.get("date_iso")) or clean_text((attendance or {}).get("date"))
    header = blank_header(title=fields.get("title"), chair_role=fields.get("chair_role"), chair=fields.get("chair"),
                          recorded_by=fields.get("recorded_by"), date_iso=iso, time=fields.get("time"), location=fields.get("location"))
    return {"header": header, "attendees": attendees, "apologies": apologies}



def opening_speaker(items, speakers, utterances):
    spoke = {u["line_id"]: u["speaker"] for u in utterances}
    said = Counter()
    for item in items:
        ids = LINE_ID.findall(str(item.get("line_ids"))) if isinstance(item, dict) else []
        if ids and ids[0] in spoke:
            said[spoke[ids[0]]] += 1
    if not said:
        return ""
    letter = said.most_common(1)[0][0]
    return speaker_name(speakers[letter]) if letter in speakers else f"Speaker {letter}"



def meeting_info(frame, speakers, utterances):
    header = frame["header"]
    return {"date_iso": header.get("date_iso"), "time": header.get("time"), "location": header.get("location"),
            "chair": header.get("chair"), "attendees": frame["attendees"], "apologies": frame["apologies"],
            "speakers": speaking(speakers, utterances)}



def build_minutes(passage, fields=None, attendance=None, num_ctx=32768, progress=None, live=None, timed=None):
    began = time.monotonic()
    fields = fields or {}
    utterances = passage["utterances"]
    speakers = speaker_entries(passage)
    frame = minutes_frame(fields, attendance, speakers, utterances)
    frame["header"]["time"] = frame["header"].get("time") or spoken_time([u["text"] for u in utterances])
    who = Who(passage, speakers, frame, attendance)

    view = Live(live, frame, who.context, LIVE_INTERVAL) if live else None
    trace = {"method": "agent", "parts": [], "timings": []}
    seen = read_meeting_with_tools(passage, speakers, frame, num_ctx, progress, trace, timed)
    parts = write_minutes(passage, seen, who, num_ctx, progress, view, trace, timed)
    chair = who.chair(parts[0]) or opening_speaker(parts[0]["opening"], speakers, utterances)
    frame["header"]["chair"] = chair
    context = dict(who.context(parts[0]), chair=chair)
    opening, *rows, actions, closing = live_rows(parts, **context)
    closing["lead"] = chair
    opening["bullets"] = opening["bullets"] or [NO_OPENING]
    actions["bullets"] = actions["bullets"] or [NO_ACTIONS]
    rows = [opening, *rows, actions, closing]
    trace["total_seconds"] = round(time.monotonic() - began, 1)
    return {"passage_id": passage["passage_id"], "minutes": dict(frame, rows=rows), "trace": trace}
