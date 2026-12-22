"""Score the agent against your own reference notes, next to a plain chatbot that is given the whole transcript.

    python evaluate.py meeting.txt notes.txt

notes.txt is what YOU found by reading the meeting, one item per line with the transcript line(s) it comes from:

    action 47: Lena adds the deadlines to the calendar
    decision 120-123: the remote will have no screen

An item counts as found when a bullet of the minutes cites one of those lines (or 2 lines around them): actions must be in
the action list, decisions in any other bullet. Citing the right line does not prove the bullet says the right thing, so
the pairs are printed for you to check. The chatbot is used only here, for comparison: the app itself has no such mode."""
import re
import sys
import time
from pathlib import Path

from config import MODEL, NUM_CTX
from minutes.build import build_minutes
from minutes.writer import write_part
from model.agent import line_budget
from meeting.transcript import (
    line_text,
    read_upload,
    speaker_entries,
    speaker_labels,
    speaker_legend,
)

NEAR = 2                # lines next to the noted ones that still count
NOTE = re.compile(r"^(action|decision)\s+L?(\d+)(?:\s*-\s*L?(\d+))?\s*:\s*(.+)$", re.IGNORECASE)


def read_notes(text):
    notes = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        found = NOTE.match(line)
        if not found:
            raise SystemExit(f"notes line {number} is not 'action 47: ...' or 'decision 120-123: ...': {line}")
        kind, first, last, what = found.groups()
        notes.append({"action": kind.lower() == "action", "first": int(first), "last": int(last or first), "text": what})
    return notes


def chatbot(passage):
    """The same model and the same writing instructions, given the whole transcript in one call: no tools, no checks."""
    utterances = passage["utterances"]
    speakers = speaker_entries(passage)
    labels = speaker_labels(speakers) if speakers else {}
    body = "\n".join(line_text(u, labels) for u in utterances)
    data = write_part(passage, utterances[0]["line_id"], utterances[-1]["line_id"], body, 1, 1,
                      speaker_legend(speakers, labels), NUM_CTX, 0, 0, None)
    groups = [(False, data["opening"]), (True, data["actions"]), (False, data["closing"])]
    groups += [(False, t.get("bullets") or []) for t in data["topics"] if isinstance(t, dict)]
    return [{"action": action, "text": str(b.get("text", "")), "ids": [str(i) for i in b.get("line_ids") or []]}
            for action, bullets in groups for b in bullets if isinstance(b, dict) and b.get("text")]


def numbers(ids):
    return {int(n) for i in ids for n in re.findall(r"\d+", i)}


def score(name, bullets, notes, seconds, total_lines):
    used, found = set(), {True: 0, False: 0}
    print(f"\n=== {name} ({seconds:.0f} s) ===")
    for note in notes:
        wanted = set(range(note["first"] - NEAR, note["last"] + NEAR + 1))
        match = next((k for k, b in enumerate(bullets) if k not in used and b["action"] == note["action"]
                      and numbers(b["ids"]) & wanted), None)
        kind = "action" if note["action"] else "decision"
        print(f"  {'found ' if match is not None else 'MISSED'} {kind} {note['first']}: {note['text']}")
        if match is not None:
            used.add(match)
            found[note["action"]] += 1
            print(f"         minutes: {bullets[match]['text']}")
    extra = [b for k, b in enumerate(bullets) if b["action"] and k not in used]
    for b in extra:
        print(f"  EXTRA  action not in your notes: {b['text']}")
    wrong = sum(1 for b in bullets if not numbers(b["ids"]) or max(numbers(b["ids"])) > total_lines)
    totals = {kind: sum(1 for n in notes if n["action"] == kind) for kind in (True, False)}
    return (f"{name:<8} actions {found[True]}/{totals[True]}, extra {len(extra)} | decisions {found[False]}/{totals[False]} | "
            f"bullets without a real line {wrong} of {len(bullets)} | {seconds:.0f} s")


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    transcript, notes_file = Path(sys.argv[1]), Path(sys.argv[2])
    passage, _ = read_upload(transcript.name, transcript.read_bytes())
    notes = read_notes(notes_file.read_text(encoding="utf-8-sig"))
    total = len(passage["utterances"])
    print(f"{transcript.name}: {total} lines, {len(notes)} noted items, model {MODEL}")
    results = []
    began = time.monotonic()
    agent = build_minutes(passage, num_ctx=NUM_CTX)
    results.append(score("agent", agent["cited"], notes, time.monotonic() - began, total))
    if total > line_budget(NUM_CTX):
        print("\nThe chatbot was skipped: the whole transcript does not fit in the model's context.")
    else:
        began = time.monotonic()
        bullets = chatbot(passage)
        results.append(score("chatbot", bullets, notes, time.monotonic() - began, total))
    print("\n" + "\n".join(results))


if __name__ == "__main__":
    main()
