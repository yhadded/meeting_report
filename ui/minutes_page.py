import re
import time

import streamlit as st
import streamlit.components.v1 as components

from meeting.dates import parse_day
from minutes.build import build_minutes, count_parts
from minutes.template import edited_minutes
from minutes.word import minutes_docx_bytes
from model.agent import describe
from ui.editor import (current_state, DOCX_TYPE, download_button, editable_minutes, file_builder, Gate,
    GATE_KEY, live_html, page_style)
from ui.theme import loading, minutes_empty


def spent(seconds, tokens, text):
    parts = ([f"{round(seconds)} s"] if seconds is not None else []) + ([f"{tokens} tokens written"] if tokens else [])
    return text.format(", ".join(parts)) if parts else ""



def duration(seconds):
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest:02d} s" if minutes else f"{rest} s"



def timing_lines(timings):
    return "\n".join(f"{duration(t['seconds']):>10}  {t['step']}" for t in timings)



def time_spent(result):
    trace = result.get("trace") or {}
    if trace.get("total_seconds") is None:
        return
    with st.expander(f"Generated in {duration(trace['total_seconds'])} · time per step"):
        st.code(timing_lines(trace.get("timings") or []), language=None)



def elapsed_clock():
    page = ("<div id='t' style='font:600 15px sans-serif;color:#475569'>Time elapsed: 0:00</div>"
            "<script>const s=Date.now();setInterval(()=>{const n=Math.floor((Date.now()-s)/1000);"
            "document.getElementById('t').textContent='Time elapsed: '+Math.floor(n/60)+':'+String(n%60).padStart(2,'0')},500)"
            "</script>")
    if hasattr(st, "iframe"):
        st.iframe(page, height=32)
    else:
        components.html(page, height=32)



def agent_steps(result):
    trace = result.get("trace") or {}
    if trace.get("method") != "agent" or not trace.get("parts"):
        return
    out = []
    for part in trace["parts"]:
        a, b = part["lines"]
        out.append(f"Part {part['part']} (lines {a}-{b}): read {part['read']} of {part['of']} lines, "
                   f"{part['model_calls']} model calls{spent(part.get('seconds'), part.get('tokens'), ', {} in all')}, ended because {part['stopped']}.")
        for i, step in enumerate(part["steps"], 1):
            call = describe(step) if step["tool"] != "(program)" else "(program)"
            mark = "" if step["ok"] else "  [not run]"
            text = "  [call written as text]" if step.get("from_text") else ""
            out.append(f"  {i:>2}. {call}  ->  {step['summary']}{mark}{text}{spent(step.get('seconds'), step.get('tokens'), '  [model: {}]')}")
            if step.get("text"):
                out.append(f"        the reply also held: {step['text']!r}")
        if part.get("names"):
            out.append("  Speakers named: " + "; ".join(f"{k} = {v}" for k, v in part["names"].items()))
        out.append("")
    with st.expander("Agent activity · tool calls and evidence trail"):
        st.caption("This is the investigation stage: see which transcript lines the agent read. The minutes are written after this stage.")
        st.code("\n".join(out).rstrip(), language=None)


FILL_BUTTON = "Generate minutes\u00a0\u2192"



def minutes_header(calendar, unit=None):
    calendar = calendar or {}
    time_hint = f"{calendar['start']} \u2013 {calendar['end']}" if calendar.get("start") and calendar.get("end") else ""
    date = (calendar.get("date") or "").strip()
    return {**(unit or {}), "chair": calendar.get("organizer", ""), "recorded_by": "",
            "date_iso": date if date and parse_day(date) else "", "time": time_hint,
            "location": calendar.get("location", "")}



def minutes_note(transcript, num_ctx):
    if transcript is None:
        return
    parts = count_parts(len(transcript["utterances"]), num_ctx)
    if parts > 1:
        st.caption(f"This transcript is handled in {parts} agent investigation parts because of the model context limit ({num_ctx} tokens).")



def generate_minutes(choices):
    style, note, bar, clock, log, picture = (st.empty() for _ in range(6))
    style.markdown(page_style(), unsafe_allow_html=True)
    note.markdown(loading("Starting the minutes workflow. The agent may investigate the transcript before writing."), unsafe_allow_html=True)

    def on_progress(done, total, text):
        note.markdown(loading(text), unsafe_allow_html=True)
        bar.progress(min(1.0, done / max(1, total)))

    def on_live(preview):
        picture.markdown(live_html(preview), unsafe_allow_html=True)

    timings = []

    def on_timed(entry):
        timings.append(entry)
        log.code(timing_lines(timings), language=None)

    with clock:
        elapsed_clock()
    fields = choices["minutes"]
    try:
        result = build_minutes(
            choices["transcript"], fields=fields, attendance=choices["attendance"], num_ctx=choices["num_ctx"],
            progress=on_progress, live=on_live, timed=on_timed)
        st.session_state["minutes_result"] = {"result": result, "run": time.time_ns(), "passage": choices["transcript"]["passage_id"]}
    except Exception as exc:
        st.session_state["minutes_result"] = {"error": f"{type(exc).__name__}: {exc}"}
    style.empty()
    note.empty()
    bar.empty()
    clock.empty()
    log.empty()
    picture.empty()



def show_minutes(res):
    if not res:
        minutes_empty()
        return
    if res.get("error"):
        st.error(res["error"])
        return
    minutes = res["result"]["minutes"]
    gate = st.session_state.setdefault(GATE_KEY, Gate())
    st.subheader("Meeting minutes")
    editable_minutes(res)
    state = current_state(res)
    edited = edited_minutes(minutes, state)
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", f"minutes_{res['passage']}")
    with st.container(key="mn_download"):
        download_button("Download Word", file_builder(minutes, state, gate), lambda: minutes_docx_bytes(edited),
                        f"{stem}.docx", DOCX_TYPE, icon=":material/download:")
    time_spent(res["result"])
    agent_steps(res["result"])
