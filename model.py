"""Talking to the model, and reading the report text it writes (sections and owners of action items)."""
import re
from collections import Counter

import ollama

from config import KEEP_ALIVE, MODEL
from meeting import LINE_ID, with_role

# ----------------------------------------------------------------------------------------------------------------------
# core.llm
# ----------------------------------------------------------------------------------------------------------------------

EMPTY_NUDGE = "Your last reply was empty. Write your answer for the customer now."

RESERVE = 1500
TOKENS_PER_LINE = 36
MAX_EMPTY_RETRIES = 2


def chat(**kwargs):
    return ollama.chat(keep_alive=KEEP_ALIVE, **kwargs)


def ask_model(messages, num_ctx, temperature, seed, schema=None):
    """The model's answer. An empty answer is asked for again, up to MAX_EMPTY_RETRIES times."""
    retries = 0
    extra = {"format": schema} if schema else {}
    while True:
        response = chat(
            model=MODEL,
            messages=messages,
            options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
            **extra,
        )
        answer = response.message.content or ""
        if answer.strip() or retries >= MAX_EMPTY_RETRIES:
            return answer
        retries += 1
        messages = messages + [{"role": "user", "content": EMPTY_NUDGE}]


def ask_model_stream(messages, num_ctx, temperature, seed, schema=None, on_text=None):
    """Like ask_model, but the answer is read while the model writes it: on_text(the text so far) is called for every piece."""
    retries = 0
    extra = {"format": schema} if schema else {}
    while True:
        answer = ""
        for piece in chat(
            model=MODEL,
            messages=messages,
            stream=True,
            options={"num_ctx": num_ctx, "temperature": temperature, "seed": seed},
            **extra,
        ):
            text = getattr(getattr(piece, "message", None), "content", None) or ""
            if text:
                answer += text
                if on_text:
                    on_text(answer)
        if answer.strip() or retries >= MAX_EMPTY_RETRIES:
            return answer
        retries += 1
        messages = messages + [{"role": "user", "content": EMPTY_NUDGE}]


def needs_parts(n_lines, num_ctx):
    return TOKENS_PER_LINE * n_lines + 600 + RESERVE > num_ctx


# ----------------------------------------------------------------------------------------------------------------------
# core.sections
# ----------------------------------------------------------------------------------------------------------------------

HEADING = re.compile(r"^\s{0,3}(#{1,6})\s*\**\s*(.+?)\s*\**\s*:?\s*$")
PLAIN_HEADING = re.compile(r"^\s{0,3}\**\s*([A-Za-z ]{3,30}?)\s*:?\s*\**\s*:?\s*$")
SUMMARY_LINE = re.compile(r"^\s{0,3}(?:#{1,6}\s*)?[*_]*\s*(Summary)\s*[*_]*\s*:\s*[*_]*\s*(\S.*)$", re.IGNORECASE)
ITEM = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s+(.*)$")
ALIASES = [
    ("summary", "Summary"),
    ("decision", "Decisions"),
    ("action item", "Action items"),
    ("open question", "Open questions"),
    ("uncertain", "Uncertain points"),
]


def canon(title, loose=False):
    cleaned = re.sub(r"[^a-z ]", "", title.lower()).strip()
    for key, name in ALIASES:
        if cleaned.startswith(key) or (loose and re.search(rf"\b{key}", cleaned)):
            return name
    return None


def is_marked(line):
    return line.lstrip().startswith(("#", "**", "__"))


def read_heading(line):
    inline = SUMMARY_LINE.match(line)
    if inline:
        return "Summary", "Summary", inline.group(2).strip()
    loose = is_marked(line)
    match, plain = HEADING.match(line), PLAIN_HEADING.match(line)
    if match:
        title = match.group(2).strip()
    elif plain and canon(plain.group(1), loose):
        title = plain.group(1).strip()
    else:
        return None
    return title, canon(title, loose), ""


def split_sections(text):
    blocks = [{"title": "Text before the first section", "name": None, "lines": []}]
    for line in (text or "").splitlines():
        heading = read_heading(line)
        if heading:
            title, name, first_line = heading
            blocks.append({"title": title, "name": name, "lines": [first_line] if first_line else []})
        else:
            blocks[-1]["lines"].append(line)
    for block in blocks:
        block["body"] = "\n".join(block["lines"]).strip()
    return [b for b in blocks if b["name"] or b["body"]]


