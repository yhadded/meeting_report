"""Dates in the minutes: one style (15 January)."""
import re

MONTHS = "January February March April May June July August September October November December".split()
MONTH = "(?:" + "|".join(MONTHS) + ")"
DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
MONTH_FIRST = re.compile(rf"\b({MONTH})\s+{DAY}\b(?!:)")                       # January 15th
DAY_FIRST_ORDINAL = re.compile(rf"\b(?:the\s+)?{DAY}\s+(?:of\s+)?({MONTH})\b")   # 15th January, the 15th of January


def day_first(text):
    """'January 15th' and '15th of January' become '15 January', the style of the rest of the minutes."""
    text = MONTH_FIRST.sub(lambda m: f"{int(m.group(2))} {m.group(1)}", text)
    return DAY_FIRST_ORDINAL.sub(lambda m: f"{int(m.group(1))} {m.group(2)}", text)
