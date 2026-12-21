import streamlit as st

from config import NUM_CTX, UNITS
from minutes.document import OTHER, unit_fields
from tools.people import clean_rows, parse_ics, passage_speakers, suggest_status
from tools.transcript import decode, read_upload
from ui.minutes_page import (
    FILL_BUTTON,
    GATE_KEY,
    Gate,
    generate_minutes,
    minutes_header,
    minutes_note,
    show_minutes,
)
from ui.theme import APP_NAME, apply_theme, sidebar_title, status, step, topbar

MINUTES_DEFAULTS = {"num_ctx": NUM_CTX, "tail_pass": True, "style": True}


def dashboard():
    """One draw of the page. The gate tells a Word download that is being made whether this draw is still going on."""
    gate = st.session_state.setdefault(GATE_KEY, Gate())
    gate.begin()
    try:
        draw()
    finally:
        gate.end()


def draw():
    st.set_page_config(page_title=APP_NAME, layout="wide")
    apply_theme(topbar())
    choices = sidebar()
    if choices["generate"]:
        generate_minutes(choices)
    show_minutes(st.session_state.get("minutes_result"))


def transcript_upload():
    """The transcript is the meeting. Returns it as the minutes read it, or None when there is none or it cannot be read."""
    file = st.file_uploader("Upload a transcript (.txt or Word)", type=["txt", "docx"], key="transcript_file",
                            help="A text file or a Word file (.docx), one line per turn: 'Name: text' (or 'L0001 [A 49.7-54.0] text'). "
                                 "Lines without a name continue the line before. In a Word table, put the name in the first cell and the text in the next.")
    if file is None:
        return None
    try:
        transcript, info = read_upload(file.name, file.getvalue())
    except ValueError as exc:
        st.error(str(exc))
        return None
    who = ", ".join(f"{name} ({count})" for name, count in info["speakers"].items())
    status("ok", "Transcript loaded", f"{info['lines']} lines, {len(info['speakers'])} speakers: {who}. "
                                      "Check that these are the people in the meeting.")
    return transcript


def calendar_upload():
    """The calendar invitation sits next to the transcript. Returns the parsed invitation, or None."""
    st.session_state["calendar_emails"] = {}
    st.session_state["calendar_extra"] = {}
    file = st.file_uploader("Upload meeting invite (.ics)", type=["ics"], key="calendar_file",
                            help="Export the meeting invitation from Outlook, Google Calendar or Apple Calendar. It fills "
                                 "the date, time, place and chair of the minutes, and sorts the people into attendees and apologies. "
                                 "You can change all of it on the preview afterwards.")
    if file is None:
        return None
    try:
        calendar = parse_ics(decode(file.getvalue()))
    except ValueError as exc:
        st.error(str(exc))
        return None
    st.session_state["calendar_emails"] = {p["name"]: p["email"] for p in calendar["attendees"] if p["email"]}
    st.session_state["calendar_extra"] = {k: calendar.get(k, "") for k in ("title", "date", "location", "start", "end", "organizer")}
    people = len(calendar["attendees"])
    status("ok", "Invitation read", f"{calendar.get('title') or 'Meeting'}, {people} {'person' if people == 1 else 'people'}.")
    return calendar


def attendance_rows(calendar, transcript):
    """Who was present, excused or absent, from the invitation and the transcript: anyone who speaks is present, a declined
    invite is excused, everyone else is absent. The names are changed afterwards on the preview of the minutes."""
    if calendar is None or transcript is None:
        return None
    rows = clean_rows(suggest_status(calendar["attendees"], passage_speakers(transcript)))
    if not rows:
        return None
    return {"title": calendar["title"], "date": calendar["date"], "rows": rows}


def unit_choice():
    """Which department, lab or committee the minutes are for: its title and the chair's role. Every field can still be
    changed on the preview afterwards."""
    names = [u["name"] for u in UNITS]
    choice = st.selectbox("Department, lab or committee", names + [OTHER], key="unit")
    typed = ""
    if choice == OTHER:
        typed = st.text_input("Title of the meeting", key="unit_title", placeholder="e.g. AI Lab Meeting")
    return unit_fields(choice, typed)


METHODS = {
    "Agent with tools": "agent",
    "Chatbot baseline": "chatbot",
}


def method_choice():
    """Choose the evidence-gathering workflow used before the minutes are written."""
    label = st.selectbox("Method", list(METHODS), key="method")
    method = METHODS[label]

    if method == "agent":
        st.markdown(
            "**Agent workflow** · recommended\n\n"
            "1. **Investigate:** the agent reads the transcript in chunks and searches for relevant details.\n"
            "2. **Check:** it scans for tasks and possible decisions, and resolves relative deadlines when the meeting date is known.\n"
            "3. **Write:** the minutes writer turns the gathered evidence into the Word template. Each bullet is checked against transcript lines."
        )
        st.caption("The agent gathers evidence; the minutes writer creates the document. This is one combined workflow, not two separate outputs.")
    else:
        st.markdown(
            "**Chatbot baseline**\n\n"
            "The transcript is placed directly in the writing prompt. The model writes the minutes without the agent's investigation and tool-use stage."
        )
        st.caption("Use this option as a comparison with the agent workflow. Both methods produce the same editable minutes template.")
    return method


def sidebar():
    """Two cards: the files, and the details of the minutes. The button that starts the run is under them."""
    with st.sidebar:
        sidebar_title()
        with st.container(key="mn_step1"):
            step("Upload files")
            transcript = transcript_upload()
            calendar = calendar_upload()
        with st.container(key="mn_step2"):
            step("Minutes details")
            attendance = attendance_rows(calendar, transcript)
            fields = minutes_header(st.session_state.get("calendar_extra"), unit_choice())
            method = method_choice()
            minutes_note(transcript, MINUTES_DEFAULTS["num_ctx"], method)
        generate = st.button(FILL_BUTTON, type="primary", width="stretch", disabled=transcript is None)
    return dict(MINUTES_DEFAULTS, transcript=transcript, minutes=fields, attendance=attendance, method=method, generate=generate)
