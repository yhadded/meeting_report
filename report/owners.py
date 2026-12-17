import re
from collections import Counter

from meeting.passages import LINE_ID
from meeting.speakers import with_role
from report.sections import is_not_stated, item_texts, split_sections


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
