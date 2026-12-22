"""Making the minutes: split a long meeting into parts, investigate, write, check."""
import time
from datetime import date

from meeting.dates import spoken_time
from meeting.transcript import speaker_entries, speaker_labels, speaker_legend, speaker_name
from minutes.cleaner import Cleaner, merge_parts, NO_ACTIONS
from minutes.live import Live, LIVE_INTERVAL
from minutes.template import ACTIONS_LEAD, ACTIONS_TITLE, blank_header, clean_text, CLOSING_TITLE, OPENING_TITLE
from minutes.writer import write_part
from model.agent import investigate, line_budget
from model.prompts import AGENT_FACTS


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

WINDOW_SIZE = 120   # lines in one part of a meeting that does not fit one prompt



def part_ranges(n_lines, num_ctx):
    """Return overlapping transcript windows sized for the agent's tool-call context."""
    fits = n_lines <= line_budget(num_ctx)
    size = max(WINDOW_FOLD, min(WINDOW_SIZE, line_budget(num_ctx) - WINDOW_FOLD))
    return [(0, n_lines)] if fits else window_ranges(n_lines, size, WINDOW_OVERLAP)



def count_parts(n_lines, num_ctx):
    """How many agent investigation parts are needed for this meeting."""
    return len(part_ranges(n_lines, num_ctx))



def read_meeting_with_tools(passage, labels, legend, info, num_ctx, temperature, seed, progress=None, live=None,
                            trace=None):
    """The agent investigates the transcript with tools, then the shared writer writes minutes from its evidence."""
    utterances = passage["utterances"]
    ranges = part_ranges(len(utterances), num_ctx)
    parts = []
    for number, (start, end) in enumerate(ranges, 1):
        toolbox, run, record = investigate(passage, start, end, number, len(ranges), labels, legend, info, num_ctx,
                                           temperature, seed, progress)
        if not toolbox.seen:
            raise ValueError("The agent did not read any transcript lines. Check that the model supports tool calling in your Ollama version, then try again.")
        first, last = utterances[start]["line_id"], utterances[end - 1]["line_id"]
        if progress:
            progress(len(toolbox.seen), end - start, "Writing the minutes" if len(ranges) == 1 else
                     f"Writing part {number} of {len(ranges)}")
        notes = toolbox.notes()
        facts = AGENT_FACTS.format(facts="\n".join(f"- {n}" for n in notes)) if notes else ""
        writer_started = time.monotonic()
        data = write_part(passage, first, last, toolbox.evidence(), number, len(ranges), legend, num_ctx, temperature, seed,
                          live, facts)
        record["writer_seconds"] = round(time.monotonic() - writer_started, 1)
        record["total_seconds"] = round(record["seconds"] + record["writer_seconds"], 1)
        if trace is not None:
            trace["parts"].append(record)
        shown = {utterances[n - 1]["line_id"] for n in toolbox.seen}
        parts.append({"data": data, "shown": shown, "first": number == 1, "last": number == len(ranges)})
    return parts



def people(attendance, speakers, utterances):
    if attendance and attendance.get("rows"):
        names = {"present": [], "excused": []}
        for row in attendance["rows"]:
            if row.get("status") in names:
                names[row["status"]].append(row["name"])
        return names["present"], names["excused"]
    letters = sorted({u["speaker"] for u in utterances})
    return [speaker_name(speakers[x]) if x in speakers else f"Speaker {x}" for x in letters], []



def minutes_frame(fields, attendance, speakers, utterances):
    """Everything in the minutes that does not come from the model: header, attendees, apologies."""
    attendees, apologies = people(attendance, speakers, utterances)
    iso = clean_text(fields.get("date_iso")) or clean_text((attendance or {}).get("date"))
    header = blank_header(title=fields.get("title"), chair_role=fields.get("chair_role"), chair=fields.get("chair"),
                          recorded_by=fields.get("recorded_by"), date_iso=iso, time=fields.get("time"), location=fields.get("location"))
    return {"header": header, "attendees": attendees, "apologies": apologies}



def day_of(iso):
    try:
        return date.fromisoformat(iso)
    except (TypeError, ValueError):
        return None



def meeting_info(frame, speakers, utterances):
    """What the agent is told about the meeting: the header of the minutes, who attended, who spoke."""
    header = frame["header"]
    return {"date_iso": header.get("date_iso"), "time": header.get("time"), "location": header.get("location"),
            "chair": header.get("chair"), "attendees": frame["attendees"], "apologies": frame["apologies"],
            "speakers": [speaker_name(speakers[x]) if x in speakers else f"Speaker {x}"
                         for x in sorted({u["speaker"] for u in utterances})]}



def build_minutes(passage, fields=None, attendance=None, num_ctx=32768, temperature=0, seed=0,
                  progress=None, live=None):
    """Return the agent-generated minutes, evidence trace and editable document data.
    The agent investigates the transcript with tools; the shared writer and evidence checks produce the minutes.
    live(preview) is called while the model writes, with the minutes as far as they are written."""
    fields = fields or {}
    utterances = passage["utterances"]
    speakers = speaker_entries(passage)
    labels = speaker_labels(speakers) if speakers else {}
    legend = speaker_legend(speakers, labels)
    frame = minutes_frame(fields, attendance, speakers, utterances)

    view = Live(live, frame, LIVE_INTERVAL) if live else None
    trace = {"method": "agent", "parts": []}
    parts = read_meeting_with_tools(passage, labels, legend, meeting_info(frame, speakers, utterances), num_ctx,
                                    temperature, seed, progress, view, trace)
    cleaner = Cleaner(utterances, speakers, labels, day_of(frame["header"].get("date_iso")))
    merged = merge_parts([cleaner.part(p["data"], p["shown"], p["first"], p["last"]) for p in parts])

    trace["removed"] = cleaner.removed
    # no chair from the invitation: whoever opens the meeting is chairing it
    chair = frame["header"].get("chair") or cleaner.main_speaker(merged["opening"])
    frame["header"]["chair"] = chair
    frame["header"]["time"] = frame["header"].get("time") or spoken_time([u["text"] for u in utterances])
    rows = [{"title": OPENING_TITLE, "lead": chair, "bullets": merged["opening"]}]
    rows += [{"title": t["title"], "lead": t["lead"], "bullets": t["bullets"]} for t in merged["topics"]]
    rows += [{"title": ACTIONS_TITLE, "lead": ACTIONS_LEAD if merged["actions"] else "",
              "bullets": merged["actions"] or [{"text": NO_ACTIONS, "ids": []}]},
             {"title": CLOSING_TITLE, "lead": chair or cleaner.main_speaker(merged["closing"]), "bullets": merged["closing"]}]
    # each bullet with the lines it came from, for evaluate.py
    cited = [{"action": row["title"] == ACTIONS_TITLE, "text": b["text"], "ids": b["ids"]}
             for row in rows for b in row["bullets"] if b["ids"]]
    for row in rows:
        row["bullets"] = [b["text"] for b in row["bullets"]]
    return {"passage_id": passage["passage_id"], "minutes": dict(frame, rows=rows), "trace": trace, "cited": cited}
