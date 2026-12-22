"""The minutes filling in while the model is still writing."""
import json
import time

from minutes.template import ACTIONS_TITLE, clean_text, CLOSING_TITLE, OPENING_TITLE


MAX_CUTS = 14       # places where a text that cannot be closed as it is gets cut back to



def partial_json(text):
    """The JSON value in a text that may stop anywhere. An open string, list or object is closed, and a key that has
    no value yet is left out. None when nothing can be read yet."""
    text = text or ""
    start = next((i for i, ch in enumerate(text) if ch in "{["), None)
    if start is None:
        return None
    text = text[start:]
    stack, in_string, escaped, hex_left = [], False, False, 0
    cuts = []   # (text kept, what closes it) at every place the text could end and still make sense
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
            tail = tail[:len(tail) - (4 - hex_left) - 2]    # a \uXXXX that is not finished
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
            out.append(text)
    return out



def _once(bullets):
    """Each bullet once: the live view shows what the model writes before it is checked, and a small model can repeat itself."""
    found = {}
    for bullet in bullets:
        found.setdefault(bullet.casefold(), bullet)
    return list(found.values())



def live_rows(parts, total=1):
    """The rows of the template from the answers read so far (one dict per part of the meeting, the last may be half written).
    Opening comes from the first part only and closing from the last part only, as in the finished minutes."""
    parts = [p if isinstance(p, dict) else {} for p in parts] or [{}]
    rows = [{"title": OPENING_TITLE, "lead": "", "bullets": _bullets(parts[0].get("opening"))}]
    for part in parts:
        topics = part.get("topics")
        for topic in topics if isinstance(topics, list) else []:
            if not isinstance(topic, dict):
                continue
            title, bullets = clean_text(topic.get("title")), _bullets(topic.get("bullets"))
            if title or bullets:
                rows.append({"title": title or "…", "lead": clean_text(topic.get("lead")), "bullets": bullets})
    rows.append({"title": ACTIONS_TITLE, "lead": "", "bullets": [b for part in parts for b in _bullets(part.get("actions"))]})
    rows.append({"title": CLOSING_TITLE, "lead": "",
                 "bullets": _bullets(parts[-1].get("closing")) if len(parts) >= total else []})
    for row in rows:
        row["bullets"] = _once(row["bullets"])
    return rows



class Live:
    """Gives the page a preview of the minutes while the model writes. frame holds what is already known: header, attendees,
    apologies. callback(preview) draws it; calls come at most every `interval` seconds."""

    def __init__(self, callback, frame, interval=0.25, clock=time.monotonic):
        self.callback, self.frame, self.interval, self.clock = callback, frame, interval, clock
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
        self.callback(dict(self.frame, rows=live_rows(parts, self.total)))

LIVE_INTERVAL = 0.25  # seconds between two pictures of the live view
