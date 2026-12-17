"""Dates in the minutes: one style (15 January), and a check that a weekday and a date come from the same line."""
import re

from scoring.new_words import ordinals_said

MONTHS = "January February March April May June July August September October November December".split()
WEEKDAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
MONTH = "(?:" + "|".join(MONTHS) + ")"
DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
MONTH_FIRST = re.compile(rf"\b({MONTH})\s+{DAY}\b(?!:)")                       # January 15th
DAY_FIRST_ORDINAL = re.compile(rf"\b(?:the\s+)?{DAY}\s+(?:of\s+)?({MONTH})\b")   # 15th January, the 15th of January
WEEKDAY_DATE = re.compile(rf"\b({'|'.join(WEEKDAYS)})\b\W{{0,3}}(?:the\s+)?(?:(?:{DAY}\s+(?:of\s+)?{MONTH})|(?:{MONTH}\s+{DAY}))\b")


def day_first(text):
    """'January 15th' and '15th of January' become '15 January', the style of the rest of the minutes."""
    text = MONTH_FIRST.sub(lambda m: f"{int(m.group(2))} {m.group(1)}", text)
    return DAY_FIRST_ORDINAL.sub(lambda m: f"{int(m.group(1))} {m.group(2)}", text)


def day_numbers(line):
    """Day numbers one line says, in digits ('15th') or in words ('the fifteenth')."""
    said = {int(d) for d in re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)?\b", line)}
    return said | ordinals_said(" " + " ".join(re.findall(r"[a-z]+", line.lower())) + " ")


def weekday_date_mismatches(texts_and_lines):
    """A bullet that says 'Monday, 15 January' has to have a cited line that says both Monday and the 15th.
    Takes (bullet text, [text of each cited line]) pairs and returns the bullets where no single line does."""
    bad = []
    for text, lines in texts_and_lines:
        for found in WEEKDAY_DATE.finditer(text):
            weekday = found.group(1).lower()
            day = next(int(g) for g in (found.group(2), found.group(3)) if g)
            if not any(weekday in line.lower() and day in day_numbers(line) for line in lines):
                bad.append(found.group(0))
                break
    return bad
