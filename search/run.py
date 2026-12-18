import json

from config import MAX_CALLS, MODEL, NUM_CTX
from core.llm import EMPTY_NUDGE, MAX_EMPTY_RETRIES, chat
from meeting.speakers import (
    parse_speakers,
    speaker_entries,
    speaker_labels,
    speaker_legend,
)
from search.prompts import DEFAULT_SECTIONS, build_system
from search.tools import TOOL_SPECS, MeetingTools
from search.triage import triage
from search.word_export import WORD_REPORT_INSTRUCTIONS, WORD_REQUEST

# The Search output never asks for line IDs in the answer.
CITE_LINES = False


def refusal(passage_id, unsupported):
    reasons = "; ".join(unsupported) if unsupported else "that request"
    return (
        f"I can't help with that ({reasons}). I can summarise or answer questions about "
        f"the supplied passage {passage_id}, and save a draft report of it."
    )


def search_loop(tools, messages, num_ctx, temperature, seed):
    empty_retries = 0
    for _ in range(MAX_CALLS + 3 + MAX_EMPTY_RETRIES):
        response = chat(
            model=MODEL,
            messages=messages,
            tools=TOOL_SPECS,
            options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
        )
        message = response.message
        messages.append(message)
        if not message.tool_calls:
            if not (message.content or "").strip() and empty_retries < MAX_EMPTY_RETRIES:
                empty_retries += 1
                messages.pop()
                messages.append({"role": "user", "content": EMPTY_NUDGE})
                continue
            return message.content
        for call in message.tool_calls:
            name = call.function.name
            result = tools.call(name, dict(call.function.arguments), by="model")
            messages.append({
                "role": "tool",
                "tool_name": name,
                "content": json.dumps(result, ensure_ascii=False),
            })
    return None


def run(request, passage_id="ES2008a_L0001-L0120", seed=0, temperature=0, output_dir=None, num_ctx=None):
    """The Search output: the model gets the search tool, not the meeting, and answers with what it finds.
    Returns the task, the speakers, the final answer and the tool calls (a saved draft is among them)."""
    num_ctx = num_ctx or NUM_CTX
    tools = MeetingTools(passage_id, **({"output_dir": output_dir} if output_dir else {}))
    speakers = parse_speakers(request) or speaker_entries(passage_id)
    labels = speaker_labels(speakers) if speakers else {}
    legend = speaker_legend(speakers, labels)
    tools.labels = labels
    verdict = triage(request, passage_id.split("_")[0], num_ctx)
    task, unsupported = verdict["task"], verdict["unsupported"]
    skill_text = WORD_REPORT_INSTRUCTIONS if task == "draft_report" and WORD_REQUEST.search(request) else None

    if task == "none":
        final = refusal(passage_id, unsupported)
    else:
        messages = [
            {"role": "system", "content": build_system(task, unsupported, skill_text=skill_text, sections=list(DEFAULT_SECTIONS),
                                                       cite=CITE_LINES, legend=legend)},
            {"role": "user", "content": request},
        ]
        final = search_loop(tools, messages, num_ctx, temperature, seed)

    return {"task": task, "speakers": speakers, "final_answer": final, "tool_calls": tools.trace}
