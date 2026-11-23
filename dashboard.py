import re
import time

import pandas as pd
import streamlit as st

import agent
from tools import PASSAGES_DIR, load_passage, meeting_of, speaker_entries

CITED = re.compile(r"\bL\d{4}\b")
DEFAULT_REQUEST = "Write a draft report of this meeting."

st.set_page_config(page_title="Meeting Notes Helper", layout="wide")


def report_text(record):
    """The report is in the final answer, or only in the saved draft when the answer is just a status line."""
    final = record["final_answer"] or ""
    if any(b["name"] for b in agent.split_sections(final)):
        return final, "answer"
    for call in reversed(record.get("tool_calls", [])):
        if call["tool"] == "save_draft_report" and isinstance(call["arguments"], dict):
            text = str(call["arguments"].get("report", ""))
            if any(b["name"] for b in agent.split_sections(text)):
                return text, "saved draft"
    return final, "answer"


def count_items(body):
    return sum(1 for text in agent.item_texts(body) if not agent.is_not_stated(text))


CHIP = re.compile(r"\[?\b(L\d{4}(?:-L?\d{3,4})?)\b\]?")


def with_chips(body):
    return CHIP.sub(lambda m: f"`{m.group(1)}`", body)


@st.cache_data
def passage_lines(passage_id):
    return len(load_passage(passage_id)["utterances"])


def passage_choices():
    names = sorted(p.stem for p in PASSAGES_DIR.glob("*.json"))
    return sorted(names, key=lambda n: (n.endswith("_full"), n))


def card(title, body, count=None, empty_note=None):
    with st.container(border=True):
        head = st.columns([4, 1])
        head[0].markdown(f"**{title}**")
        if count is not None:
            head[1].markdown(f"<div style='text-align:right;font-weight:600'>{count}</div>", unsafe_allow_html=True)
        if empty_note:
            st.caption(empty_note)
        if body:
            st.markdown(with_chips(body))


passages = passage_choices()
if not passages:
    st.error(
        f"No passages found in {PASSAGES_DIR}. Convert a meeting with convert_ami.py, "
        "then cut a passage with make_passage.py."
    )
    st.stop()

with st.sidebar:
    st.title("Meeting Notes Helper")
    default_index = passages.index("ES2008b_L0320-L0439") if "ES2008b_L0320-L0439" in passages else 0
    passage_id = st.selectbox(
        "Passage",
        passages,
        index=default_index,
        format_func=lambda p: f"{p}  ({passage_lines(p)} lines)" + ("  whole meeting" if p.endswith("_full") else ""),
    )
    st.caption(f"Model: {agent.MODEL}")
    st.subheader("Sections in the report")
    chosen = [
        name for name in agent.SECTION_CHOICES
        if st.checkbox(name, value=name in agent.DEFAULT_SECTIONS, key=f"sec_{name}")
    ]
    if not chosen:
        st.caption("Choose at least one section.")

    request = st.text_area("Request", value=DEFAULT_REQUEST, height=90)
    meeting = meeting_of(passage_id)
    known_speakers = speaker_entries(passage_id)
    if known_speakers:
        st.caption(f"**Members of {meeting}** (from data/speakers.json; to correct a name, edit that file)\n\n"
                   + "\n".join(f"- {agent.with_role(entry)}" for entry in known_speakers.values()))
    else:
        st.caption(f"No member names for {meeting} in data/speakers.json. Run collect_speakers.py to make that file.")
    with st.expander("Settings"):
        sizes = [8192, 16384, 32768]
        num_ctx = st.selectbox(
            "Context size (tokens)", sizes,
            index=sizes.index(agent.NUM_CTX) if agent.NUM_CTX in sizes else len(sizes) - 1,
            help="The whole meeting goes in one call when it fits. A bigger value needs more GPU memory. "
                 "If `ollama ps` stops saying 100% GPU, choose a smaller one.",
        )
        seed = st.number_input("Seed", min_value=0, max_value=100000, value=0, step=1)
        temperature = st.slider("Temperature", 0.0, 1.0, 0.0, 0.1)
        search_only = st.checkbox("Search only (the model does not get the whole passage)", value=False)
        force_windows = st.checkbox("Read in parts even if the passage fits", value=False)
        cite_lines = st.checkbox(
            "Cite line IDs in the report", value=False,
            help="Off: a clean report with no line IDs. On: every item ends with the lines it comes from, "
                 "and you get a Cited lines tab and citation checks.",
        )
        names_in_lines = st.checkbox(
            "Put speaker names in the transcript", value=True,
            help="On: each line starts with the speaker's name instead of a letter (about one extra token per "
                 "line). Off: the lines keep the letters and the names only go into the instructions. "
                 "Needs a speaker list.",
        )
        action_pass = st.checkbox(
            "Extra pass for action items", value=False,
            help="One short extra call that reads only the lines that look like tasks and adds the action "
                 "items the main call missed. It only runs when the report has an Action items section.",
        )
    if agent.needs_parts(passage_lines(passage_id), num_ctx):
        st.caption(
            f"Too long for one prompt at {num_ctx} tokens: the agent reads it in "
            f"{len(agent.window_ranges(passage_lines(passage_id)))} parts, one model call each."
        )
    run = st.button("Generate report", type="primary", width="stretch", disabled=not chosen)

