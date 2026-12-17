import pandas as pd
import streamlit as st

from report.sections import report_text
from scoring.history import list_runs, read_run, settings_text
from scoring.scores import ratio_text
from ui.widgets import MARKS, with_chips


def auto_text(row, key):
    auto = row.get("auto")
    if not auto:
        return "-"
    if key == "parts":
        return ratio_text(*auto["parts"])
    return str(auto["new"])


def known_text(known):
    if not known:
        return ""
    return f"{known['passed']}/{known['tested']}" if known["tested"] else "-"


def history_view(current_passage):
    st.header("Run history")
    rows, unreadable = list_runs()
    reports = [r for r in rows if r["task"] == "draft_report"]
    if not reports:
        st.write("No saved report yet. Every run is saved in the traces folder; generate a report first.")
        return
    only_here = st.checkbox(f"Only runs of {current_passage}", value=True, key="history_here")
    shown = [r for r in reports if r["passage"] == current_passage] if only_here else reports
    if not shown:
        st.info(f"No saved report of {current_passage} yet. Untick the box to see the runs of other passages.")
        return
    table = []
    for r in shown:
        table.append({
            "When": f"{r['when']:%Y-%m-%d %H:%M}",
            "Passage": r["passage"],
            "Mode": r["mode"].replace("_", " "),
            "Seconds": round(r["seconds"]) if isinstance(r["seconds"], (int, float)) else None,
            "Decisions": r["counts"].get("Decisions"),
            "Action items": r["counts"].get("Action items"),
            "Uncertain points": r["counts"].get("Uncertain points"),
            "Meeting parts": auto_text(r, "parts"),
            "Not in meeting": auto_text(r, "new"),
            "Known points": known_text(r["known"]),
            "Prompt": r["prompt"] or "-",
            "Settings": settings_text(r["settings"]) or "-",
        })
    st.dataframe(pd.DataFrame(table), hide_index=True, width="stretch")
    notes = [f"{len(shown)} report(s), newest first."]
    if len(reports) < len(rows):
        notes.append(f"{len(rows) - len(reports)} run(s) that were not reports are not listed.")
    if unreadable:
        notes.append(f"{unreadable} trace file(s) could not be read.")
    notes.append("Meeting parts and Not in meeting are worked out from the transcript for any meeting "
                 "(see Scores under a report). "
                 "Known points need a checklist file (checklists/). "
                 "Prompt changes when the wording of the report prompts changes; '-' is a run saved before that was recorded.")
    st.caption(" ".join(notes))

    st.subheader("Compare two runs")
    if len(shown) < 2:
        st.write("Run at least two reports of this passage to compare them.")
        return
    names = {r["file"]: r for r in shown}

    def describe(file):
        r = names[file]
        seconds = f"{r['seconds']:.0f} s" if isinstance(r["seconds"], (int, float)) else "? s"
        return f"{r['when']:%d %b %H:%M} · {r['passage']} · {seconds} · prompt {r['prompt'] or '?'}"

    pick = st.columns(2)
    older = pick[0].selectbox("Run A", list(names), index=1, format_func=describe, key="cmp_a")
    newer = pick[1].selectbox("Run B", list(names), index=0, format_func=describe, key="cmp_b")
    if older == newer:
        st.info("Choose two different runs.")
        return
    a, b = names[older], names[newer]
    facts = [
        ("Seconds", lambda r: round(r["seconds"]) if isinstance(r["seconds"], (int, float)) else "-"),
        ("Mode", lambda r: r["mode"].replace("_", " ") or "-"),
        ("Prompt", lambda r: r["prompt"] or "-"),
        ("Settings", lambda r: settings_text(r["settings"]) or "-"),
        ("Decisions", lambda r: r["counts"].get("Decisions", "-")),
        ("Action items", lambda r: r["counts"].get("Action items", "-")),
        ("Uncertain points", lambda r: r["counts"].get("Uncertain points", "-")),
        ("Meeting parts", lambda r: auto_text(r, "parts")),
        ("Not in meeting", lambda r: auto_text(r, "new")),
        ("Known points", lambda r: known_text(r["known"]) or "-"),
    ]
    st.dataframe(pd.DataFrame([{"": name, "Run A": str(f(a)), "Run B": str(f(b))} for name, f in facts]),
                 hide_index=True, width="stretch")
    if a["known"] and b["known"]:
        by_a = {p["id"]: p for p in a["known"]["points"]}
        by_b = {p["id"]: p for p in b["known"]["points"]}
        ids = list(dict.fromkeys(list(by_a) + list(by_b)))
        st.dataframe(pd.DataFrame([{
            "Known point": (by_a.get(i) or by_b[i])["label"],
            "Run A": MARKS[by_a[i]["status"]] if i in by_a else "",
            "Run B": MARKS[by_b[i]["status"]] if i in by_b else "",
        } for i in ids]), hide_index=True, width="stretch")
        st.caption("✓ the report has the point, ✗ it does not, – the report has no section to look in.")
    texts = st.columns(2)
    for column, name, r in zip(texts, ("Run A", "Run B"), (a, b)):
        record = read_run(r["file"])
        with column:
            with st.container(border=True):
                st.markdown(f"**{name}** · {r['when']:%d %b %H:%M}")
                if record is None:
                    st.write("This trace file can no longer be read.")
                else:
                    st.markdown(with_chips(report_text(record)[0]))
