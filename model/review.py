import json
import re

from minutes.writer import ask_minutes


FOLLOW_UP = re.compile(r"\baction (items?|points?)\b|\bfollow[- ]?up\b|\bnext steps\b", re.IGNORECASE)

REVIEW_SYSTEM = (
    "You are Meeting Notes Helper. You check the discussion part of minutes that were written in separate pieces, so the "
    "same things may appear more than once. You get the topics (T numbers) and their points (P numbers). Do not write "
    "new points. repeats: every point that says the same thing as another point, even in other words or under another "
    "topic; give the point to remove and the point that stays, keeping the fuller one. Points with different figures, "
    "names or outcomes are not repeats. merge: topics that are about the same subject and should be one, with one "
    "specific title of 2 to 7 words. Never merge presentations by different speakers. Empty lists if there is nothing "
    "to do."
)


def review_schema(points, topics, plain=False):
    point = {"type": "string"} if plain else {"type": "string", "enum": [f"P{i}" for i in range(1, points + 1)]}
    topic = {"type": "string"} if plain else {"type": "string", "enum": [f"T{i}" for i in range(1, topics + 1)]}
    repeat = {"type": "object", "properties": {"point": point, "same_as": point}, "required": ["point", "same_as"]}
    merge = {"type": "object",
             "properties": {"topics": {"type": "array", "items": topic}, "title": {"type": "string"}},
             "required": ["topics", "title"]}
    repeats = {"type": "array", "items": repeat} if plain else {"type": "array", "items": repeat, "maxItems": points}
    return {"type": "object", "properties": {"repeats": repeats, "merge": {"type": "array", "items": merge}},
            "required": ["repeats", "merge"]}


def figures(text):
    return set(re.findall(r"\d+(?:\.\d+)?", text))


def listing(topics):
    out, number = [], 0
    for index, row in enumerate(topics, 1):
        out.append(f"T{index}. {row['title']}" + (f" (lead: {row['lead']})" if row["lead"] else ""))
        for bullet in row["bullets"]:
            number += 1
            out.append(f"  P{number}. {bullet}")
    return "\n".join(out)


def repeated(pairs, points):
    dropped, kept = set(), set()
    for pair in pairs:
        try:
            a, b = (int(str(pair[key]).lstrip("P")) - 1 for key in ("point", "same_as"))
        except (KeyError, TypeError, ValueError):
            continue
        if a == b or not (0 <= a < len(points) and 0 <= b < len(points)) or {a, b} & dropped:
            continue
        if len(points[a]) > len(points[b]) and figures(points[b]) <= figures(points[a]):
            a, b = b, a
        if a in kept or not figures(points[a]) <= figures(points[b]):
            continue
        dropped.add(a)
        kept.add(b)
    return dropped


def apply_review(topics, answer):
    try:
        data = json.loads(answer)
        pairs, merges = list(data.get("repeats") or []), list(data.get("merge") or [])
    except (ValueError, TypeError, AttributeError):
        return topics
    dropped = repeated(pairs, [bullet for row in topics for bullet in row["bullets"]])
    rows, number = [], 0
    for row in topics:
        rows.append(dict(row, bullets=[b for i, b in enumerate(row["bullets"], number) if i not in dropped]))
        number += len(row["bullets"])
    used = set()
    for merge in merges:
        try:
            chosen = [int(str(t).lstrip("T")) - 1 for t in merge["topics"]]
            title = " ".join(str(merge["title"]).split())
        except (KeyError, TypeError, ValueError):
            continue
        chosen = sorted({i for i in chosen if 0 <= i < len(rows)} - used)
        leads = {rows[i]["lead"].casefold() for i in chosen if rows[i]["lead"]}
        if len(chosen) < 2 or len(leads) > 1:
            continue
        first = rows[chosen[0]]
        for i in chosen[1:]:
            first["bullets"] += rows[i]["bullets"]
            first["lead"] = first["lead"] or rows[i]["lead"]
            rows[i]["bullets"] = []
        first["title"] = title[:80] or first["title"]
        used.update(chosen)
    return [row for row in rows if row["bullets"]]


def review_topics(topics, num_ctx):
    points = sum(len(row["bullets"]) for row in topics)
    if points < 2:
        return topics
    messages = [{"role": "system", "content": REVIEW_SYSTEM},
                {"role": "user", "content": listing(topics)}]
    answer = ask_minutes(messages, num_ctx, lambda plain: review_schema(points, len(topics), plain))
    return apply_review(topics, answer)