if run:
    full_request = request.strip() or DEFAULT_REQUEST
    started = time.time()
    note, bar = st.empty(), st.empty()
    note.info("Running the agent. This can take a minute or two. A meeting that does not fit in one prompt is read in parts.")

    def on_progress(done, total, text):
        bar.progress(done / total, text=text)

    try:
        record = agent.run(
            full_request, passage_id, int(seed), float(temperature),
            search_only=search_only, sections=chosen,
            force_windows=force_windows, progress=on_progress, num_ctx=int(num_ctx),
            action_pass=action_pass, cite_lines=cite_lines,
            auto_speakers=True, name_in_lines=names_in_lines,
        )
        trace_path = agent.save_trace(record)
        st.session_state["result"] = {
            "record": record,
            "trace": str(trace_path),
            "seconds": time.time() - started,
            "sections": list(chosen),
            "passage": passage_id,
            "cite": cite_lines,
        }
    except Exception as exc:
        st.session_state["result"] = {"error": f"{type(exc).__name__}: {exc}"}
    note.empty()
    bar.empty()

result = st.session_state.get("result")
st.header("Meeting report")

if result is None:
    st.write("Choose a passage and the sections you want in the report, then press **Generate report**.")
    st.caption(
        "The agent reads the passage and writes only the chosen sections. "
        "Read the draft against the meeting before relying on it."
    )
    st.stop()

if "error" in result:
    st.error(f"The agent could not run: {result['error']}")
    st.caption("Check that Ollama is running (`ollama list`) and that the model is installed.")
    st.stop()

record = result["record"]
cite = result.get("cite", True)
stages = record["stages"]
verification = stages["verification"]
gathering = stages["information_gathering"]
final, source = report_text(record)
task = stages["triage"]["task"]
lines_by_id = {u["line_id"]: u for u in load_passage(result["passage"])["utterances"]}
speaker_names = agent.speaker_labels(gathering.get("speakers", {}).get("list") or {})
cited = [i for i in dict.fromkeys(CITED.findall(final))]

flags = verification.get("flags", [])
info_flags = [f for f in flags if f.startswith(("mode:", "info:", "no save was requested"))]
warnings = [f for f in flags if f not in info_flags]

blocks = agent.split_sections(final)
by_name = {}
for b in blocks:
    if b["name"] and b["name"] not in by_name:
        by_name[b["name"]] = b
selected = [n for n in agent.SECTION_CHOICES if st.session_state.get(f"sec_{n}")]
generated = result["sections"]

st.caption(
    f"{result['passage']}  |  {agent.MODEL}  |  mode: {gathering['mode'].replace('_', ' ')}  |  "
    f"{result['seconds']:.0f} s"
)

if task == "none":
    st.warning(final or "The request was refused.")
    st.stop()

tiles = st.columns(5 if cite else 4)
for column, name in zip(tiles[:3], ["Decisions", "Action items", "Open questions"]):
    block = by_name.get(name)
    if task != "draft_report":
        continue
    if block is None:
        column.metric(name, "-", help="Not in this report")
    else:
        count = count_items(block["body"])
        column.metric(name, count, help="The report says 'Not stated'." if count == 0 else None)
if cite:
    tiles[3].metric("Cited lines", len([c for c in cited if c in lines_by_id]))
tiles[-1].metric("Checks to look at", len(warnings))

# One tab per member of the meeting, with the action items the report gives them.
members = gathering.get("speakers", {}).get("list") or {}
member_tasks = None
if task == "draft_report" and members:
    member_tasks = agent.tasks_by_member(final, members, agent.speaker_labels(members))
member_tabs = []   # (tab title, key)
if members and task == "draft_report":
    for letter in members:
        label = agent.speaker_labels(members)[letter]
        count = len(member_tasks["members"][letter]) + len(member_tasks["everyone"]) if member_tasks else None
        member_tabs.append((f"{label} ({count})" if count is not None else label, letter))
    if member_tasks and member_tasks["unassigned"]:
        member_tabs.append((f"Unassigned ({len(member_tasks['unassigned'])})", "unassigned"))

titles = ["Report"] + [t for t, _ in member_tabs] + (["Cited lines"] if cite else []) + ["Checks", "Trace"]
made = dict(zip(titles, st.tabs(titles)))
tab_report, tab_checks, tab_trace = made["Report"], made["Checks"], made["Trace"]
tab_lines = made.get("Cited lines")

