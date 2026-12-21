"""The Meeting minutes page: the Word page the user edits, the live view, the download and the page that holds them."""
import html
import math
import re
import threading
import time
from functools import lru_cache
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from minutes.agent import describe
from minutes.build import build_minutes, count_parts
from minutes.document import (
    APOLOGY_ROWS,
    ATTENDEE_ROWS,
    COLUMNS,
    TITLE,
    apply_page,
    edited_minutes,
    footer_title,
    is_edited,
    long_date,
    minutes_docx_bytes,
    new_state,
    page_value,
    parse_day,
    second_title,
    short_date,
    sync_date,
)
from tools.people import faculty_people
from ui.theme import loading, logo_uri, minutes_empty

# ----------------------------------------------------------------------------------------------------------------------
# The minutes drawn as the Word template.
#
# `word_page` is the editable page: a Streamlit component (ui/page_assets) that the user types into, and that hands every
# change back. `live_html` is the same page, read only, for the live view while the model is still writing. Both use
# page.css, so what is written live turns into the editable page without the layout jumping.
# ----------------------------------------------------------------------------------------------------------------------

ASSETS = Path(__file__).parent / "page_assets"
_component = components.declare_component("word_page", path=str(ASSETS))


def page_args(state):
    """What the page is drawn from: the user's edits so far, plus the fixed parts of the template."""
    return {"page": dict(page_value(state), logo=logo_uri(),
                         title_default=TITLE, columns=COLUMNS, min_attendees=ATTENDEE_ROWS, min_apologies=APOLOGY_ROWS,
                         people=faculty_people())}


def word_page(state, key):
    """Draws the editable page. Returns what the page last sent back (None until the user has changed something)."""
    return _component(key=key, default=None, **page_args(state))


@lru_cache(maxsize=1)
def _css():
    css = (ASSETS / "page.css").read_text(encoding="utf-8")
    return re.sub(r"\s+", " ", re.sub(r"/\*.*?\*/", "", css, flags=re.S)).strip()


def page_style():
    """The page's stylesheet as one line (a blank line would end the HTML block in markdown), with the logo."""
    logo = f".wp-logo{{background-image:url({logo_uri()});}}" if logo_uri() else ""
    return f"<style>{_css()}{logo}</style>"


def _esc(text):
    return html.escape(re.sub(r"\s+", " ", str(text or "")).strip())


def _cols(widths):
    return "<colgroup>" + "".join(f"<col style='width:{w}%'>" for w in widths) + "</colgroup>"


def _label(text, span=0):
    return f"<td class='lab'{f' colspan={span}' if span else ''}><div class='wp-cell'>{text}</div></td>"


def _field(text, span=0):
    return f"<td{f' colspan={span}' if span else ''}><div class='wp-cell'>{_esc(text)}</div></td>"


def _grid(title, names, minimum):
    names = list(names)
    rows = max(minimum, math.ceil(len(names) / COLUMNS))
    body = "".join("<tr>" + "".join(_field(names[r * COLUMNS + c] if r * COLUMNS + c < len(names) else "")
                                     for c in range(COLUMNS)) + "</tr>" for r in range(rows))
    return f"<tr>{_label(title, COLUMNS)}</tr>{body}"


def live_html(minutes):
    """The minutes as the page looks, read only, with a cursor after the newest word. The box keeps its bottom edge in
    view, so the newest text never scrolls away."""
    h = minutes["header"]
    iso = h.get("date_iso")
    out = ["<div class='wp-livebox'><div class='wp-wrap wp-live'><div class='wp-sheet'><div class='wp-logo'></div>",
           f"<div class='wp-title'><div>{_esc(h.get('title') or TITLE)}</div><div>{_esc(second_title(iso))}</div></div>"]
    out.append("<table class='wp-tbl'>" + _cols([25, 25, 25, 25])
               + f"<tr>{_label('Chair')}{_field(h.get('chair'))}{_field(h.get('chair_role'), 2)}</tr>"
               + f"<tr>{_label('Minutes recorded by')}{_field(h.get('recorded_by'))}{_label('Time')}{_field(h.get('time'))}</tr>"
               + f"<tr>{_label('Date of Meeting')}{_field(long_date(iso))}{_label('Location')}{_field(h.get('location'))}</tr></table>")
    out.append("<div class='wp-gap'></div><table class='wp-tbl wp-names'>" + _cols([100 / COLUMNS] * COLUMNS)
               + _grid("Attendees", minutes.get("attendees") or [], ATTENDEE_ROWS)
               + _grid("Apologies", minutes.get("apologies") or [], APOLOGY_ROWS) + "</table><div class='wp-gap'></div>")
    rows = minutes.get("rows") or []
    shown = [[_esc(b) for b in (row.get("bullets") or []) if _esc(b)] for row in rows]
    # the cursor stands in the row that holds the newest text, not in the empty rows of the template below it
    filled = [i for i, bullets in enumerate(shown) if bullets]
    cursor_row = filled[-1] if filled else (0 if rows else -1)
    body = []
    for i, (row, bullets) in enumerate(zip(rows, shown)):
        if i == cursor_row:
            bullets = bullets[:-1] + [bullets[-1] + "<span class='wp-cursor'>▌</span>"] if bullets else ["<span class='wp-cursor'>▌</span>"]
        lines = "".join(f"<div class='wp-b'><span class='wp-dot'>●</span><span class='wp-bt'>{b}</span></div>" for b in bullets)
        body.append(f"<tr class='wp-row'><td><div class='wp-h'><span class='wp-n'>{i + 1}.</span> {_esc(row.get('title'))}</div>"
                    f"<div>{lines}</div><div class='wp-after'></div></td>{_field(row.get('lead'))}</tr>")
    out.append("<table class='wp-tbl wp-disc'>" + _cols([74.64, 25.36])
               + f"<tr>{_label('Meeting discussion')}{_label('Lead')}</tr>" + "".join(body) + "</table>")
    out.append(f"<div class='wp-foot'><div>{_esc(footer_title(iso, h.get('title')))}</div><div>{_esc(short_date(iso))}</div></div>")
    out.append("</div></div></div>")
    return "".join(out)