def is_not_stated(text):
    plain = re.sub(r"\bL\d{4}\b|[\[\]*_`,.:;-]", " ", text).strip().lower()
    return plain.startswith("not stated") or plain in ("none", "n/a", "")


def item_texts(body):
    lines = [line for line in body.splitlines() if line.strip()]
    bullets = [m.group(1).strip() for m in (ITEM.match(line) for line in lines) if m]
    return bullets if bullets else [line.strip() for line in lines]


def add_to_section(report, name, new_items, replace=False):
    lines = (report or "").splitlines()
    start, end = None, len(lines)
    for i, line in enumerate(lines):
        heading = read_heading(line)
        if heading is None:
            continue
        if start is None:
            if heading[1] == name:
                start = i
        else:
            end = i
            break
    bullets = [f"- {t}" for t in new_items]
    if start is None:
        return (report or "").rstrip() + f"\n\n### {name}\n" + "\n".join(bullets)
    body = [] if replace else [line for line in lines[start + 1:end] if line.strip() and not is_not_stated(line)]
    return "\n".join(lines[:start + 1] + body + bullets + [""] + lines[end:]).rstrip()


def section_items(report, name):
    for block in split_sections(report):
        if block["name"] == name:
            return [t for t in item_texts(block["body"]) if not is_not_stated(t)]
    return []


def count_items(body):
    return sum(1 for text in item_texts(body) if not is_not_stated(text))


def report_text(record):
    final = record.get("final_answer") or ""
    if any(b["name"] for b in split_sections(final)):
        return final, "answer"
    for call in reversed(record.get("tool_calls", [])):
        if call.get("tool") == "save_draft_report" and isinstance(call.get("arguments"), dict):
            text = str(call["arguments"].get("report", ""))
            if any(b["name"] for b in split_sections(text)):
                return text, "saved draft"
    return final, "answer"


# ----------------------------------------------------------------------------------------------------------------------
# core.owners
# ----------------------------------------------------------------------------------------------------------------------

OWNER_PART = re.compile(
    r"[(\[]?\s*\bowners?\b\s*[:\u2013\u2014-]?\s*(.*?)\s*[)\]]?\s*(?:\[\s*L\d{4}[^\]]*\])?\s*\.?\s*$", re.IGNORECASE)
EVERYONE = re.compile(
    r"\b(?:everyone|everybody|every one|the (?:whole |entire )?team|all (?:of )?(?:us|them|members|participants|team members)"
    r"|each (?:member|participant|of us))\b", re.IGNORECASE)
NO_OWNER = ("not stated", "unknown", "none", "n/a", "unspecified", "unclear", "")


def clean_owner(owner, speakers=None, labels=None):
    owner = " ".join(str(owner or "").split()).strip(" .")
    if not owner or owner.lower() in ("unknown", "none", "n/a", "unspecified", "unclear") or "not stated" in owner.lower():
        return "not stated"
    letter = re.fullmatch(r"(?:[Ss]peaker\s+)?([A-Z])", owner)
    if not letter and labels:
        by_label = {label.lower(): k for k, label in labels.items()}
        if owner.lower() in by_label:
            letter = re.fullmatch(r"([A-Z])", by_label[owner.lower()])
    if letter:
        name = (speakers or {}).get(letter.group(1))
        return with_role(name) if name else f"speaker {letter.group(1)}"
    return owner


def split_entry(entry):
    match = re.fullmatch(r"(.*?)\s*\(([^)]*)\)\s*", entry or "")
    return (match.group(1).strip(), match.group(2).strip()) if match else ((entry or "").strip(), "")


def member_words(speakers, labels=None):
    parts = {k: split_entry(e) for k, e in (speakers or {}).items()}
    firsts = Counter(n.split()[0].lower() for n, _ in parts.values() if n.split())
    words = {}
    for letter, (name, role) in parts.items():
        found = [name, role, (labels or {}).get(letter, "")]
        if len(name.split()) > 1 and firsts[name.split()[0].lower()] == 1:
            found.append(name.split()[0])
        words[letter] = sorted({w for w in found if len(w) > 1}, key=len, reverse=True)
    return words


