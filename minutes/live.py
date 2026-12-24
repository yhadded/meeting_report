import json
import re
import time

from meeting.numbers import in_digits
from minutes.template import ACTIONS_LEAD, ACTIONS_TITLE, clean_text, CLOSING_TITLE, OPENING_TITLE


MAX_CUTS = 14

TEMPLATE_PART = r"(?:opening|welcome|introductions?|agenda|closing|closure|conclusions?|adjournment|remarks|overview)"

TEMPLATE_TITLE = re.compile(
    rf"^(?:the )?(?:meeting )?{TEMPLATE_PART}(?: (?:and|&) (?:the )?{TEMPLATE_PART})*(?: of (?:the )?meeting)?$"
    r"|^actions?$|\baction (?:items?|points?)\b|\bfollow[- ]?up\b|\bnext steps\b", re.IGNORECASE)

EVERYONE = {"all", "everyone", "everybody", "all attendees", "all members", "all participants", "the group", "the team"}

SAME_TASK = 0.8

SMALL_WORDS = {"a", "an", "the", "to", "and", "of", "their", "his", "her", "its", "own", "each"}



def partial_json(text):
    text = text or ""
    start = next((i for i, ch in enumerate(text) if ch in "{["), None)
    if start is None:
        return None
    text = text[start:]
    stack, in_string, escaped, hex_left = [], False, False, 0
    cuts = []
    for i, ch in enumerate(text):
        if in_string:
            if hex_left:
                hex_left -= 1
            elif escaped:
                escaped = False
                if ch == "u":
                    hex_left = 4
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
            cuts.append((text[:i + 1], "".join(reversed(stack))))
        elif ch in "}]":
            if stack:
                stack.pop()
            cuts.append((text[:i + 1], "".join(reversed(stack))))
        elif ch == ",":
            cuts.append((text[:i], "".join(reversed(stack))))
    tail = text
    if in_string:
        if hex_left:
            tail = tail[:len(tail) - (4 - hex_left) - 2]
        elif escaped:
            tail = tail[:-1]
        tail += '"'
    for kept, closers in [(tail, "".join(reversed(stack)))] + cuts[::-1][:MAX_CUTS]:
        try:
            return json.loads(kept + closers)
        except ValueError:
            continue
    return None



def _bullets(items):
    out = []
    for item in items if isinstance(items, list) else []:
        text = clean_text(item.get("text")) if isinstance(item, dict) else ""
        if text:
            out.append(in_digits(text))
    return out



def _once(bullets):
    found = {}
    for bullet in bullets:
        found.setdefault(bullet.casefold(), bullet)
    return list(found.values())



def _words(text):
    return {w for w in re.findall(r"\w+", text.casefold()) if w not in SMALL_WORDS}


def _same(a, b):
    x, y = _words(a), _words(b)
    if not x or not y:
        return False
    if {w for w in x if w.isdigit()} != {w for w in y if w.isdigit()}:
        return False
    return len(x & y) / len(x | y) >= SAME_TASK


def _joined(names):
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _renamed(text, names):
    for letter, name in names.items():
        text = re.sub(rf"{re.escape(name)} \(Speaker {letter}\)", lambda m: name, text)
        text = re.sub(rf"\bSpeaker {letter}\b", lambda m: name, text)
    return text


def _actions(items, names, everyone):
    tasks = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        task = _renamed(clean_text(item.get("task")), names)
        owners = item.get("owners") if isinstance(item.get("owners"), list) else []
        owners = [_renamed(clean_text(o), names) for o in owners if clean_text(o)]
        owners = ["All" if o.casefold() in EVERYONE else o for o in owners]
        for owner in owners:
            task = re.sub(rf"^{re.escape(owner)}\s+to\s+", "", task, flags=re.IGNORECASE)
        task = re.sub(r"^to\s+", "", task, flags=re.IGNORECASE)
        if not task:
            continue
        entry = next((t for t in tasks if _same(t["task"], task)), None)
        if entry is None:
            entry = {"task": task, "owners": []}
            tasks.append(entry)
        entry["owners"] += [o for o in owners if o not in entry["owners"]]
    out = []
    for entry in tasks:
        owners = list(dict.fromkeys(entry["owners"]))
        if "All" in owners or (len(everyone) > 1 and set(everyone) <= set(owners)):
            owners = ["All"]
        task = entry["task"]
        if owners:
            start = task if task[1:2].isupper() else task[0].lower() + task[1:]
            task = f"{_joined(owners)} to {start}"
        out.append(in_digits(task))
    return out


def live_rows(parts, chair="", names=None, everyone=()):
    names = names or {}
    parts = [p if isinstance(p, dict) else {} for p in parts] or [{}]
    opening = [_renamed(b, names) for b in _bullets(parts[0].get("opening"))]
    rows = [{"title": OPENING_TITLE, "lead": chair, "bullets": opening}]
    named, written = {}, list(opening)
    for part in parts:
        topics = part.get("topics")
        for topic in topics if isinstance(topics, list) else []:
            if not isinstance(topic, dict):
                continue
            title = _renamed(clean_text(topic.get("title")), names)
            bullets = [_renamed(b, names) for b in _bullets(topic.get("bullets"))]
            if not (title or bullets) or TEMPLATE_TITLE.search(title):
                continue
            row, lead = named.get(title.casefold()), _renamed(clean_text(topic.get("lead")), names)
            fresh = []
            for bullet in bullets:
                if not any(_same(bullet, other) for other in written):
                    fresh.append(bullet)
                    written.append(bullet)
            if row:
                row["bullets"] += fresh
                row["lead"] = row["lead"] or lead
                continue
            if bullets and not fresh:
                continue
            rows.append({"title": title or "…", "lead": lead, "bullets": fresh})
            if title:
                named[title.casefold()] = rows[-1]
    actions = _actions([a for part in parts for a in part.get("actions") or []], names, everyone)
    rows.append({"title": ACTIONS_TITLE, "lead": ACTIONS_LEAD if actions else "", "bullets": actions})
    closing = next((part["closing"] for part in reversed(parts) if part.get("closing")), [])
    closing = [_renamed(b, names) for b in _bullets(closing)]
    rows.append({"title": CLOSING_TITLE, "lead": chair if closing else "", "bullets": closing})
    for row in rows:
        row["bullets"] = _once(row["bullets"])
    return rows



class Live:

    def __init__(self, callback, frame, context, interval=0.25, clock=time.monotonic):
        self.callback, self.frame, self.interval, self.clock = callback, frame, interval, clock
        self.context = context
        self.done, self.current, self.total, self.sent = [], None, 1, None

    def part(self, number, total):
        self.total, self.current = total, ""
        self.send()

    def text(self, text):
        self.current = text
        now = self.clock()
        if self.sent is None or now - self.sent >= self.interval:
            self.send()

    def finish(self, data):
        self.done.append(data)
        self.current = None
        self.send()

    def send(self):
        parts = list(self.done)
        if self.current is not None:
            parts.append(partial_json(self.current) or {})
        self.sent = self.clock()
        context = self.context(parts[0] if parts else {})
        self.callback(dict(self.frame, rows=live_rows(parts, **context)))

LIVE_INTERVAL = 0.25