# ----------------------------------------------------------------------------------------------------------------------
# The Word download of the edited minutes.
#
# The page hands its new text to the app when the user pauses or leaves a box. Leaving it and pressing Download are one
# movement, so a file prepared when the page was drawn would miss the last edit. The file is therefore made at the moment
# of the click, after the page has taken in what was typed.
# ----------------------------------------------------------------------------------------------------------------------

GATE_KEY = "minutes_gate"
SETTLE = 0.2      # seconds to let a page update that the same click set off begin
PATIENCE = 4.0    # longest wait for that update to end


class Gate:
    """Tells the download thread whether the page is being redrawn: the script marks when a draw starts and when it ends.
    A draw can sit inside another (the editing page redraws alone when the user types), so draws are counted."""

    def __init__(self):
        self.depth = 0
        self.lock = threading.Lock()

    def begin(self):
        with self.lock:
            self.depth += 1

    def end(self):
        with self.lock:
            self.depth = max(0, self.depth - 1)

    def busy(self):
        return self.depth > 0


def file_builder(minutes, state, gate, settle=None, patience=None):
    """The function that makes the Word file when the download is clicked, from the newest edits."""
    def build():
        time.sleep(SETTLE if settle is None else settle)
        deadline = time.monotonic() + (PATIENCE if patience is None else patience)
        while gate.busy() and time.monotonic() < deadline:
            time.sleep(0.05)
        return minutes_docx_bytes(edited_minutes(minutes, state))
    return build


def download_button(label, builder, fallback, file_name, mime, icon=None):
    """A download button whose file is made when it is clicked. If this Streamlit cannot do that, the file made while the
    page was drawn (`fallback()`) is used, as before."""
    options = dict(file_name=file_name, mime=mime, type="primary")
    if icon:
        options["icon"] = icon
    for attempt in range(2):
        try:
            return st.download_button(label, data=builder, **options)
        except TypeError:       # this Streamlit does not know the icon
            options.pop("icon", None)
        except Exception:       # or cannot make the file at the click
            break
    return st.download_button(label, data=fallback(), **options)


# ----------------------------------------------------------------------------------------------------------------------
# The preview of the finished minutes: the Word page, which the user types into. What is typed goes into the Word file.
# ----------------------------------------------------------------------------------------------------------------------

EDIT_KEY = "minutes_edit"
RUN_COUNT_KEY = "minutes_edit_runs"


def current_state(res):
    """The edits for this run. They live in the session, not in the page, so they survive a change of view or a rerun.
    A new run starts again from what the program wrote."""
    stamp = res["run"]
    state = st.session_state.get(EDIT_KEY)
    if not state or state["stamp"] != stamp:
        ident = st.session_state.get(RUN_COUNT_KEY, 0) + 1
        st.session_state[RUN_COUNT_KEY] = ident
        state = new_state(res["result"]["minutes"], stamp, ident)
        st.session_state[EDIT_KEY] = state
    return state


def _undo(res):
    """Back to the program's minutes. The same state object is refilled, not replaced: the download made at the click
    holds that object."""
    old = st.session_state[EDIT_KEY]
    fresh = new_state(res["result"]["minutes"], old["stamp"], old["id"], old["epoch"] + 1)
    old.clear()
    old.update(fresh)