def lead_pattern(words):
    alt = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    if not alt:
        return None
    em = r"[*_]*"
    return re.compile(rf"^\s*{em}(?:{alt}){em}(?:\s*,\s*{em}(?:{alt}){em}|\s*\([^)]*\){em})?\s*[:\u2013\u2014-]{em}\s*",
                      re.IGNORECASE)


LINK = re.compile(r"\s*(?:,|&|\band\b)\s*", re.IGNORECASE)
WILL_DO = re.compile(
    r"\s*(?:will|shall|should|must|can|could|would|to|needs? to|has to|have to|is to|are to|is going to|are going to"
    r"|plans? to|agreed to|volunteered to|promised to|offered to)\b|\s*[\u2019']ll\b", re.IGNORECASE)


def leading_members(item, words):
    starts = {k: re.compile(r"^\s*[*_]*(?:" + "|".join(re.escape(w) for w in sorted(ws, key=len, reverse=True)) + r")(?![A-Za-z0-9])",
                            re.IGNORECASE) for k, ws in words.items() if ws}
    found, rest = [], item
    while True:
        hit = next(((k, p.match(rest)) for k, p in starts.items() if p.match(rest)), None)
        if hit is None:
            break
        found.append(hit[0])
        rest = rest[hit[1].end():]
        link = LINK.match(rest)
        if link is None:
            break
        rest = rest[link.end():]
    return list(dict.fromkeys(found)) if found and WILL_DO.match(rest) else []


def strip_owner(text, words):
    lead = lead_pattern(words)
    if lead is None:
        return text
    alt = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    tail = re.compile(rf"\s*\((?:{alt})(?:\s*,\s*(?:{alt}))?\)(?=\s*(?:\[\s*L\d{{4}}[^\]]*\]\s*)*\.?\s*$)", re.IGNORECASE)
    cut = tail.sub("", lead.sub("", text, count=1), count=1).strip()
    return cut[:1].upper() + cut[1:] if cut else text


def tasks_by_member(report, speakers, labels=None):
    block = next((b for b in split_sections(report) if b["name"] == "Action items"), None)
    if block is None:
        return None
    words = member_words(speakers, labels)
    patterns = {k: [re.compile(r"(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])", re.IGNORECASE) for w in ws]
                for k, ws in words.items()}
    leads = {k: lead_pattern(ws) for k, ws in words.items()}
    out = {"members": {letter: [] for letter in (speakers or {})}, "everyone": [], "unassigned": []}
    for item in item_texts(block["body"]):
        if is_not_stated(item):
            continue
        owner = OWNER_PART.search(item)
        region = owner.group(1) if owner else item
        shown = item
        if owner:
            shown = (item[:owner.start()] + " ").rstrip(" ,;-\u2013\u2014(")
            ids = LINE_ID.findall(item)
            if ids and not LINE_ID.search(shown):
                shown += " [" + ", ".join(dict.fromkeys(ids)) + "]"
        if owner and region.strip(" .").lower() in NO_OWNER:
            out["unassigned"].append(item)
            continue
        lead = None if owner else next((k for k, p in leads.items() if p and p.match(item)), None)
        subject = [] if owner or lead else leading_members(item, words)
        named = [lead] if lead else subject or [k for k, pats in patterns.items() if any(p.search(region) for p in pats)]
        for letter in re.findall(r"\bspeaker\s+([A-Z])\b", region, re.IGNORECASE):
            if letter.upper() in out["members"] and letter.upper() not in named:
                named.append(letter.upper())
        if owner and re.fullmatch(r"[A-Z]", region.strip(" .")) and region.strip(" .") in out["members"]:
            named.append(region.strip(" ."))
        if owner and EVERYONE.search(region):
            out["everyone"].append(shown)
        elif named:
            for letter in named:
                out["members"][letter].append(strip_owner(shown, words[letter]))
        elif not owner and EVERYONE.search(item):
            out["everyone"].append(shown)
        else:
            out["unassigned"].append(item)
    return out
