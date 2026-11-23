import argparse
import re
import sys

from tools import load_passage

ACTION = re.compile(
    r"\b(i'll|i will|i'm going to|we'll|you'll|you will|going to|need to|needs to|have to|"
    r"make sure|can you|could you|please|should)\b",
    re.IGNORECASE,
)
DEADLINE = re.compile(
    r"\b(by (monday|tuesday|wednesday|thursday|friday|tomorrow|next|the end)|next meeting|"
    r"tomorrow|after the meeting|before the next|after lunch|in (five|ten|twenty|thirty|\d+) minutes)\b",
    re.IGNORECASE,
)
HEDGE = re.compile(
    r"\b(maybe|perhaps|probably|i suppose|not sure|i don't know|table that|for later|come back to|unless)\b",
    re.IGNORECASE,
)
SETTLE = re.compile(
    r"(let's go with|(gonna|going to) go with|we do want|we decided|we'll keep|we'll go with|"
    r"\bagreed\b|let's do|we're doing)",
    re.IGNORECASE,
)
INTRO = re.compile(
    r"\b(my name is|i'm the|i am the|i'll be the|project manager|industrial designer|"
    r"user interface designer)\b",
    re.IGNORECASE,
)

FIELDS = 6


def line_flags(text):
    t = text.replace("’", "'")
    return (
        len(ACTION.findall(t)),
        len(DEADLINE.findall(t)),
        len(HEDGE.findall(t)),
        len(SETTLE.findall(t)),
        len(INTRO.findall(t)),
        len(t.split()),
    )


def score(case, a, d, h, s):
    if case == "action":
        return a + 2 * d
    if case == "none":
        return -(a + d)
    return 3 * min(h, s) + h + s


def main():
    ap = argparse.ArgumentParser(description="Rank windows of a converted meeting for one kind of test case.")
    ap.add_argument("meeting", help="meeting id, for example ES2008b")
    ap.add_argument("--case", choices=["action", "none", "tentative"], required=True)
    ap.add_argument("--size", type=int, default=120)
    ap.add_argument("--step", type=int, default=10)
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--need-intro", action="store_true", help="only windows that contain introductions or role names")
    args = ap.parse_args()

    utterances = load_passage(f"{args.meeting}_full")["utterances"]
    n = len(utterances)
    if n < args.size:
        sys.exit(f"{args.meeting} has only {n} lines; use a smaller --size.")

    flags = [line_flags(u["text"]) for u in utterances]
    prefix = [[0] * FIELDS]
    for f in flags:
        prefix.append([p + x for p, x in zip(prefix[-1], f)])

    windows = []
    for start in range(0, n - args.size + 1, args.step):
        end = start + args.size
        a, d, h, s, i, w = (prefix[end][k] - prefix[start][k] for k in range(FIELDS))
        if args.need_intro and i == 0:
            continue
        windows.append({"start": start, "end": end, "a": a, "d": d, "h": h, "s": s, "i": i, "w": w,
                        "score": score(args.case, a, d, h, s)})
    windows.sort(key=lambda x: (x["score"], x["w"]), reverse=True)

    chosen = []
    for win in windows:
        if all(abs(win["start"] - c["start"]) >= args.size // 2 for c in chosen):
            chosen.append(win)
        if len(chosen) == args.top:
            break
    if not chosen:
        sys.exit("No window matches. Try without --need-intro.")

    for rank, win in enumerate(chosen, 1):
        first, last = utterances[win["start"]]["line_id"], utterances[win["end"] - 1]["line_id"]
        print(f"#{rank}  {args.meeting} {first}-{last}  action={win['a']} deadline={win['d']} "
              f"hedge={win['h']} settle={win['s']} intro={win['i']} words={win['w']}")
        rows = range(win["start"], win["end"])
        if args.case == "action":
            picked = sorted((k for k in rows if flags[k][0] + flags[k][1]), key=lambda k: -(flags[k][0] + 2 * flags[k][1]))
        elif args.case == "tentative":
            picked = sorted((k for k in rows if flags[k][2] + flags[k][3]), key=lambda k: -(flags[k][2] + flags[k][3]))
        else:
            picked = list(rows)[:2]
        for k in sorted(picked[:3]):
            u = utterances[k]
            print(f"     {u['line_id']} [{u['speaker']}] {u['text'][:100]}")
        print()

    top = chosen[0]
    first_number = int(utterances[top["start"]]["line_id"][1:])
    last_number = int(utterances[top["end"] - 1]["line_id"][1:])
    print("This is a shortlist from keyword counts. Read the passage yourself before using it.")
    print(f"To cut the first one: python make_passage.py {args.meeting} {first_number} {last_number}")


if __name__ == "__main__":
    main()