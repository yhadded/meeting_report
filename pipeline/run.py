import functools
import hashlib
import json
import time
from datetime import datetime

from config import MAX_CALLS, MODEL, NUM_CTX
from meeting.passages import UPLOAD_PREFIX
from meeting.speakers import parse_speakers, speaker_entries, speaker_labels, speaker_legend
from meeting.tools import MeetingTools, TOOL_SPECS
from meeting.word_export import WORD_REPORT_INSTRUCTIONS, WORD_REQUEST
from model.ask import EMPTY_NUDGE, MAX_EMPTY_RETRIES, RESERVE, chat, tag, turn_record
from model import observe
from model.observe import annotate, span
from model.triage import triage
from pipeline.verify import verify
from prompts.report import DEFAULT_SECTIONS, build_system
from report.sections import missing_sections

# The Search output never asks for line IDs in the answer.
CITE_LINES = False


def stage(name, function, *args, **kwargs):
    with span(name):
        return function(*args, **kwargs)


def traced(function):
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        observe.start()
        request = args[0] if args else kwargs.get("request")
        with span("meeting_agent.run", kind="AGENT", **{"input.value": request}) as current:
            record = function(*args, **kwargs)
            annotate(current, **{"output.value": record.get("final_answer"), "passage": record.get("passage_id"),
                                 "mode": record["stages"]["information_gathering"]["mode"]})
        status = observe.status()
        if status:
            record["observability"] = status
            observe.flush()
        return record
    return wrapper


def refusal(passage_id, unsupported):
    reasons = "; ".join(unsupported) if unsupported else "that request"
    return (
        f"I can't help with that ({reasons}). I can summarise or answer questions about "
        f"the supplied passage {passage_id}, and save a draft report of it."
    )


def prompt_id():
    """A short fingerprint of the prompts the Search output sends, so two runs can be told apart."""
    text = "\n".join([build_system(task, [], sections=DEFAULT_SECTIONS, cite=CITE_LINES)
                      for task in ("draft_report", "passage_question")])
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def search_loop(tools, messages, num_ctx, temperature, seed):
    turns, empty_retries = [], 0
    for _ in range(MAX_CALLS + 3 + MAX_EMPTY_RETRIES):
        response = chat(
            model=MODEL,
            messages=messages,
            tools=TOOL_SPECS,
            options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
        )
        message = response.message
        messages.append(message)
        turns.append(turn_record(response, message.content))
        if not message.tool_calls:
            if not (message.content or "").strip() and empty_retries < MAX_EMPTY_RETRIES:
                empty_retries += 1
                messages.pop()
                messages.append({"role": "user", "content": EMPTY_NUDGE})
                continue
            return message.content, turns, empty_retries
        for call in message.tool_calls:
            name = call.function.name
            result = tools.call(name, dict(call.function.arguments), by="model")
            messages.append({
                "role": "tool",
                "tool_name": name,
                "content": json.dumps(result, ensure_ascii=False),
            })
    return None, turns, empty_retries


