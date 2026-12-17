"""The 'Meeting minutes' option: the header from the invitation, the run, the editable preview and the Word download."""
import re
import time

import streamlit as st

from meeting.passages import passage_lines
from minutes.build import WINDOW_OVERLAP, WINDOW_SIZE, build_minutes, save_minutes
from minutes.docx_export import minutes_docx_bytes
from minutes.edit import edited_minutes
from minutes.template import TITLE, parse_day
from model.ask import needs_parts
from passes.windows import window_ranges
from ui.minutes_download import GATE_KEY, Gate, download_button, file_builder
from ui.minutes_editor import current_state, editable_minutes
from ui.widgets import loading
from ui.word_page import live_html, page_style

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
FILL_BUTTON = "Fill the minutes template"


def minutes_header(calendar):
    """The header of the template, from the calendar invitation when there is one. Nothing is asked for before the run:
    every field is changed on the preview afterwards."""
    calendar = calendar or {}
    time_hint = f"{calendar['start']} \u2013 {calendar['end']}" if calendar.get("start") and calendar.get("end") else ""
    date = (calendar.get("date") or "").strip()
    return {"title": TITLE, "chair": calendar.get("organizer", ""), "recorded_by": "",
            "date_iso": date if date and parse_day(date) else "", "time": time_hint,
            "location": calendar.get("location", "")}


def minutes_note(passage_id, num_ctx):
    n_lines = passage_lines(passage_id)
    if needs_parts(n_lines, num_ctx):
        st.caption(f"Too long for one prompt at {num_ctx} tokens: the minutes are written from "
                   f"{len(window_ranges(n_lines, WINDOW_SIZE, WINDOW_OVERLAP))} parts, one model call each.")


def generate_minutes(choices):
    started = time.time()
    style, note, bar, picture = st.empty(), st.empty(), st.empty(), st.empty()
    style.markdown(page_style(), unsafe_allow_html=True)
    note.markdown(loading("Writing the minutes. This can take a few minutes."), unsafe_allow_html=True)

    def on_progress(done, total, text):
        note.markdown(loading(text), unsafe_allow_html=True)
        bar.progress(min(1.0, done / max(1, total)))

    def on_live(preview):
        picture.markdown(live_html(preview), unsafe_allow_html=True)

    fields = choices["minutes"]
    try:
        result = build_minutes(
            choices["passage_id"], fields=fields, attendance=choices["attendance"], num_ctx=choices["num_ctx"],
            tail_pass=choices["tail_pass"], progress=on_progress,
            style=choices.get("style", True), live=on_live)
        docx_path, trace_path = save_minutes(result)
        st.session_state["minutes_result"] = {
            "result": result, "docx": str(docx_path), "trace": str(trace_path),
            "seconds": time.time() - started, "passage": choices["passage_id"],
        }
    except Exception as exc:
        st.session_state["minutes_result"] = {"error": f"{type(exc).__name__}: {exc}"}
    style.empty()
    note.empty()
    bar.empty()
    picture.empty()


def show_minutes(res):
    if not res:
        st.info(f"Pick the meeting, then press “{FILL_BUTTON}”. "
                "You get a preview here that you can change before you download the Word file.")
        return
    if res.get("error"):
        st.error(res["error"])
        return
    minutes = res["result"]["minutes"]
    gate = st.session_state.setdefault(GATE_KEY, Gate())
    top = st.container()
    editable_minutes(res)
    state = current_state(res)
    edited = edited_minutes(minutes, state)
    with top:
        left, right = st.columns([3, 1])
        with left:
            st.subheader("Preview")
        with right:
            stem = re.sub(r"[^A-Za-z0-9_-]+", "_", f"minutes_{res['passage']}")
            builder = file_builder(minutes, state, gate)
            st.session_state["minutes_file"] = builder
            download_button("Download the Word file", builder, lambda: minutes_docx_bytes(edited), f"{stem}.docx", DOCX_TYPE)
