from collections import Counter

from passes.windows import window_ranges
from report.merge import report_body, word_counts


SHOWN_WORDS = 5
PART_LINES = 50


def part_coverage(utterances, report, cited=()):
    if not utterances:
        return {"rows": [], "covered": 0, "tested": 0}
    ranges = window_ranges(len(utterances), size=PART_LINES, overlap=0)
    counted = [word_counts(" ".join(u["text"] for u in utterances[a:b]), 5) for a, b in ranges]
    in_parts = Counter(stem for counts, _ in counted for stem in counts)
    limit = max(2, int(0.4 * len(ranges)))
    mentioned = set(word_counts(report_body(report), 5)[0])
    rows = []
    for (a, b), (counts, shown) in zip(ranges, counted):
        typical = [stem for stem, n in sorted(counts.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))
                   if n >= 2 and in_parts[stem] <= limit][:12]
        ids = {u["line_id"] for u in utterances[a:b]}
        hits = [stem for stem in typical if stem in mentioned]
        need = min(2, len(typical))
        if set(cited) & ids or (need and len(hits) >= need):
            status = "covered"
        else:
            status = "missed" if need else "untested"
        rows.append({"first": utterances[a]["line_id"], "last": utterances[b - 1]["line_id"], "status": status,
                     "words": [shown[stem] for stem in typical[:SHOWN_WORDS]]})
    tested = [r for r in rows if r["status"] != "untested"]
    return {"rows": rows, "covered": sum(r["status"] == "covered" for r in tested), "tested": len(tested)}
