import html
import math
import re
import threading
import time
from functools import lru_cache
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from meeting.dates import long_date, short_date
from meeting.transcript import faculty_people
from minutes.template import (apply_page, edited_minutes, footer_title, is_edited, new_state, page_value,
    second_title, sync_date, TITLE)
from minutes.word import APOLOGY_ROWS, ATTENDEE_ROWS, COLUMNS, minutes_docx_bytes
from ui.theme import logo_uri


ASSETS = Path(__file__).parent / "page_assets"



@lru_cache(maxsize=1)
def _css():
    css = (ASSETS / "page.css").read_text(encoding="utf-8")
    return re.sub(r"\s+", " ", re.sub(r"/\*.*?\*/", "", css, flags=re.S)).strip()



def page_style():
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
    filled = [i for i, bullets in enumerate(shown) if bullets]
    cursor_row = filled[-1] if filled else (0 if rows else -1)
    body = []
    for i, (row, bullets) in enumerate(zip(rows, shown)):
        if i == cursor_row:
            bullets = bullets[:-1] + [bullets[-1] + "<span class='wp-cursor'>▌</span>"] if bullets else ["<span class='wp-cursor'>▌</span>"]
        lines = "".join(f"<div class='wp-b'><span class='wp-dot'>●</span><span class='wp-bt'>{b}</span></div>" for b in bullets)
        body.append(f"<tr class='wp-row'><td><div class='wp-h'>{_esc(row.get('title'))}</div>"
                    f"<div>{lines}</div><div class='wp-after'></div></td>{_field(row.get('lead'))}</tr>")
    out.append("<table class='wp-tbl wp-disc'>" + _cols([74.64, 25.36])
               + f"<tr>{_label('Meeting discussion')}{_label('Lead')}</tr>" + "".join(body) + "</table>")
    out.append(f"<div class='wp-recorded'><b>Minutes recorded by:</b> {_esc(h.get('recorded_by'))}<b class='wp-sign'>Signature:</b></div>")
    out.append(f"<div class='wp-foot'><div>{_esc(footer_title(iso, h.get('title')))}</div><div>{_esc(short_date(iso))}</div></div>")
    out.append("</div></div></div>")
    return "".join(out)


_component = components.declare_component("word_page", path=str(ASSETS))



def page_args(state):
    return {"page": dict(page_value(state), logo=logo_uri(),
                         title_default=TITLE, columns=COLUMNS, min_attendees=ATTENDEE_ROWS, min_apologies=APOLOGY_ROWS,
                         people=faculty_people())}



def word_page(state, key):
    return _component(key=key, default=None, **page_args(state))

GATE_KEY = "minutes_gate"

SETTLE = 0.2

PATIENCE = 4.0



class Gate:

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
    def build():
        time.sleep(SETTLE if settle is None else settle)
        deadline = time.monotonic() + (PATIENCE if patience is None else patience)
        while gate.busy() and time.monotonic() < deadline:
            time.sleep(0.05)
        return minutes_docx_bytes(edited_minutes(minutes, state))
    return build



def download_button(label, builder, fallback, file_name, mime, icon=None):
    options = dict(file_name=file_name, mime=mime, type="primary")
    if icon:
        options["icon"] = icon
    for attempt in range(2):
        try:
            return st.download_button(label, data=builder, **options)
        except TypeError:
            options.pop("icon", None)
        except Exception:
            break
    return st.download_button(label, data=fallback(), **options)

EDIT_KEY = "minutes_edit"

RUN_COUNT_KEY = "minutes_edit_runs"



def current_state(res):
    stamp = res["run"]
    state = st.session_state.get(EDIT_KEY)
    if not state or state["stamp"] != stamp:
        ident = st.session_state.get(RUN_COUNT_KEY, 0) + 1
        st.session_state[RUN_COUNT_KEY] = ident
        state = new_state(res["result"]["minutes"], stamp, ident)
        st.session_state[EDIT_KEY] = state
    return state



def _undo(res):
    old = st.session_state[EDIT_KEY]
    fresh = new_state(res["result"]["minutes"], old["stamp"], old["id"], old["epoch"] + 1)
    old.clear()
    old.update(fresh)



def _own_redraw(function):
    from streamlit.runtime.media_file_manager import MediaFileManager
    fragment = getattr(st, "fragment", None)
    return fragment(function) if fragment and hasattr(MediaFileManager, "add_deferred") else function



@_own_redraw
def editable_minutes(res):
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
    try:
        return st.button(label, **options)
    except TypeError:
        options.pop("icon", None)
        if options.get("type") == "tertiary":
            options["type"] = "secondary"
        return st.button(label, **options)

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
