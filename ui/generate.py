import time
from types import SimpleNamespace

import streamlit as st

from meeting.passages import load_passage
from meeting.speakers import speaker_labels
from pipeline.run import run
from prompts.report import DEFAULT_REQUEST
from report.owners import tasks_by_member
from report.sections import report_text, split_sections
from scoring.checklist import load_checklist
from scoring.history import save_trace
from scoring.scores import auto_checks, score_record
from ui.widgets import loading


def generate_report(choices):
    """The Search output: the model gets the search tool, not the meeting, and answers with what it finds."""
    started = time.time()
    note = st.empty()
    note.markdown(loading("Searching the meeting. This can take a minute."), unsafe_allow_html=True)
    try:
        record = run(choices["request"].strip() or DEFAULT_REQUEST, choices["passage_id"], num_ctx=choices["num_ctx"])
        trace_path = save_trace(record)
        st.session_state["result"] = {
            "record": record,
            "trace": str(trace_path),
            "seconds": time.time() - started,
            "passage": choices["passage_id"],
        }
    except Exception as exc:
        st.session_state["result"] = {"error": f"{type(exc).__name__}: {exc}"}
    st.session_state["view"] = "Answer"
    note.empty()


def unpack(result):
    record = result["record"]
    stages = record["stages"]
    gathering = stages["information_gathering"]
    verification = stages["verification"]
    task = stages["triage"]["task"]
    final, source = report_text(record)
    utterances = load_passage(result["passage"])["utterances"]
    members = gathering.get("speakers", {}).get("list") or {}
    labels = speaker_labels(members)
    flags = verification.get("flags", [])
    info_flags = [f for f in flags if f.startswith(("mode:", "info:", "no save was requested"))]
    blocks = split_sections(final)
    by_name = {}
    for b in blocks:
        if b["name"] and b["name"] not in by_name:
            by_name[b["name"]] = b
    is_report = task == "draft_report"
    checklist = load_checklist(result["passage"]) if is_report else None
    return SimpleNamespace(
        result=result, record=record, stages=stages, verification=verification, task=task,
        final=final, source=source,
        lines_by_id={u["line_id"]: u for u in utterances},
        members=members, speaker_names=labels,
        info_flags=info_flags, warnings=[f for f in flags if f not in info_flags],
        blocks=blocks, by_name=by_name,
        checklist=checklist,
        score=score_record(record) if checklist else None,
        auto=auto_checks(final, utterances, members) if is_report else None,
        member_tasks=tasks_by_member(final, members, labels) if is_report and members else None,
    )