def _own_redraw(function):
    """The page redraws alone while the user types, so the rest of the screen, the download button above all, keeps the
    link it was given. A Streamlit without fragments or without downloads made on click redraws everything instead."""
    from streamlit.runtime.media_file_manager import MediaFileManager
    fragment = getattr(st, "fragment", None)
    return fragment(function) if fragment and hasattr(MediaFileManager, "add_deferred") else function


@_own_redraw
def editable_minutes(res):
    """Draws the editable page. The page has its own key for each run and each undo, so it starts again from the state
    after either."""
    gate = st.session_state.setdefault(GATE_KEY, Gate())
    gate.begin()
    try:
        _draw(res)
    finally:
        gate.end()


def _draw(res):
    minutes = res["result"]["minutes"]
    state = current_state(res)
    key = lambda name: f"med{state['id']}_{state['epoch']}_{name}"
    value = word_page(state, key("page"))
    if value is not None:
        apply_page(state, value)
    if not sync_date(state):
        shown = state["header"]["date_iso"] or "no date"
        st.warning(f"I could not read the date. The file keeps {shown}. Write it like 17 December 2026 or 2026-12-17.")
    changed = is_edited(minutes, state)
    icon_button("Undo my edits", key=key("undo"), icon=":material/undo:", type="tertiary", on_click=_undo, args=(res,),
                disabled=not changed, help="Go back to the minutes as the program wrote them.")


def icon_button(label, **options):
    """st.button with an icon. A Streamlit that does not know the icon or the quiet button type draws it without."""
    try:
        return st.button(label, **options)
    except TypeError:
        options.pop("icon", None)
        if options.get("type") == "tertiary":
            options["type"] = "secondary"
        return st.button(label, **options)


# ----------------------------------------------------------------------------------------------------------------------
# The 'Meeting minutes' option: the header from the invitation, the run, the editable preview and the Word download.
# ----------------------------------------------------------------------------------------------------------------------

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
FILL_BUTTON = "Generate minutes\u00a0\u2192"


def minutes_header(calendar, unit=None):
    """The header of the template, from the calendar invitation when there is one. Nothing is asked for before the run:
    every field is changed on the preview afterwards."""
    calendar = calendar or {}
    time_hint = f"{calendar['start']} \u2013 {calendar['end']}" if calendar.get("start") and calendar.get("end") else ""
    date = (calendar.get("date") or "").strip()
    return {**(unit or {}), "chair": calendar.get("organizer", ""), "recorded_by": "",
            "date_iso": date if date and parse_day(date) else "", "time": time_hint,
            "location": calendar.get("location", "")}


def minutes_note(transcript, num_ctx, method="agent"):
    if transcript is None:
        return
    parts = count_parts(len(transcript["utterances"]), num_ctx, method)
    if parts > 1:
        who = "an agent run" if method == "agent" else "a model call"
        st.caption(f"Too long for one prompt at {num_ctx} tokens: the minutes are written from {parts} parts, {who} each.")


def generate_minutes(choices):
    style, note, bar, picture = st.empty(), st.empty(), st.empty(), st.empty()
    style.markdown(page_style(), unsafe_allow_html=True)
    note.markdown(loading("Starting the minutes workflow. The agent may investigate the transcript before writing."), unsafe_allow_html=True)

    def on_progress(done, total, text):
        note.markdown(loading(text), unsafe_allow_html=True)
        bar.progress(min(1.0, done / max(1, total)))

    def on_live(preview):
        picture.markdown(live_html(preview), unsafe_allow_html=True)

    fields = choices["minutes"]
    try:
        result = build_minutes(
            choices["transcript"], fields=fields, attendance=choices["attendance"], num_ctx=choices["num_ctx"],
            tail_pass=choices["tail_pass"], progress=on_progress,
            style=choices.get("style", True), live=on_live, method=choices.get("method", "agent"))
        st.session_state["minutes_result"] = {"result": result, "run": time.time_ns(), "passage": choices["transcript"]["passage_id"]}
    except Exception as exc:
        st.session_state["minutes_result"] = {"error": f"{type(exc).__name__}: {exc}"}
    style.empty()
    note.empty()
    bar.empty()
    picture.empty()


def spent(seconds, tokens, text):
    """What the model call took, as measured: 'text' with {} for '31 s, 42 tokens written'. '' when it was not measured."""
    parts = ([f"{round(seconds)} s"] if seconds is not None else []) + ([f"{tokens} tokens written"] if tokens else [])
    return text.format(", ".join(parts)) if parts else ""


def agent_steps(result):
    """What the agent did, step by step: which tool it asked for, with which arguments, and what came back."""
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
        out.append("")
    with st.expander("Agent activity · tool calls and evidence trail"):
        st.caption("This is the investigation stage: see which transcript lines the agent read, which task and decision candidates it checked, and what information it retrieved. The minutes are written after this stage.")
        st.code("\n".join(out).rstrip(), language=None)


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
    agent_steps(res["result"])
