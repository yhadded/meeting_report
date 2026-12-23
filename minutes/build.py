import time
from collections import Counter

from meeting.dates import spoken_time
from meeting.transcript import LINE_ID, speaker_entries, speaker_labels, speaker_legend, speaker_name
from minutes.live import Live, live_rows, LIVE_INTERVAL
from minutes.template import ACTIONS_LEAD, blank_header, clean_text, NO_ACTIONS, NO_OPENING
from minutes.writer import write_part
from meeting.people import same_person
from model.agent import investigate, line_budget
from model.speakers import find_names, UNNAMED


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



def read_meeting_with_tools(passage, speakers, frame, attendance, num_ctx, progress=None, live=None,
                            trace=None):
    utterances = passage["utterances"]
    ranges = part_ranges(len(utterances), num_ctx)
    parts = []
    invitees = [row["name"] for row in (attendance or {}).get("rows") or []]
    for number, (start, end) in enumerate(ranges, 1):
        labels = speaker_labels(speakers)
        legend = speaker_legend(speakers, labels)
        info = meeting_info(frame, speakers, utterances)
        toolbox, run, record = investigate(passage, start, end, number, len(ranges), labels, legend, info, num_ctx,
                                           progress)
        if not toolbox.seen:
            raise ValueError("The agent did not read any transcript lines. Check that the model supports tool calling in your Ollama version, then try again.")
        first, last = utterances[start]["line_id"], utterances[end - 1]["line_id"]
        if progress:
            progress(len(toolbox.seen), end - start, "Working out who is speaking")
        names_started = time.monotonic()
        found = find_names(passage, speakers, utterances[start:end], toolbox.evidence(), info, invitees, num_ctx)
        record["names"] = {f"Speaker {x}": name for x, name in found.items()}
        record["names_seconds"] = round(time.monotonic() - names_started, 1)
        if found:
            speakers.update(found)
            toolbox.labels = speaker_labels(speakers)
            legend = speaker_legend(speakers, toolbox.labels)
            frame["attendees"], frame["apologies"] = people(attendance, speakers, utterances)
        if progress:
            progress(len(toolbox.seen), end - start, "Writing the minutes" if len(ranges) == 1 else
                     f"Writing part {number} of {len(ranges)}")
        writer_started = time.monotonic()
        data = write_part(passage, first, last, toolbox.evidence(), number, len(ranges), legend, num_ctx, live)
        record["writer_seconds"] = round(time.monotonic() - writer_started, 1)
        record["total_seconds"] = round(record["seconds"] + record["names_seconds"] + record["writer_seconds"], 1)
        if trace is not None:
            trace["parts"].append(record)
        parts.append(data)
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



def with_names(rows, speakers):
    def named(text):
        return UNNAMED.sub(lambda m: speaker_name(speakers.get(m.group(1), m.group(0))), text)
    return [dict(row, lead=named(row["lead"]), bullets=[named(b) for b in row["bullets"]]) for row in rows]


def build_minutes(passage, fields=None, attendance=None, num_ctx=32768, progress=None, live=None):
    fields = fields or {}
    utterances = passage["utterances"]
    speakers = speaker_entries(passage)
    frame = minutes_frame(fields, attendance, speakers, utterances)

    view = Live(live, frame, LIVE_INTERVAL) if live else None
    trace = {"method": "agent", "parts": []}
    parts = read_meeting_with_tools(passage, speakers, frame, attendance, num_ctx, progress, view, trace)
    opening, *rows, actions, closing = with_names(live_rows(parts, len(parts)), speakers)
    chair = frame["header"].get("chair") or opening_speaker(parts[0]["opening"], speakers, utterances)
    frame["header"]["chair"] = chair
    frame["header"]["time"] = frame["header"].get("time") or spoken_time([u["text"] for u in utterances])
    opening["lead"] = closing["lead"] = chair
    opening["bullets"] = opening["bullets"] or [NO_OPENING]
    actions["lead"] = ACTIONS_LEAD if actions["bullets"] else ""
    actions["bullets"] = actions["bullets"] or [NO_ACTIONS]
    rows = [opening, *rows, actions, closing]
    return {"passage_id": passage["passage_id"], "minutes": dict(frame, rows=rows), "trace": trace}
