"""Dates and times: written, said and worked out."""
import re
from calendar import monthrange
from datetime import date, timedelta

from meeting.numbers import _UNDER_100, _UNIT, _value, TEENS, UNITS_WORDS


MONTHS = ("January February March April May June July August September October November December").split()



def parse_day(iso):
    try:
        return date.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return None



def long_date(iso):
    day = parse_day(iso)
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}" if day else ""



def short_date(iso):
    day = parse_day(iso)
    return f"{day.day:02d}-{day.month:02d}-{day.year}" if day else ""



def year_of(iso):
    day = parse_day(iso)
    return day.year if day else None

WEEKDAY = r"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+)?"

DAY_MONTH_YEAR = re.compile(rf"^{WEEKDAY}(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?([A-Za-z]+)\.?,?\s+(\d{{4}})$", re.I)

MONTH_DAY_YEAR = re.compile(rf"^{WEEKDAY}([A-Za-z]+)\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})$", re.I)

NUMERIC_DAY_FIRST = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$")



def _month(word):
    """Month number from a name or its start (Dec, Sept, december), None when it is not one."""
    word = word.lower()
    if len(word) >= 3:
        for number, name in enumerate(MONTHS, 1):
            if name.lower().startswith(word):
                return number
    return None



def read_day(text):
    """The date as YYYY-MM-DD, from what a person types: 2026-12-17, 17 December 2026, December 17th 2026, 17/12/2026
    (day first). None when it cannot be read."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return None
    if parse_day(text):
        return text
    found = DAY_MONTH_YEAR.match(text)
    if found:
        day, month, year = int(found.group(1)), _month(found.group(2)), int(found.group(3))
    else:
        found = MONTH_DAY_YEAR.match(text)
        if found:
            month, day, year = _month(found.group(1)), int(found.group(2)), int(found.group(3))
        else:
            found = NUMERIC_DAY_FIRST.match(text)
            if not found:
                return None
            day, month, year = int(found.group(1)), int(found.group(2)), int(found.group(3))
    try:
        return date(year, month, day).isoformat() if month else None
    except ValueError:
        return None

MONTH = "(?:" + "|".join(MONTHS) + ")"

DAY = r"(\d{1,2})(?:st|nd|rd|th)?"

MONTH_FIRST = re.compile(rf"\b({MONTH})\s+{DAY}\b(?!:)")                       # January 15th

DAY_FIRST_ORDINAL = re.compile(rf"\b(?:the\s+)?{DAY}\s+(?:of\s+)?({MONTH})\b")   # 15th January, the 15th of January

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

WEEKDAY_DATE = re.compile(rf"\b({'|'.join(WEEKDAYS)}),?\s+{DAY}\s+(?:of\s+)?({MONTH})\b")   # Monday 21 December



def day_first(text):
    """'January 15th' and '15th of January' become '15 January', the style of the rest of the minutes."""
    text = MONTH_FIRST.sub(lambda m: f"{int(m.group(2))} {m.group(1)}", text)
    return DAY_FIRST_ORDINAL.sub(lambda m: f"{int(m.group(1))} {m.group(2)}", text)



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

WEEKDAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
               "december"]

NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                "nine": 9, "ten": 10, "twelve": 12}

ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9,
            "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14, "fifteenth": 15, "sixteenth": 16,
            "seventeenth": 17, "eighteenth": 18, "nineteenth": 19, "twentieth": 20, "thirtieth": 30}

ORDINAL_WORDS = r"(?:(?:twenty|thirty) (?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth)|" + "|".join(ORDINALS) + ")"

MONTH_WORDS = "|".join(m[:3] + r"[a-z]*" for m in MONTH_NAMES)

SUPPORTED = ("today, tomorrow, yesterday, a weekday (Friday, next Friday), next week, end of the week / month / year, "
             "the end of a month (end of January), in N days / weeks / months, or a date like 15 January or "
             "the thirty first of January")



class UnknownPhrase(ValueError):
    """A date phrase that cannot be worked out."""



def ordinal_number(words):
    """'thirty first' -> 31, 'ninth' -> 9"""
    parts = words.split()
    return {"twenty": 20, "thirty": 30}[parts[0]] + ORDINALS[parts[1]] if len(parts) == 2 else ORDINALS[parts[0]]



def spoken_numbers(text):
    """A day said in words next to a month becomes digits: 'thirty first of january' -> '31 of january'."""
    text = re.sub(rf"\b({ORDINAL_WORDS}) (?=(?:of )?(?:{MONTH_WORDS})\b)", lambda m: f"{ordinal_number(m.group(1))} ", text)
    return re.sub(rf"\b({MONTH_WORDS}) ({ORDINAL_WORDS})\b", lambda m: f"{m.group(1)} {ordinal_number(m.group(2))}", text)



def phrase_key(text):
    """A date phrase or a line of the meeting, so that 'the fifteenth of January' and '15 January' are the same words."""
    text = spoken_numbers(re.sub(r"[^a-z0-9 ]", " ", text.lower()))
    text = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", text)
    return " ".join(w for w in text.split() if w not in ("the", "on", "by", "before", "until", "till", "at", "of", "coming", "upcoming"))



def month_end(month_number, today):
    """The last day of that month, in the year in which it is next (or just was: up to 60 days ago)."""
    found = date(today.year, month_number, monthrange(today.year, month_number)[1])
    return found if (found - today).days >= -60 else date(today.year + 1, month_number, monthrange(today.year + 1, month_number)[1])

# date phrases said without a day and month, which are worked out from the date of the meeting
DATE_SAID = re.compile(
    rf"\b(?:(?:next\s+)?(?:{'|'.join(WEEKDAY_NAMES)})|day after tomorrow|tomorrow|next week|end of (?:the )?(?:week|month|year)|"
    r"in (?:\d+|a|one|two|three|four|five|six) (?:days?|weeks?|months?))\b", re.IGNORECASE)



def long_day(day):
    return f"{day.strftime('%A')} {day.day} {day.strftime('%B %Y')}"



def add_months(day, months):
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))



def resolve_phrase(phrase, today):
    """(what the phrase means in words, ISO date or '') counted from the day `today`."""
    text = re.sub(r"[^a-z0-9 ]", " ", phrase.lower())
    text = re.sub(r"\b(?:the|on|by|before|until|till|at|coming|upcoming)\b", " ", text)
    text = spoken_numbers(" ".join(text.split()))
    monday = today - timedelta(days=today.weekday())
    exact = lambda day: (long_day(day), day.isoformat())

    if text in ("today", "tonight", "this morning", "this afternoon", "this evening"):
        return exact(today)
    if text == "tomorrow":
        return exact(today + timedelta(days=1))
    if text == "yesterday":
        return exact(today - timedelta(days=1))
    if text == "day after tomorrow":
        return exact(today + timedelta(days=2))
    weekday = re.fullmatch(r"(?:(next|this|last) )?(" + "|".join(WEEKDAY_NAMES) + ")", text)
    if weekday:
        which, target = weekday.group(1), WEEKDAY_NAMES.index(weekday.group(2))
        if which == "next":
            return exact(monday + timedelta(days=7 + target))      # the weekday of next week
        if which == "last":
            return exact(today - timedelta(days=(today.weekday() - target - 1) % 7 + 1))      # the last one before today
        return exact(today + timedelta(days=(target - today.weekday() - 1) % 7 + 1))   # the next one after today
    if text == "next week":
        following = monday + timedelta(days=7)
        return f"the week of Monday {following.day} {following.strftime('%B %Y')}", following.isoformat()
    if text in ("end of week", "end of this week", "this week"):
        return exact(monday + timedelta(days=4))
    if text == "end of next week":
        return exact(monday + timedelta(days=11))
    if text in ("end of month", "end of this month"):
        return exact(date(today.year, today.month, monthrange(today.year, today.month)[1]))
    if text == "end of next month":
        later = add_months(today, 1)
        return exact(date(later.year, later.month, monthrange(later.year, later.month)[1]))
    if text == "next month":
        later = add_months(today, 1)
        return f"{later.strftime('%B %Y')} (no day given)", ""
    if text in ("end of year", "end of this year"):
        return exact(date(today.year, 12, 31))
    if text == "next year":
        return f"{today.year + 1} (no day given)", ""
    ahead = re.fullmatch(r"in (\d+|" + "|".join(NUMBER_WORDS) + r") (day|week|month)s?", text) or \
        re.fullmatch(r"(\d+|" + "|".join(NUMBER_WORDS) + r") (day|week|month)s? (?:from now|later)", text)
    if ahead:
        count = int(ahead.group(1)) if ahead.group(1).isdigit() else NUMBER_WORDS[ahead.group(1)]
        unit = ahead.group(2)
        return exact(today + timedelta(days=count * (1 if unit == "day" else 7)) if unit != "month" else add_months(today, count))
    month = MONTH_WORDS
    end_of = re.fullmatch(r"end of (" + month + ")", text)
    if end_of:
        return exact(month_end([m[:3] for m in MONTH_NAMES].index(end_of.group(1)[:3]) + 1, today))
    alone = re.fullmatch(r"(?:in )?(" + month + ")", text)
    if alone:
        last_day = month_end([m[:3] for m in MONTH_NAMES].index(alone.group(1)[:3]) + 1, today)
        return f"{last_day.strftime('%B %Y')} (no day given)", ""
    explicit = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)? (?:of )?(" + month + ")", text) or \
        re.fullmatch(r"(" + month + r") (\d{1,2})(?:st|nd|rd|th)?", text)
    if explicit:
        parts = explicit.groups()
        day_text, month_text = (parts[0], parts[1]) if parts[0].isdigit() else (parts[1], parts[0])
        month_number = [m[:3] for m in MONTH_NAMES].index(month_text[:3]) + 1
        try:
            found = date(today.year, month_number, int(day_text))
        except ValueError:
            raise UnknownPhrase(f"'{phrase}' is not a real date.")
        if (found - today).days < -60:
            found = date(today.year + 1, month_number, int(day_text))
        return exact(found)
    raise UnknownPhrase(f"I cannot work out '{phrase}'. I understand: {SUPPORTED}.")
