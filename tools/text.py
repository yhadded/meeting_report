"""Reading and comparing the text the model writes: whether two bullets say the same, dates, the sections of a report, owners."""
import re
from datetime import date, timedelta

from tools.transcript import LINE_ID, with_role

# ----------------------------------------------------------------------------------------------------------------------
# Word-level comparisons: whether two bullets say the same thing.
# ----------------------------------------------------------------------------------------------------------------------

STOP = {
    "the", "an", "will", "be", "to", "of", "and", "or", "for", "in", "on", "that", "this", "it", "is", "are", "with",
    "as", "at", "by", "if", "their", "its", "should", "how", "what", "include", "about", "into", "from", "can", "may",
    "use", "exact", "whether", "there", "have", "has", "was", "were", "not", "more", "some",
}


def stem(word):
    for suffix in ("ing", "ed", "s"):
        if len(word) >= len(suffix) + 4 and word.endswith(suffix) and not word.endswith("ss"):
            word = word[:-len(suffix)]
            break
    return word.rstrip("e")


def stems(text):
    return {stem(w) for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 2 and w not in STOP}


def common_words(words, utterances):
    """Words that are in more than 5% of the lines are the topic of the whole meeting, not of one point."""
    counts = {}
    for line_words in words:
        for w in line_words:
            counts[w] = counts.get(w, 0) + 1
    limit = max(10, int(0.05 * len(utterances)))
    return {w for w, n in counts.items() if n > limit}


def bullet_words(text):
    return set(re.sub(r"[^a-z0-9 ]", " ", LINE_ID.sub("", text).lower()).split())


def is_duplicate(item, kept, loose=False):
    words, ids = bullet_words(item), set(LINE_ID.findall(item))
    for other in kept:
        other_words = bullet_words(other)
        if words == other_words:
            return True
        if loose and words and other_words and len(words & other_words) / len(words | other_words) >= 0.6:
            return True
        if ids and ids == set(LINE_ID.findall(other)) and words and other_words:
            if len(words & other_words) / len(words | other_words) >= 0.5:
                return True
    return False

# Words that show that a speaker takes on a task or gives one to somebody.
# Phrases that suggest a decision was actually made (not merely proposed).
DECISION_SIGNAL = re.compile(
    r"\\b(?:agreed|decided|approved|rejected|selected|chose|chosen|confirmed|postponed|deferred|voted|resolved|"
    r"adopted|accepted|declined|ratified|authorized|authorised)\\b|"
    r"\\b(?:the decision (?:was|is)|it was agreed|it was decided|consensus (?:was|is)|"
    r"we(?:'ll| will) go with|we(?:'ll| will) proceed with|go ahead with)\\b",
    re.IGNORECASE,
)

ACTION_COMMIT = re.compile(
    r"\b(?:i'?ll|i will|i'?m (?:gonna|going to)|i am going to|i can(?!'?t|not)|let me|you'?ll|you will|"
    r"you each|each of you|you (?:need|have) to|can you|could you|would you|please|"
    r"if (?:everyone|you) could|make sure)\b",
    re.IGNORECASE,
)


# ----------------------------------------------------------------------------------------------------------------------
# Dates in the minutes: one style (15 January).
# ----------------------------------------------------------------------------------------------------------------------

MONTHS = "January February March April May June July August September October November December".split()
MONTH = "(?:" + "|".join(MONTHS) + ")"
DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
MONTH_FIRST = re.compile(rf"\b({MONTH})\s+{DAY}\b(?!:)")                       # January 15th
DAY_FIRST_ORDINAL = re.compile(rf"\b(?:the\s+)?{DAY}\s+(?:of\s+)?({MONTH})\b")   # 15th January, the 15th of January


WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
WEEKDAY_DATE = re.compile(rf"\b({'|'.join(WEEKDAYS)}),?\s+{DAY}\s+(?:of\s+)?({MONTH})\b")   # Monday 21 December


def fix_weekday_dates(text, meeting_day, source=""):
    """A weekday with a date that is not that weekday ('Monday 18 December', when 18 December is a Friday) is repaired from
    the meeting date. If the speakers said the weekday (it is in `source`, the lines the bullet comes from), the date is the
    first such weekday after the meeting. If they did not, the weekday was the model's, and only the date is kept."""
    if meeting_day is None:
        return text

    def repair(match):
        weekday, day, month = match.group(1), int(match.group(2)), match.group(3)
        number = MONTHS.index(month) + 1
        try:
            stated = date(meeting_day.year, number, day)
            if (stated - meeting_day).days < -60:
                stated = date(meeting_day.year + 1, number, day)
        except ValueError:
            return match.group(0)
        if stated.strftime("%A") == weekday:
            return match.group(0)
        if re.search(rf"\b{weekday}\b", source, re.IGNORECASE):
            fixed = meeting_day + timedelta(days=(WEEKDAYS.index(weekday) - meeting_day.weekday() - 1) % 7 + 1)
            return f"{weekday} {fixed.day} {MONTHS[fixed.month - 1]}"
        return f"{day} {month}"

    return WEEKDAY_DATE.sub(repair, text)


def day_first(text):
    """'January 15th' and '15th of January' become '15 January', the style of the rest of the minutes."""
    text = MONTH_FIRST.sub(lambda m: f"{int(m.group(2))} {m.group(1)}", text)
    return DAY_FIRST_ORDINAL.sub(lambda m: f"{int(m.group(1))} {m.group(2)}", text)

# ----------------------------------------------------------------------------------------------------------------------
# Reading the sections of a report text (the action-item pass writes its tasks into one).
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

# ----------------------------------------------------------------------------------------------------------------------
# Reading who owns an action item.
# ----------------------------------------------------------------------------------------------------------------------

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
