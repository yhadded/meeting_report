import pandas as pd
import streamlit as st

from config import MAX_CALLS
from scoring.history import settings_text
from ui.widgets import MARKS


def scores_tab(r):
    if r.auto:
        meeting_parts_part(r)
        new_words_part(r)
    if r.checklist:
        known_points_part(r)


def meeting_parts_part(r):
    st.markdown("**Parts of the meeting**")
    parts = r.auto["parts"]
    st.table(pd.DataFrame([{
        "Lines": f"{row['first']} to {row['last']}",
        "Covered": MARKS[row["status"]],
        "Typical words of this part": ", ".join(row["words"]),
    } for row in parts["rows"]]).set_index("Lines"))
    st.caption(f"{parts['covered']} of {parts['tested']} parts are covered. A part counts as covered when the "
               "report uses two of its typical words or cites one of its lines. A ✗ is a part the report "
               "may have skipped: read it in the transcript. A part that only goes back over topics from "
               "earlier parts (a wrap-up, for example) can show a ✗ although the report covers it.")


def new_words_part(r):
    st.markdown("**Names and numbers that are not in the meeting**")
    found = new_words_found(r)
    if found:
        st.warning("The report has words that the transcript never says. " + "; ".join(found))
        st.caption("A name or number that the model made up is the most harmful kind of mistake. It can also "
                   "be a harmless rewording, so look each one up in the transcript.")
    else:
        st.success("Every name with a capital letter and every number in the report is in the transcript.")
        st.caption("Only a capitalised word inside a sentence counts as a name, and the transcript writes "
                   "numbers in words ('twenty five'), which the check understands up to 99.")


def known_points_part(r):
    checklist, score = r.checklist, r.score
    st.markdown("**Known points**")
    for problem in checklist["problems"]:
        st.warning(f"checklists/{checklist['name']}: {problem}")
    if score:
        st.table(pd.DataFrame([{
            "Known point": p["label"],
            "Found": MARKS[p["status"]],
            "In": p["section"] or ("-" if p["status"] == "skipped" else ""),
            "Report says": p["item"],
        } for p in score["points"]]).set_index("Known point"))
        notes = [f"{score['passed']} of {score['tested']} known points are in the report."]
        if score["skipped"]:
            notes.append(f"{score['skipped']} not tested: the report has no section to look in.")
        if score["left_out"]:
            notes.append(f"{score['left_out']} left out: their lines are not in this passage.")
        notes.append("A ✗ means the report does not say it, or says it in other words than the ones in "
                     f"checklists/{checklist['name']}: edit them there if the report is right. "
                     "A ✓ only means the words are there; read the line to be sure.")
        st.caption(" ".join(notes))
    elif not checklist["problems"]:
        st.caption(f"None of the points in checklists/{checklist['name']} apply to this passage.")


def new_words_found(r):
    new = r.auto["new"] if r.auto else {"names": [], "numbers": []}
    found = []
    if new["names"]:
        found.append("names: " + ", ".join(new["names"]))
    if new["numbers"]:
        found.append("numbers: " + ", ".join(new["numbers"]))
    return found


def checks_tab(r):
    for flag in r.info_flags:
        st.info(flag)
    for flag in r.warnings:
        st.warning(flag)
    found = new_words_found(r)
    if found:
        st.warning("The report has words that the transcript never says. " + "; ".join(found)
                   + ". Look each one up in the transcript.")
    if not r.warnings and not found:
        st.success("No automatic check found a problem. You still have to read the report against the meeting.")
    saved = r.verification.get("saved_paths") or []
    if saved:
        st.success("Draft saved: " + ", ".join(saved))
    st.caption("The automatic checks are simple text rules. Without line IDs they cannot compare a statement "
               "with the transcript.")


def tool_result_text(result):
    result = result or {}
    if not result.get("ok"):
        return "error: " + str(result.get("error", "failed"))
    if result.get("summary"):
        return str(result["summary"])
    return f"saved {result['path']}" if result.get("path") else f"{result.get('n_results', 0)} line(s)"


def trace_tab(r):
    record, stages = r.record, r.stages
    calls = record.get("tool_calls", [])
    st.write(f"Tool calls: {len(calls)}  |  model turns: {len(record.get('model_turns', []))}  |  "
             f"empty replies: {stages.get('model_replies', {}).get('empty_retries', 0)}")
    st.caption(f"Limit: {MAX_CALLS} tool calls per request.")
    st.caption(f"Saved trace: {r.result['trace']}")
    tracing = record.get("observability")
    if tracing and tracing.get("on"):
        st.caption(f"Phoenix tracing is on: project {tracing['project']}, {tracing['endpoint']}.")
    elif tracing:
        st.warning(f"Phoenix tracing was asked for but is off: {tracing['problem']}")
    version = record.get("prompt_id")
    if version:
        st.caption(f"Prompt version: {version}  |  settings: {settings_text(record.get('settings')) or '-'}")
    timing = stages.get("timing_seconds")
    if timing:
        st.write("Time: " + ", ".join(f"{name.replace('_', ' ')} {value:.0f} s" for name, value in timing.items()))
    rows = []
    for number, turn in enumerate(record.get("model_turns", []), 1):
        seconds = turn.get("seconds", {})
        row = {"Call": number, "Step": turn.get("step", ""), "Prompt tokens": turn.get("prompt_tokens"),
               "Output tokens": turn.get("output_tokens")}
        for key in ("load", "prompt", "generate", "total"):
            if key in seconds:
                row[f"{key.capitalize()} (s)"] = seconds[key]
        if seconds.get("prompt") and turn.get("prompt_tokens"):
            row["Prompt tokens/s"] = round(turn["prompt_tokens"] / seconds["prompt"])
        if seconds.get("generate") and turn.get("output_tokens"):
            row["Output tokens/s"] = round(turn["output_tokens"] / seconds["generate"], 1)
        rows.append(row)
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption("Times and token counts come from Ollama. A large Load value means the model was loading.")
    if calls:
        st.dataframe(pd.DataFrame([{
            "#": call.get("call_number"), "Tool": call.get("tool"), "By": call.get("by", "-"),
            "Result": tool_result_text(call.get("result")),
        } for call in calls]), hide_index=True, width="stretch")
        st.caption("By: model = the model asked for the call.")
    for number, key, title in [
        (1, "triage", "Triage"),
        (2, "information_gathering", "Information gathering"),
        (3, "action", "Action"),
        (4, "verification", "Verification and reporting"),
    ]:
        with st.expander(f"{number}. {title}"):
            st.json(stages[key], expanded=True)