with tab_report:
    if cite and task == "draft_report" and not cited:
        st.warning("The report cites no line IDs, so nothing in it can be checked against the transcript. "
                   "Treat it as unverified, or run it again.")
    elif cite and any(f.startswith("the main report cites no line IDs") for f in warnings):
        st.warning("Only the action items cite lines. The rest of the report cites no line IDs, so it cannot "
                   "be checked against the transcript. Treat those sections as unverified, or run it again.")
    missing_now = [n for n in selected if n not in generated]
    if missing_now:
        st.info("Run again to add: " + ", ".join(missing_now))
    shown = [n for n in agent.SECTION_CHOICES if n in selected and n in generated]

    if source == "saved draft":
        st.caption("The final answer was only a status message. This report is the text the model saved.")
    if not any(b["name"] for b in blocks):
        card("Answer", final)
    else:
        def draw(name):
            block = by_name.get(name)
            if block is None:
                card(name, "", empty_note="The model did not write this section.")
            else:
                count = count_items(block["body"]) if name != "Summary" else None
                note = "The report says 'Not stated'." if count == 0 else None
                card(name, block["body"], count, note)

        if "Summary" in shown:
            draw("Summary")
        rest = [n for n in shown if n != "Summary"]
        for i in range(0, len(rest), 2):
            columns = st.columns(2)
            for column, name in zip(columns, rest[i:i + 2]):
                with column:
                    draw(name)
        others = [b for b in blocks if not b["name"] or b["name"] not in shown]
        if others:
            with st.expander("Other text (not in the chosen sections)"):
                for block in others:
                    st.markdown(f"**{block['title']}**")
                    st.markdown(with_chips(block["body"]))
    st.caption("Draft only. Check the cited lines before relying on it." if cite
               else "Draft only. Read it against the meeting before relying on it.")

for title, key in member_tabs:
    with made[title]:
        if member_tasks is None:
            if "Action items" not in generated:
                st.info("Action items were not part of this run. Tick Action items and run again.")
            else:
                st.info("The report has no Action items section, so there is nothing to list for this person.")
            continue
        if key == "unassigned":
            st.markdown("**Action items with no clear owner**")
            st.caption("The report gives no owner, or an owner that is not a member of this meeting.")
            card("Unassigned", "\n".join(f"- {t}" for t in member_tasks["unassigned"]), len(member_tasks["unassigned"]))
            continue
        name, role = agent.split_entry(members[key])
        st.markdown(f"**{name}**" + (f", {role}" if role else ""))
        own = member_tasks["members"][key]
        card("Tasks to complete", "\n".join(f"- {t}" for t in own), len(own),
             empty_note=None if own else f"The report gives no action item to {name.split()[0] if name else key} alone.")
        if member_tasks["everyone"]:
            card("For everyone", "\n".join(f"- {t}" for t in member_tasks["everyone"]), len(member_tasks["everyone"]))
        st.caption("Taken from the report's Action items by owner. An item that names two people is listed for both. "
                   "A task the report missed is not here.")

if tab_lines is not None:
    with tab_lines:
        if not cited:
            st.write("The report cites no lines.")
        else:
            rows = []
            for line_id in cited:
                line = lines_by_id.get(line_id)
                rows.append({
                    "Line": line_id,
                    "Speaker": speaker_names.get(line["speaker"], line["speaker"]) if line else "",
                    "Text": line["text"] if line else "This line is not in the passage.",
                })
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            st.caption("Read each line and check that it supports the statement that cites it.")

with tab_checks:
    for flag in info_flags:
        st.info(flag)
    for flag in warnings:
        st.warning(flag)
    if not warnings:
        st.success("No automatic check found a problem. You still have to read the cited lines." if cite
                   else "No automatic check found a problem. You still have to read the report against the meeting.")
    saved = verification.get("saved_paths") or []
    if saved:
        st.success("Draft saved: " + ", ".join(saved))
    st.caption("The automatic checks are simple text rules. They miss wrong line citations." if cite
               else "The automatic checks are simple text rules. Without line IDs they cannot compare a statement "
                    "with the transcript.")

with tab_trace:
    calls = record.get("tool_calls", [])
    st.write(f"Tool calls: {len(calls)} of {agent.MAX_CALLS}  |  model turns: {len(record.get('model_turns', []))}  |  "
             f"empty replies: {stages.get('model_replies', {}).get('empty_retries', 0)}")
    st.caption(f"Saved trace: {result['trace']}")
    timing = stages.get("timing_seconds")
    if timing:
        st.write("Time: " + ", ".join(f"{name.replace('_', ' ')} {value:.0f} s" for name, value in timing.items()))
    rows = []
    for number, turn in enumerate(record.get("model_turns", []), 1):
        seconds = turn.get("seconds", {})
        row = {"Call": number, "Prompt tokens": turn.get("prompt_tokens"), "Output tokens": turn.get("output_tokens")}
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
    for number, key, title in [
        (1, "triage", "Triage"),
        (2, "information_gathering", "Information gathering"),
        (3, "action", "Action"),
        (4, "verification", "Verification and reporting"),
    ]:
        with st.expander(f"{number}. {title}"):
            st.json(stages[key], expanded=True)