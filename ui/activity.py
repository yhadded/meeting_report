"""What the agent did, step by step, under the minutes."""
import streamlit as st

from model.agent import describe




def spent(seconds, tokens, text):
    """What the model call took, as measured: 'text' with {} for '31 s, 42 tokens written'. '' when it was not measured."""
    parts = ([f"{round(seconds)} s"] if seconds is not None else []) + ([f"{tokens} tokens written"] if tokens else [])
    return text.format(", ".join(parts)) if parts else ""



def agent_steps(result):
    """What the agent did, step by step: which tool it asked for, with which arguments, and what came back."""
    trace = result.get("trace") or {}
    if trace.get("method") != "agent" or not trace.get("parts"):
        return
    out = []
    for part in trace["parts"]:
        a, b = part["lines"]
        out.append(f"Part {part['part']} (lines {a}-{b}): read {part['read']} of {part['of']} lines, "
                   f"{part['model_calls']} model calls{spent(part.get('seconds'), part.get('tokens'), ', {} in all')}, ended because {part['stopped']}.")
        for i, step in enumerate(part["steps"], 1):
            call = describe(step) if step["tool"] != "(program)" else "(program)"
            mark = "" if step["ok"] else "  [not run]"
            text = "  [call written as text]" if step.get("from_text") else ""
            out.append(f"  {i:>2}. {call}  ->  {step['summary']}{mark}{text}{spent(step.get('seconds'), step.get('tokens'), '  [model: {}]')}")
            if step.get("text"):
                out.append(f"        the reply also held: {step['text']!r}")
        out.append("")
    if trace.get("removed"):
        out.append("Seen in the live view but removed by the checks:")
        out += [f"  - {item['text']}  ({item['why']})" for item in trace["removed"]]
    with st.expander("Agent activity · tool calls and evidence trail"):
        st.caption("This is the investigation stage: see which transcript lines the agent read, and which task lines, decision candidates and dates the program then found. The minutes are written after this stage.")
        st.code("\n".join(out).rstrip(), language=None)
