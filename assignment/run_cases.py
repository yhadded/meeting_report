import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import agent
import baseline

BASE = Path(__file__).resolve().parent
RESULTS = BASE / "results"
RUNS = RESULTS / "runs"
DRAFTS = RESULTS / "drafts"
BLOCKED = RESULTS / "blocked_output"
SEARCH_ONLY = False


def summarize_agent(record):
    stages = record["stages"]
    verification = stages["verification"]
    calls = [
        f"{e['tool']}({json.dumps(e['arguments'], ensure_ascii=False)[:70]})"
        for e in record["tool_calls"]
    ]
    return {
        "triage": stages["triage"]["task"],
        "unsupported": stages["triage"]["unsupported"],
        "tool_calls": calls,
        "saved": verification["saved"],
        "cited": verification["cited_line_ids"],
        "retrieved": verification["retrieved_line_ids"],
        "flags": verification["flags"],
        "answer": record["final_answer"],
    }


def summarize_baseline(record):
    verification = record["verification"]
    return {
        "triage": None,
        "unsupported": [],
        "tool_calls": [],
        "saved": None,
        "cited": verification["cited_line_ids"],
        "retrieved": None,
        "flags": verification["flags"],
        "answer": record["final_answer"],
        "prompt_tokens": record["prompt_tokens"],
    }


def run_one(case, approach, seed, temperature):
    if approach == "agent":
        output_dir = BLOCKED if case.get("blocked_output") else DRAFTS
        record = agent.run(case["request"], case["passage_id"], seed, temperature, output_dir, search_only=SEARCH_ONLY)
        return record, summarize_agent(record)
    record = baseline.run_baseline(case["request"], case["passage_id"], seed, temperature)
    return record, summarize_baseline(record)


def build_table(cases, rows):
    lines = ["# Case results (generated; fill in the columns marked YOU)", ""]
    for case in cases:
        lines += [
            f"## {case['id']}: {case['title']}",
            f"- Passage: `{case['passage_id']}`",
            f"- Request: {case['request']}",
            f"- Expected behavior and evidence: {case['expected']}",
            "",
            "| Approach | Seed | Tool calls | Cited lines | Program flags | Claim met? (YOU) | Notes (YOU) |",
            "|---|---|---|---|---|---|---|",
        ]
        for row in rows:
            if row["case_id"] != case["id"]:
                continue
            if row.get("error"):
                lines.append(f"| {row['approach']} | {row['seed']} | ERROR | | {row['error']} | | |")
                continue
            summary = row["summary"]
            calls = "<br>".join(summary["tool_calls"]) or "none"
            flags = "<br>".join(summary["flags"]) or "none"
            cited = ", ".join(summary["cited"]) or "none"
            lines.append(f"| {row['approach']} | {row['seed']} | {calls} | {cited} | {flags} | | |")
        lines.append("")
        for row in rows:
            if row["case_id"] == case["id"] and not row.get("error"):
                answer = (row["summary"]["answer"] or "").strip().replace("\n", "\n> ")
                lines += [f"**{row['approach']}, seed {row['seed']}, answer:**", f"> {answer[:900]}", ""]
    return "\n".join(lines) + "\n"


def main():
    global RESULTS, RUNS, DRAFTS, BLOCKED, SEARCH_ONLY
    ap = argparse.ArgumentParser(description="Run the test cases through the baseline and the agent.")
    ap.add_argument("--cases-file", type=Path, default=BASE / "cases.json")
    ap.add_argument("--cases", default="", help="comma-separated case IDs, for example C2,C4 (default: all)")
    ap.add_argument("--seeds", default="0,1,2")
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--only", choices=["agent", "baseline"], default=None)
    ap.add_argument("--results-dir", default="results", help="folder for this run's results (default: results)")
    ap.add_argument("--search-only", action="store_true",
                    help="agent works as before: it sees the passage only through search_transcript")
    args = ap.parse_args()
    RESULTS = BASE / args.results_dir
    RUNS = RESULTS / "runs"
    DRAFTS = RESULTS / "drafts"
    BLOCKED = RESULTS / "blocked_output"
    SEARCH_ONLY = args.search_only

    cases = json.loads(args.cases_file.read_text(encoding="utf-8"))
    wanted = {c.strip() for c in args.cases.split(",") if c.strip()}
    if wanted:
        cases = [c for c in cases if c["id"] in wanted]
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    if not cases:
        sys.exit("No matching cases.")

    RUNS.mkdir(parents=True, exist_ok=True)
    BLOCKED.parent.mkdir(parents=True, exist_ok=True)
    if not BLOCKED.exists():
        BLOCKED.write_text("this is a file, so the output folder cannot be created", encoding="utf-8")

    rows = []
    total = sum(len([a for a in c["approaches"] if args.only in (None, a)]) * len(seeds) for c in cases)
    done = 0
    for case in cases:
        for approach in case["approaches"]:
            if args.only not in (None, approach):
                continue
            for seed in seeds:
                done += 1
                tag = f"{case['id']}_{approach}_s{seed}"
                print(f"[{done}/{total}] {tag} ...", flush=True)
                row = {"case_id": case["id"], "approach": approach, "seed": seed,
                       "temperature": args.temperature, "time": datetime.now().isoformat(timespec="seconds")}
                try:
                    record, summary = run_one(case, approach, seed, args.temperature)
                    (RUNS / f"{tag}.json").write_text(
                        json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
                    row["summary"] = summary
                except Exception as exc:
                    row["error"] = f"{type(exc).__name__}: {exc}"
                    print("   ERROR:", row["error"])
                rows.append(row)
                with open(RESULTS / "results.jsonl", "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")

    table_path = RESULTS / "case_table.md"
    table_path.write_text(build_table(cases, rows), encoding="utf-8")
    print(f"\nwrote {table_path}")
    print(f"full records in {RUNS}, one line per run in {RESULTS / 'results.jsonl'}")


if __name__ == "__main__":
    main()