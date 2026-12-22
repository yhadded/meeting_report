"""Text checks used by the agent workflow: evidence matching, decisions, actions, dates and owners."""
import re
from datetime import date, timedelta

from meeting.transcript import LINE_ID, with_role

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
# Broad candidate scan: proposals and scope statements are candidates too; the writer checks context.
DECISION_SIGNAL = re.compile(
    r"\b(?:agreed|decided|approved|rejected|selected|chose|chosen|confirmed|postponed|deferred|voted|resolved|"
    r"adopted|accepted|declined|ratified|authorized|authorised|ruled out|left out|settled on)\b|"
    r"\b(?:the decision (?:was|is)|it was agreed|it was decided|consensus (?:was|is)|"
    r"we(?:'ll| will) go with|we(?:'ll| will) proceed with|go ahead with|"
    r"we(?:'re| are) (?:going to|not going to)|we(?:'ll| will) not|we do not need|"
    r"let'?s (?:focus|stick|keep|use|choose)|focus (?:only )?on|limit (?:the|our) scope to|"
    r"we should (?:include|exclude|focus|use|avoid|keep)|we need to (?:include|exclude|focus|use|avoid|keep))\b",
    re.IGNORECASE,
)

# Capture collective and role-based commitments as well as first-person promises and direct requests.
ACTION_COMMIT = re.compile(
    r"\b(?:i'?ll|i will|i'?m (?:gonna|going to)|i am going to|i can(?!'?t|not)|let me|you'?ll|you will|"
    r"you each|each of you|you (?:need|have) to|can you|could you|would you|please|"
    r"if (?:everyone|you) could|make sure|everyone (?:should|needs? to|has to|must)|"
    r"everybody (?:should|needs? to|has to|must)|each (?:person|member|of us) (?:should|needs? to|must)|"
    r"all of us (?:should|need to|have to|must)|we all need to|the team (?:will|should|needs? to)|"
    r"the group (?:will|should|needs? to)|your (?:task|action) is to)\b|"
    r"\b(?:industrial design|user interface)\b.{0,60}\b(?:concept|design|prepare|develop|create|investigate|research|monitor|watch)\b|"
    r"\b(?:was|were|is|are) (?:asked|assigned|tasked|requested|instructed|expected) to\b|"
    r"\b(?:was|were) to\s+\w+\b|"
    r"(?-i:\b(?!(?:The|This|That|A|An|Our|My|Your|We|It|There|He|She|They|Someone|Everyone)\b)"
    r"[A-Z][a-z]+(?:[-'][A-Za-z]+)?(?:\s+[A-Z][a-z]+)?\s+will\s+\w+\b)",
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


DEADLINE = re.compile(
    rf",?\s*\b(?:by|before|on|due)\s+(?:(?:next\s+)?(?:{'|'.join(WEEKDAYS)})(?:,?\s+{DAY}\s+(?:of\s+)?{MONTH})?|"
    rf"{DAY}\s+(?:of\s+)?{MONTH})(?:,?\s+\d{{4}})?\b", re.IGNORECASE)
# words that show a time was spoken. 'may' alone is left out: it is mostly the verb
TIME_SAID = re.compile(
    rf"\b(?:{'|'.join(WEEKDAYS)}|{'|'.join(m for m in MONTHS if m != 'May')}|today|tonight|tomorrow|weeks?|weekend|"
    r"months?|year|days?|quarter|deadline|\d+(?:st|nd|rd|th)|\d+ may|may \d+|(?:first|second|third|\w+th) of)\b",
    re.IGNORECASE)


def drop_unsaid_deadline(text, source):
    """'... by Monday 21 December' when the lines of the action speak of no time at all: the model made the date up."""
    return text if TIME_SAID.search(source) else DEADLINE.sub("", text)


UNITS_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_UNIT, _TEEN, _TEN = "|".join(UNITS_WORDS[1:]), "|".join(TEENS), "|".join(TENS)
_UNDER_100 = rf"(?:(?:{_TEN})(?:[\s-](?:{_UNIT}))?|{_TEEN})"
_MEASURE = r"(?=[\s-]+(?:per\s?cent|%|euros?|pounds?|dollars?|million|years?|months?|weeks?|days?|hours?|minutes?)\b)"
# 'sixty five', 'a hundred', 'two hundred and fifty', 'twelve point five'; one to nine only before a unit ('five euros')
NUMBER_SAID = re.compile(
    rf"\b(?:(?:a|{_UNIT})\s+hundred(?:\s+(?:and\s+)?(?:{_UNDER_100}|{_UNIT}))?|"
    rf"(?:{_UNDER_100}|{_UNIT})\s+point\s+(?:zero|{_UNIT})|{_UNDER_100}|(?:{_UNIT}){_MEASURE})\b", re.IGNORECASE)


def _value(words):
    total = 0
    for word in words:
        if word == "a":
            total += 1
        elif word == "hundred":
            total *= 100
        elif word in UNITS_WORDS:
            total += UNITS_WORDS.index(word)
        elif word in TEENS:
            total += 10 + TEENS.index(word)
        elif word in TENS:
            total += 20 + 10 * TENS.index(word)
    return total


def in_digits(text):
    """Numbers written as words become digits, the way minutes write them."""
    def digits(match):
        words = re.split(r"[\s-]+", match.group(0).lower())
        if "point" in words:
            at = words.index("point")
            return f"{_value(words[:at])}.{_value(words[at + 1:])}"
        return str(_value(words))
    return NUMBER_SAID.sub(digits, text)


OPENING_LINES = 30     # where a meeting says when it starts
_HOUR = rf"(?:{'|'.join(UNITS_WORDS[1:] + TEENS[:3])}|1[0-2]|0?[1-9])"
_MINUTE = rf"(?:oh[\s-]+(?:{_UNIT})|{_UNDER_100}|[0-5]\d|o'?clock)"
CLOCK_SAID = re.compile(rf"\b(?:it'?s|it is|time is|at)(?:\s+(?:approximately|about|now|exactly))?\s+"
                        rf"({_HOUR})(?:\s*[:.]\s*|[\s-]+)({_MINUTE})\b", re.IGNORECASE)
LENGTH_SAID = re.compile(rf"\b(?:we have|we've got|we got)(?:\s+(?:about|only))?\s+({_UNDER_100}|\d{{2,3}})\s+minutes\b",
                         re.IGNORECASE)


def spoken_time(lines):
    """'12:13 – 12:53' from what is said as the meeting opens, or ''. Morning or afternoon is not said, so not written."""
    first = lines[:OPENING_LINES]
    said = next((m for line in first if re.search(r"\b(?:time|start\w*|begin\w*)\b", line, re.IGNORECASE)
                 for m in [CLOCK_SAID.search(line)] if m), None)
    if not said:
        return ""
    def number(word):
        word = word.lower()
        return int(word) if word.isdigit() else 0 if "clock" in word else _value(re.split(r"[\s-]+", word))
    hour, minute = number(said.group(1)), number(said.group(2))
    if minute > 59:
        return ""
    start = f"{hour}:{minute:02d}"
    length = next((m for line in first for m in [LENGTH_SAID.search(line)] if m), None)
    if not length:
        return start
    end = hour * 60 + minute + number(length.group(1))
    return f"{start} \u2013 {(end // 60 - 1) % 12 + 1}:{end % 60:02d}"


def day_first(text):
    """'January 15th' and '15th of January' become '15 January', the style of the rest of the minutes."""
    text = MONTH_FIRST.sub(lambda m: f"{int(m.group(2))} {m.group(1)}", text)
    return DAY_FIRST_ORDINAL.sub(lambda m: f"{int(m.group(1))} {m.group(2)}", text)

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
