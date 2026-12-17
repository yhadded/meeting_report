import time
from types import SimpleNamespace

import streamlit as st

from meeting.speakers import speaker_labels
from pipeline.run import run
from prompts.report import DEFAULT_REQUEST
from report.owners import tasks_by_member
from report.sections import report_text, split_sections
from ui.widgets import loading


def generate_report(choices):
    """The Search output: the model gets the search tool, not the meeting, and answers with what it finds."""
    started = time.time()
    note = st.empty()
    note.markdown(loading("Searching the meeting. This can take a minute."), unsafe_allow_html=True)
    try:
        record = run(choices["request"].strip() or DEFAULT_REQUEST, choices["passage_id"], num_ctx=choices["num_ctx"])
        st.session_state["result"] = {"record": record, "seconds": time.time() - started, "passage": choices["passage_id"]}
    except Exception as exc:
        st.session_state["result"] = {"error": f"{type(exc).__name__}: {exc}"}
    note.empty()


def unpack(result):
    """What the Search page draws from a result: the answer, its sections and the action items by person."""
    record = result["record"]
    task = record["task"]
    final, source = report_text(record)
    members = record["speakers"] or {}
    labels = speaker_labels(members)
    blocks = split_sections(final)
    by_name = {}
    for b in blocks:
        if b["name"] and b["name"] not in by_name:
            by_name[b["name"]] = b
    is_report = task == "draft_report"
    return SimpleNamespace(
        result=result, task=task, final=final, source=source,
        members=members, speaker_names=labels,
        blocks=blocks, by_name=by_name,
        member_tasks=tasks_by_member(final, members, labels) if is_report and members else None,
    )