@traced
def run(request, passage_id="ES2008a_L0001-L0120", seed=0, temperature=0, output_dir=None, num_ctx=None,
        auto_speakers=True, name_in_lines=True):
    """The Search output: the model gets the search tool, not the meeting, and answers with what it finds."""
    num_ctx = num_ctx or NUM_CTX
    sections = list(DEFAULT_SECTIONS)
    started_at = datetime.now()
    clock, seconds = time.perf_counter(), {}
    tools = MeetingTools(passage_id, **({"output_dir": output_dir} if output_dir else {}))
    meeting_id = passage_id.split("_")[0]
    speakers = parse_speakers(request)
    speakers_from = "the request" if speakers else None
    if not speakers and auto_speakers:
        speakers = speaker_entries(passage_id)
        uploaded = passage_id.startswith(UPLOAD_PREFIX)
        speakers_from = ("the uploaded transcript" if uploaded else "data/speakers.json") if speakers else None
    labels = speaker_labels(speakers) if speakers and name_in_lines else {}
    legend = speaker_legend(speakers, labels)
    tools.labels = labels
    verdict = stage("1. triage", triage, request, meeting_id, num_ctx)
    seconds["triage"] = round(time.perf_counter() - clock, 1)
    task, unsupported = verdict["task"], verdict["unsupported"]
    skill = "word-report" if task == "draft_report" and WORD_REQUEST.search(request) else None
    skill_text = WORD_REPORT_INSTRUCTIONS if skill else None
    stages = {"triage": {
        "request": request,
        "task": task,
        "unsupported": unsupported,
        "within_claim_card": task != "none",
        "skill": skill,
        "sections": sections,
    }}

    turns, final, empty_retries = [], None, 0
    if task == "none":
        mode = "none"
        final = refusal(passage_id, unsupported)
    else:
        mode = "search_only_chosen"
        messages = [
            {"role": "system", "content": build_system(task, unsupported, skill_text=skill_text, sections=sections,
                                                       cite=CITE_LINES, legend=legend)},
            {"role": "user", "content": request},
        ]
        final, turns, empty_retries = stage(
            "2. information gathering: search loop", search_loop, tools, messages, num_ctx, temperature, seed)
        tag(turns, "search loop")

    seconds["model_and_tools"] = round(time.perf_counter() - clock - sum(seconds.values()), 1)
    seconds["total"] = round(time.perf_counter() - clock, 1)
    searches = [
        {
            "query": entry["arguments"].get("query") if isinstance(entry["arguments"], dict) else None,
            "ok": entry["result"].get("ok"),
            "line_ids": [r["line_id"] for r in entry["result"].get("results", [])],
        }
        for entry in tools.trace if entry["tool"] == "search_transcript"
    ]
    saves = [entry for entry in tools.trace if entry["tool"] == "save_draft_report"]
    stages["information_gathering"] = {
        "mode": mode,
        "num_ctx": num_ctx,
        "reserve": RESERVE,
        "cite_lines": CITE_LINES,
        "speakers": {
            "from": speakers_from,
            "names_in_lines": bool(labels),
            "list": speakers,
        },
        "searches": searches,
    }
    stages["action"] = {
        "requested_save": bool(saves),
        "save_results": [entry["result"] for entry in saves],
    }

    stages["verification"] = stage("4. verification and reporting", verify, tools, task, unsupported, final, stages)
    flags = stages["verification"]["flags"]
    if task != "none" and speakers:
        letters = sorted({u["speaker"] for u in tools.utterances})
        unnamed = [x for x in letters if x not in speakers]
        flags.append(
            "info: speaker names from " + ("the speaker list you gave" if speakers_from == "the request" else speakers_from)
            + ": " + ", ".join(f"{k} = {e}" for k, e in speakers.items())
            + ("" if labels else " (the lines still show letters)")
        )
        if unnamed:
            flags.append(f"info: no name for speaker(s) {', '.join(unnamed)}; the lines show the letter")
    if empty_retries:
        flags.append(f"the model returned an empty reply {empty_retries} time(s); the code asked it to answer again")
    if task != "none" and not (final or "").strip():
        flags.append("the final answer is empty")
    if task == "draft_report" and (final or "").strip():
        absent = missing_sections(final, sections)
        if absent:
            flags.append(f"the report is missing the chosen section(s): {absent}")
    if skill:
        docx_saved = any(e["result"].get("ok") and e["result"].get("format") == "docx" for e in saves)
        if not docx_saved:
            flags.append("the customer asked for a Word document but no .docx file was saved")
    stages["model_replies"] = {"empty_retries": empty_retries}
    stages["timing_seconds"] = seconds

    return {
        "request": request,
        "passage_id": passage_id,
        "search_only": True,
        "model": MODEL,
        "num_ctx": num_ctx,
        "seed": seed,
        "temperature": temperature,
        "started": started_at.isoformat(timespec="seconds"),
        "prompt_id": prompt_id(),
        "settings": {
            "sections": sections,
            "cite_lines": CITE_LINES,
            "names_in_lines": bool(labels),
            "speakers_from": speakers_from,
            "search_only": True,
        },
        "stages": stages,
        "tool_calls": tools.trace,
        "model_turns": turns,
        "final_answer": final,
    }
