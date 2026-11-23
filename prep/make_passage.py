import argparse
import json
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description="Cut a passage out of a converted meeting, keeping its line IDs.")
    ap.add_argument("meeting", help="meeting id, for example ES2008a")
    ap.add_argument("first", type=int, help="first line number (12 means L0012)")
    ap.add_argument("last", type=int, help="last line number, inclusive")
    ap.add_argument("--dir", type=Path, default=Path("data/passages"))
    args = ap.parse_args()

    full_path = args.dir / f"{args.meeting}_full.json"
    if not full_path.exists():
        sys.exit(f"{full_path} not found. Run convert_ami.py for {args.meeting} first.")
    with open(full_path, encoding="utf-8") as f:
        full = json.load(f)

    total = len(full["utterances"])
    if not 1 <= args.first <= args.last <= total:
        sys.exit(f"Lines must satisfy 1 <= first <= last <= {total} for {args.meeting}.")

    chosen = [u for u in full["utterances"] if args.first <= int(u["line_id"][1:]) <= args.last]
    first_id, last_id = chosen[0]["line_id"], chosen[-1]["line_id"]
    passage_id = f"{args.meeting}_{first_id}-{last_id}"

    lines = [f"{u['line_id']} [{u['speaker']} {u['start']:.1f}-{u['end']:.1f}] {u['text']}" for u in chosen]
    text = "\n".join(lines) + "\n"

    passage = {
        "passage_id": passage_id,
        "meeting_id": args.meeting,
        "source": full["source"],
        "note": f"{full['note']} Truncated: lines {first_id}-{last_id} of {total}.",
        "utterances": chosen,
    }
    with open(args.dir / f"{passage_id}.json", "w", encoding="utf-8") as f:
        json.dump(passage, f, ensure_ascii=False, indent=1)
    with open(args.dir / f"{passage_id}.txt", "w", encoding="utf-8") as f:
        f.write(text)

    words = sum(len(u["text"].split()) for u in chosen)
    print(f"{passage_id}: {len(chosen)} utterances, {words} words, about {len(text) // 4} tokens (characters / 4)")
    print(f"wrote {args.dir / (passage_id + '.json')}")
    print(f"wrote {args.dir / (passage_id + '.txt')}\n")
    preview = lines if len(lines) <= 4 else lines[:2] + ["..."] + lines[-2:]
    for line in preview:
        print(line[:110])


if __name__ == "__main__":
    main()