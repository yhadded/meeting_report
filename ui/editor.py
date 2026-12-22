"""The editable preview and the Word download."""
import threading
import time

import streamlit as st
import streamlit.components.v1 as components

from meeting.people import faculty_people
from minutes.editing import apply_page, edited_minutes, is_edited, new_state, page_value, sync_date
from minutes.template import TITLE
from minutes.word import APOLOGY_ROWS, ATTENDEE_ROWS, COLUMNS, minutes_docx_bytes
from ui.preview import ASSETS
from ui.theme import logo_uri


_component = components.declare_component("word_page", path=str(ASSETS))



def page_args(state):
    """What the page is drawn from: the user's edits so far, plus the fixed parts of the template."""
    return {"page": dict(page_value(state), logo=logo_uri(),
                         title_default=TITLE, columns=COLUMNS, min_attendees=ATTENDEE_ROWS, min_apologies=APOLOGY_ROWS,
                         people=faculty_people())}



def word_page(state, key):
    """Draws the editable page. Returns what the page last sent back (None until the user has changed something)."""
    return _component(key=key, default=None, **page_args(state))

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

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
