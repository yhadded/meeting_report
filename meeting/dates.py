import re
from datetime import date


UNITS_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]

TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]

TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]

_UNIT, _TEEN, _TEN = "|".join(UNITS_WORDS[1:]), "|".join(TEENS), "|".join(TENS)

_UNDER_100 = rf"(?:(?:{_TEN})(?:[\s-](?:{_UNIT}))?|{_TEEN})"

_MEASURE = r"(?=[\s-]+(?:per\s?cent|%|euros?|pounds?|dollars?|million|years?|months?|weeks?|days?|hours?|minutes?)\b)"

NUMBER_SAID = re.compile(
    rf"\b(?:(?:a|{_UNIT})\s+hundred(?:\s+(?:and\s+)?(?:{_UNDER_100}|{_UNIT}))?|"
    rf"(?:{_UNDER_100}|{_UNIT})\s+point\s+(?:zero|{_UNIT})|{_UNDER_100}|(?:{_UNIT}){_MEASURE})\b(?![\s-]+(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth)\b)", re.IGNORECASE)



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



_FIRST_NINE = "first|second|third|fourth|fifth|sixth|seventh|eighth|ninth"

ORDINALS = (_FIRST_NINE + "|tenth|eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|"
            "nineteenth|twentieth|thirtieth").split("|")

_DAY = rf"(?:(?:twenty|thirty)[\s-](?:{_FIRST_NINE})|{'|'.join(ORDINALS)})"

_MONTH = "January|February|March|April|May|June|July|August|September|October|November|December"

DATE_IN_WORDS = re.compile(rf"\b(?:[Tt]he\s+)?({_DAY})(?:(\s+(?:to|and)\s+)(?:the\s+)?({_DAY}))?\s+(?:of\s+)?({_MONTH})\b")



def _day(words):
    words = re.split(r"[\s-]+", words.lower())
    last = ORDINALS.index(words[-1])
    number = {20: 29}.get(last, last) + 1
    return number + (_value(words[:-1]) if len(words) > 1 else 0)



def _date(match):
    first, joint, second, month = match.groups()
    return f"{_day(first)}{joint + str(_day(second)) if second else ''} {month}"



def in_digits(text):
    text = DATE_IN_WORDS.sub(_date, text)
    def digits(match):
        words = re.split(r"[\s-]+", match.group(0).lower())
        if "point" in words:
            at = words.index("point")
            return f"{_value(words[:at])}.{_value(words[at + 1:])}"
        return str(_value(words))
    return re.sub(r"\b(\d+) and a half\b", r"\1.5", NUMBER_SAID.sub(digits, text))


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
    word = word.lower()
    if len(word) >= 3:
        for number, name in enumerate(MONTHS, 1):
            if name.lower().startswith(word):
                return number
    return None



def read_day(text):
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

OPENING_LINES = 30

_HOUR = rf"(?:{'|'.join(UNITS_WORDS[1:] + TEENS[:3])}|1[0-2]|0?[1-9])"

_MINUTE = rf"(?:oh[\s-]+(?:{_UNIT})|{_UNDER_100}|[0-5]\d|o'?clock)"

CLOCK_SAID = re.compile(rf"\b(?:it'?s|it is|time is|at)(?:\s+(?:approximately|about|now|exactly))?\s+"
                        rf"({_HOUR})(?:\s*[:.]\s*|[\s-]+)({_MINUTE})\b", re.IGNORECASE)

LENGTH_SAID = re.compile(rf"\b(?:we have|we've got|we got)(?:\s+(?:about|only))?\s+({_UNDER_100}|\d{{2,3}})\s+minutes\b",
                         re.IGNORECASE)



def spoken_time(lines):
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

def long_day(day):
    return f"{day.strftime('%A')} {day.day} {day.strftime('%B %Y')}"
