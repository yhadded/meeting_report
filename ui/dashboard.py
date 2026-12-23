import re

import streamlit as st

from config import NUM_CTX, UNITS
from minutes.template import OTHER, unit_fields
from meeting.invite import parse_ics
from meeting.people import clean_rows, faculty_people, passage_speakers, suggest_status
from meeting.transcript import decode, read_upload
from ui.editor import Gate, GATE_KEY
from ui.minutes_page import FILL_BUTTON, generate_minutes, minutes_header, minutes_note, show_minutes
from ui.theme import APP_NAME, apply_theme, sidebar_title, status, step, topbar

MINUTES_DEFAULTS = {"num_ctx": NUM_CTX}
UNNAMED = re.compile(r"Speaker [A-Z]")


def dashboard():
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


def sample_line(transcript, letter):
    said = [u["text"] for u in transcript["utterances"] if u["speaker"] == letter]
    text = next((t for t in said if len(t.split()) >= 6), said[0] if said else "")
    return text if len(text) <= 90 else text[:90].rstrip() + "..."


def name_speakers(transcript, calendar):
    if transcript is None:
        return None
    unnamed = [letter for letter, name in transcript["speakers"].items() if UNNAMED.fullmatch(name)]
    if not unnamed:
        return transcript
    known = [p["name"] for p in (calendar["attendees"] if calendar else faculty_people())]
    names = dict(transcript["speakers"])
    st.markdown("**Who is speaking?**")
    for letter in unnamed:
        chosen = st.selectbox(names[letter], known, index=None, placeholder="Choose or type a name",
                              accept_new_options=True, key=f"who_{transcript['passage_id']}_{letter}")
        st.caption(f"\u201c{sample_line(transcript, letter)}\u201d")
        names[letter] = (chosen or "").strip() or names[letter]
    return dict(transcript, speakers=names)


def attendance_rows(calendar, transcript):
    if calendar is None or transcript is None:
        return None
    rows = clean_rows(suggest_status(calendar["attendees"], passage_speakers(transcript)))
    if not rows:
        return None
    return {"title": calendar["title"], "date": calendar["date"], "rows": rows}


def unit_choice():
    names = [u["name"] for u in UNITS]
    choice = st.selectbox("Department, lab or committee", names + [OTHER], key="unit")
    typed = ""
    if choice == OTHER:
        typed = st.text_input("Title of the meeting", key="unit_title", placeholder="e.g. AI Lab Meeting")
    return unit_fields(choice, typed)



def sidebar():
    with st.sidebar:
        sidebar_title()
        with st.container(key="mn_step1"):
            step("Upload files")
            transcript = transcript_upload()
            calendar = calendar_upload()
            transcript = name_speakers(transcript, calendar)
        with st.container(key="mn_step2"):
            step("Minutes details")
            attendance = attendance_rows(calendar, transcript)
            fields = minutes_header(st.session_state.get("calendar_extra"), unit_choice())
            minutes_note(transcript, MINUTES_DEFAULTS["num_ctx"])
        generate = st.button(FILL_BUTTON, type="primary", width="stretch", disabled=transcript is None)
    return dict(MINUTES_DEFAULTS, transcript=transcript, minutes=fields, attendance=attendance, generate=generate)
