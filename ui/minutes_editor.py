"""The preview of the finished minutes: the Word page, which the user types into. What is typed goes into the Word file."""
import streamlit as st

from minutes.edit import apply_page, is_edited, new_state, sync_date
from ui.minutes_download import GATE_KEY, Gate
from ui.word_page import word_page

EDIT_KEY = "minutes_edit"
RUN_COUNT_KEY = "minutes_edit_runs"
FOCUS_KEY = "minutes_focus"   # set by the Edit button: the next draw of the page puts the cursor in its first field


def current_state(res):
    """The edits for this run. They live in the session, not in the page, so they survive a change of view or a rerun.
    A new run starts again from what the program wrote."""
    stamp = res["trace"]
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
    value = word_page(state, key("page"), bool(st.session_state.pop(FOCUS_KEY, False)))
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
