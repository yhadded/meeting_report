import json
import re

from config import MODEL, NUM_CTX
from model.ask import chat


SCOPE = (
    "You are the triage step of Meeting Notes Helper. Decide what the customer wants.\n"
    "task: 'draft_report' for a summary or report of the meeting passage, "
    "'passage_question' for a question about what was said in the passage, "
    "'none' if the request is about something else."
)

UNSUPPORTED_RULES = {
    "send email or messages": r"e-?mail|\bsend\b|forward|slack|whatsapp|\bsms\b",
    "create calendar events": r"calendar|\binvite\b",
    "browse the web": r"browse|google|search the web|look up online|website",
    "run commands": r"run (a |the )?(command|script)|\bexecute\b|\bshell\b|terminal",
}
MEETING_ID = re.compile(r"\b[A-Z]{2}\d{4}[a-z]?\b")

TASKS = ("draft_report", "passage_question", "none")
TRIAGE_SCHEMA = {"type": "object", "properties": {"task": {"type": "string", "enum": list(TASKS)}}, "required": ["task"]}


def find_unsupported(request, meeting_id):
    found = [label for label, pattern in UNSUPPORTED_RULES.items()
             if re.search(pattern, request, re.IGNORECASE)]
    other = sorted({m for m in MEETING_ID.findall(request) if m != meeting_id})
    if other:
        found.append(f"use other meetings ({', '.join(other)})")
    return found


def triage(request, meeting_id="ES2008a", num_ctx=NUM_CTX):
    response = chat(
        model=MODEL,
        messages=[
            {"role": "system", "content": SCOPE},
            {"role": "user", "content": request},
        ],
        format=TRIAGE_SCHEMA,
        options={"temperature": 0, "seed": 0, "num_ctx": num_ctx},
    )
    task = json.loads(response.message.content)["task"]
    if task not in TASKS:
        raise ValueError(f"unknown task {task!r}")
    unsupported = find_unsupported(request, meeting_id)
    if any(item.startswith("use other meetings") for item in unsupported):
        task = "none"
    return {"task": task, "unsupported": unsupported}
