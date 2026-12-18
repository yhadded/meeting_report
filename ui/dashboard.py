import streamlit as st

from config import NUM_CTX, PASSAGES_DIR
from meeting.attendance import clean_rows, parse_ics, passage_speakers, suggest_status
from meeting.passages import meeting_of, passage_choices
from meeting.upload import decode, save_upload
from minutes.units import OTHER, load_units, unit_fields
from ui.minutes_download import GATE_KEY, Gate
from ui.minutes_view import (
    FILL_BUTTON,
    generate_minutes,
    minutes_header,
    minutes_note,
    show_minutes,
)
from ui.search_view import generate_report, show_result
from ui.theme import apply_theme
from ui.workspace import APP_NAME, sidebar_title, status, step, topbar

OUTPUTS = ["Meeting minutes", "Search"]
SEARCH_BUTTON = "Search the meeting\u00a0\u2192"
SEARCH_PLACEHOLDER = "What do you want to find in the meeting? For example: what was decided about the budget?"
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
    if not passage_choices():
        st.error(f"No whole meetings found in {PASSAGES_DIR}.")
        st.stop()

    choices = sidebar()
    minutes = choices["output"] == "Meeting minutes"
    if choices["generate"]:
        generate_minutes(choices) if minutes else generate_report(choices)

    if minutes:
        show_minutes(st.session_state.get("minutes_result"))
        st.stop()
    show_result(st.session_state.get("result"), SEARCH_BUTTON)


def transcript_upload():
    file = st.file_uploader("Upload a transcript (.txt or Word)", type=["txt", "docx"], key="transcript_file",
                            help="A text file or a Word file (.docx), one line per turn: 'Name: text'. Lines without a name "
                                 "continue the line before. In a Word table, put the name in the first cell and the text in the next.")
    if file is None:
        return
    marker = (file.name, file.size)
    if st.session_state.get("transcript_marker") != marker:
        st.session_state["transcript_marker"] = marker
        try:
            passage_id, info = save_upload(file.name, file.getvalue())
            st.session_state["meeting"] = passage_id
            st.session_state["transcript_info"] = info
        except ValueError as exc:
            st.session_state["transcript_info"] = str(exc)
    info = st.session_state.get("transcript_info")
    if isinstance(info, dict):
        who = ", ".join(f"{name} ({count})" for name, count in info["speakers"].items())
        status("ok", "Transcript loaded", f"{info['lines']} lines, {len(info['speakers'])} speakers: {who}. "
                                          "Check that these are the people in the meeting.")
    elif info:
        st.error(info)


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


def attendance_rows(calendar, passage_id):
    """Who was present, excused or absent, from the invitation and the transcript: anyone who speaks is present, a declined
    invite is excused, everyone else is absent. The names are changed afterwards on the preview of the minutes."""
    if calendar is None:
        return None
    rows = clean_rows(suggest_status(calendar["attendees"], passage_speakers(passage_id)))
    if not rows:
        return None
    return {"title": calendar["title"], "date": calendar["date"], "rows": rows}


def unit_choice():
    """Which department, lab or committee the minutes are for: its title and the chair's role. Every field can still be
    changed on the preview afterwards."""
    names = [u["name"] for u in load_units()]
    choice = st.selectbox("Department, lab or committee", names + [OTHER], key="unit")
    typed = ""
    if choice == OTHER:
        typed = st.text_input("Title of the meeting", key="unit_title", placeholder="e.g. AI Lab Meeting")
    return unit_fields(choice, typed)


def sidebar():
    """Three cards, one for each step: the files, the meeting, the output. The button that starts the run is under them."""
    with st.sidebar:
        sidebar_title()
        with st.container(key="mn_step1"):
            step("Upload files")
            transcript_upload()
            calendar = calendar_upload()
        passages = passage_choices()
        if st.session_state.get("meeting") not in passages:
            st.session_state["meeting"] = "ES2008b_full" if "ES2008b_full" in passages else passages[0]
        with st.container(key="mn_step2"):
            step("Select meeting")
            passage_id = st.selectbox("Meeting", passages, key="meeting", format_func=meeting_of, label_visibility="collapsed")
        with st.container(key="mn_step3"):
            step("Choose output")
            output = st.radio("Output", OUTPUTS, key="output", label_visibility="collapsed")
            if output == "Meeting minutes":
                attendance = attendance_rows(calendar, passage_id)
                fields = minutes_header(st.session_state.get("calendar_extra"), unit_choice())
                minutes_note(passage_id, MINUTES_DEFAULTS["num_ctx"])
            else:
                request = st.text_area("What do you want to find?", key="request", height=110, placeholder=SEARCH_PLACEHOLDER)
        if output == "Meeting minutes":
            generate = st.button(FILL_BUTTON, type="primary", width="stretch")
            return dict(MINUTES_DEFAULTS, passage_id=passage_id, output=output, minutes=fields, attendance=attendance,
                        generate=generate)
        generate = st.button(SEARCH_BUTTON, type="primary", width="stretch", disabled=not request.strip())
    return dict(passage_id=passage_id, output=output, request=request.strip(), generate=generate, num_ctx=NUM_CTX)
