"""The Search page: start a search and draw the answer."""
import functools
import time
from types import SimpleNamespace

import streamlit as st

from config import MODEL
from meeting import meeting_of, speaker_labels
from model import (
    NO_OWNER,
    OWNER_PART,
    count_items,
    report_text,
    split_entry,
    split_sections,
    tasks_by_member,
)
from search import DEFAULT_REQUEST, SECTION_CHOICES, docx_bytes, run
from ui.theme import card, loading, search_empty, with_chips

# ----------------------------------------------------------------------------------------------------------------------
# The Search output: start a search, and draw its answer (the report, its sections, and the action items by person).
# ----------------------------------------------------------------------------------------------------------------------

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


def show_result(result, button="Search the meeting"):
    if result is None:
        search_empty(button)
        st.stop()
    st.header("Search the meeting")
    if "error" in result:
        st.error(f"The agent could not run: {result['error']}")
        st.caption("Check that Ollama is running (`ollama list`) and that the model is installed.")
        st.stop()

    r = unpack(result)
    st.caption(f"{result['passage']}  |  {MODEL}  |  {result['seconds']:.0f} s")
    if r.task == "none":
        st.warning(r.final or "The request was refused.")
        st.stop()

    pages = [("Answer", report_tab)]
    pages += [(title, functools.partial(member_tab, key=key)) for title, key in member_tab_titles(r)]
    for tab, (_, draw) in zip(st.tabs([title for title, _ in pages]), pages):
        with tab:
            draw(r)


def member_tab_titles(r):
    if not (r.members and r.task == "draft_report"):
        return []
    titles = []
    for letter in r.members:
        label = r.speaker_names[letter]
        if r.member_tasks:
            count = len(r.member_tasks["members"][letter]) + len(r.member_tasks["everyone"])
            titles.append((f"{label} ({count})", letter))
        else:
            titles.append((label, letter))
    if r.member_tasks and r.member_tasks["unassigned"]:
        titles.append((f"Unassigned ({len(r.member_tasks['unassigned'])})", "unassigned"))
    return titles


def without_owner(text):
    match = OWNER_PART.search(text)
    if match and match.group(1).strip(" .").lower() in NO_OWNER:
        return text[:match.start()].rstrip(" ,;-")
    return text


def action_items_by_person(r):
    tasks = r.member_tasks
    if not tasks:
        return None
    groups = []
    for letter, entry in r.members.items():
        own = tasks["members"][letter]
        if own:
            name, role = split_entry(entry)
            groups.append(f"**{name}" + (f", {role}" if role else "") + "**\n\n" + "\n".join(f"- {t}" for t in own))
    if tasks["everyone"]:
        groups.append("**For everyone**\n\n" + "\n".join(f"- {t}" for t in tasks["everyone"]))
    if tasks["unassigned"]:
        groups.append("**Unassigned**\n\n" + "\n".join(f"- {without_owner(t)}" for t in tasks["unassigned"]))
    return "\n\n".join(groups) or None


def section_body(r, name):
    block = r.by_name[name]
    arranged = action_items_by_person(r) if name == "Action items" else None
    return arranged or block["body"]


def section_card(r, name, other_text=False):
    block = r.by_name.get(name)
    if block is None:
        card(name, "", empty_note="The model did not write this section." + (" Its other text is at the bottom." if other_text else ""))
    else:
        count = count_items(block["body"]) if name != "Summary" else None
        card(name, section_body(r, name), count, "The report says 'Not stated'." if count == 0 else None)


def word_report(r, shown):
    named = [n for n in shown if n in r.by_name]
    if not named:
        return r.final
    return "\n\n".join(f"### {name}\n\n{section_body(r, name)}" for name in named)


def word_button(r, shown):
    try:
        data = docx_bytes(word_report(r, shown), r.result["passage"])
    except ImportError:
        st.caption("Word download needs the python-docx package: `pip install python-docx`.")
        return
    st.download_button(
        "Download as Word", data, file_name=f"{meeting_of(r.result['passage'])}_report.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


def report_tab(r):
    shown = list(SECTION_CHOICES)

    if r.task == "draft_report":
        word_button(r, shown)

    if r.source == "saved draft":
        st.caption("The final answer was only a status message. This report is the text the model saved.")
    if not any(b["name"] for b in r.blocks):
        card("Answer", r.final)
    else:
        status = next((b for b in r.blocks if b["title"] == "Save status"), None)
        others = [b for b in r.blocks if (not b["name"] or b["name"] not in shown) and b is not status]
        if "Summary" in shown:
            section_card(r, "Summary", bool(others))
        rest = [n for n in shown if n != "Summary"]
        for i in range(0, len(rest), 2):
            for column, name in zip(st.columns(2), rest[i:i + 2]):
                with column:
                    section_card(r, name, bool(others))
        if others:
            title = "Other text (not in the chosen sections)"
            missing = any(n not in r.by_name for n in shown)
            with st.container(border=True) if missing else st.expander(title):
                if missing:
                    st.markdown(f"**{title}**")
                for block in others:
                    st.markdown(f"**{block['title']}**")
                    st.markdown(with_chips(block["body"]))
        if status and status["body"]:
            st.caption(status["body"])
    st.caption("Draft only. Read it against the meeting before relying on it.")


def member_tab(r, key):
    tasks = r.member_tasks
    if tasks is None:
        st.info("The report has no Action items section, so there is nothing to list for this person.")
        return
    if key == "unassigned":
        st.markdown("**Action items with no clear owner**")
        st.caption("The report gives no owner, or an owner that is not a member of this meeting.")
        card("Unassigned", "\n".join(f"- {t}" for t in tasks["unassigned"]), len(tasks["unassigned"]))
        return
    name, role = split_entry(r.members[key])
    st.markdown(f"**{name}**" + (f", {role}" if role else ""))
    own = tasks["members"][key]
    card("Tasks to complete", "\n".join(f"- {t}" for t in own), len(own),
         empty_note=None if own else f"The report gives no action item to {name.split()[0] if name else key} alone.")
    if tasks["everyone"]:
        card("For everyone", "\n".join(f"- {t}" for t in tasks["everyone"]), len(tasks["everyone"]))
    st.caption("Taken from the report's Action items by owner. An item is listed for the person it starts with, or "
               "for each person named as owner. A task the report missed is not here.")
