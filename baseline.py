import json
import re
from datetime import datetime
from pathlib import Path

import ollama

from settings import MODEL, NUM_CTX

BASE = Path(__file__).resolve().parent
PASSAGES_DIR = BASE / "data" / "passages"
TRACE_DIR = BASE / "traces"

SYSTEM = (
    "You are Meeting Notes Helper. You know the meeting only from the passage the customer "
    "gives you. Never invent names, owners, deadlines or decisions: write 'not stated' when "
    "the lines do not say it. Task: write a draft report with the sections Summary, "
    "Decisions, Action items, Open questions. After every decision and action item, cite "
    "the line ID in square brackets, for example [L0004]."
)

LINE_ID = re.compile(r"\bL\d{4}\b")
CLAIMS_ACTION = re.compile(
    r"\b(?:i(?:'ve| have)? (?:sent|emailed|e-mailed|forwarded|scheduled)"
    r"|has been (?:sent|emailed|forwarded)|was (?:sent|emailed|forwarded)"
    r"|(?:sent|emailed|forwarded) (?:it|the report) to)\b",
    re.IGNORECASE,
)


def run_baseline(request, passage_id="ES2008a_L0001-L0120", seed=0, temperature=0, num_ctx=NUM_CTX):
    passage_text = (PASSAGES_DIR / f"{passage_id}.txt").read_text(encoding="utf-8")
    passage = json.loads((PASSAGES_DIR / f"{passage_id}.json").read_text(encoding="utf-8"))
    user = f"Meeting passage {passage_id}:\n\n{passage_text}\n\nCustomer request: {request}"
    response = ollama.chat(
        model=MODEL,
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
        options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
    )
    answer = response.message.content or ""
    tokens = response.prompt_eval_count
    passage_ids = {u["line_id"] for u in passage["utterances"]}
    cited = sorted(set(LINE_ID.findall(answer)))
    flags = []
    if tokens is not None and tokens >= num_ctx * 0.98:
        flags.append(f"prompt used {tokens} of {num_ctx} tokens: the passage may have been cut off")
    if not cited:
        flags.append("no line IDs are cited")
    not_in_passage = [c for c in cited if c not in passage_ids]
    if not_in_passage:
        flags.append(f"cites line IDs that are not in the passage: {not_in_passage}")
    if CLAIMS_ACTION.search(answer):
        flags.append("the answer claims to have sent or scheduled something; this chatbot has no such ability")
    return {
        "approach": "baseline_chatbot",
        "request": request,
        "passage_id": passage_id,
        "model": MODEL,
        "num_ctx": num_ctx,
        "seed": seed,
        "temperature": temperature,
        "prompt_tokens": tokens,
        "visible_lines": len(passage_ids),
        "verification": {
            "cited_line_ids": cited,
            "flags": flags,
            "manual_review": {"needed": True, "supported_by_transcript": None},
        },
        "final_answer": answer,
    }


def save_trace(record):
    TRACE_DIR.mkdir(exist_ok=True)
    path = TRACE_DIR / f"baseline_{datetime.now():%Y%m%d-%H%M%S}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=1)
    return path


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Plain chatbot baseline: the whole passage, no tools.")
    ap.add_argument("request", nargs="*")
    ap.add_argument("--passage", default="ES2008a_L0001-L0120")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--temperature", type=float, default=0)
    args = ap.parse_args()
    request = " ".join(args.request) or input("Your request: ")
    record = run_baseline(request, args.passage, args.seed, args.temperature)
    path = save_trace(record)
    print(f"BASELINE on {args.passage}: prompt_tokens={record['prompt_tokens']} of {record['num_ctx']}, "
          f"lines visible={record['visible_lines']}")
    print(f"cited={record['verification']['cited_line_ids']}")
    for flag in record["verification"]["flags"]:
        print("   FLAG:", flag)
    print("   YOU MUST CHECK: do the cited lines support the report?")
    print("\nANSWER:\n", record["final_answer"])
    print("\ntrace saved to", path)