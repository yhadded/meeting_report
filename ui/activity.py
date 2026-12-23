import streamlit as st

from model.agent import describe




def spent(seconds, tokens, text):
    parts = ([f"{round(seconds)} s"] if seconds is not None else []) + ([f"{tokens} tokens written"] if tokens else [])
    return text.format(", ".join(parts)) if parts else ""



def agent_steps(result):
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
        if part.get("names"):
            out.append("  Speakers named: " + "; ".join(f"{k} = {v}" for k, v in part["names"].items()))
        out.append("")
    with st.expander("Agent activity · tool calls and evidence trail"):
        st.caption("This is the investigation stage: see which transcript lines the agent read. The minutes are written after this stage.")
        st.code("\n".join(out).rstrip(), language=None)
