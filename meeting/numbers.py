"""Numbers that were said in words."""
import re


UNITS_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]

TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]

TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]

_UNIT, _TEEN, _TEN = "|".join(UNITS_WORDS[1:]), "|".join(TEENS), "|".join(TENS)

_UNDER_100 = rf"(?:(?:{_TEN})(?:[\s-](?:{_UNIT}))?|{_TEEN})"

_MEASURE = r"(?=[\s-]+(?:per\s?cent|%|euros?|pounds?|dollars?|million|years?|months?|weeks?|days?|hours?|minutes?)\b)"

# 'sixty five', 'a hundred', 'two hundred and fifty', 'twelve point five'; one to nine only before a unit ('five euros')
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

# 'the fifteenth of January', 'the fifth to the ninth of January'
DATE_IN_WORDS = re.compile(rf"\b(?:[Tt]he\s+)?({_DAY})(?:(\s+(?:to|and)\s+)(?:the\s+)?({_DAY}))?\s+(?:of\s+)?({_MONTH})\b")



def _day(words):
    words = re.split(r"[\s-]+", words.lower())
    last = ORDINALS.index(words[-1])
    number = {20: 29}.get(last, last) + 1     # 'twentieth' is 20, 'thirtieth' is 30
    return number + (_value(words[:-1]) if len(words) > 1 else 0)



def _date(match):
    first, joint, second, month = match.groups()
    return f"{_day(first)}{joint + str(_day(second)) if second else ''} {month}"



def in_digits(text):
    """Numbers written as words become digits, the way minutes write them."""
    text = DATE_IN_WORDS.sub(_date, text)
    def digits(match):
        words = re.split(r"[\s-]+", match.group(0).lower())
        if "point" in words:
            at = words.index("point")
            return f"{_value(words[:at])}.{_value(words[at + 1:])}"
        return str(_value(words))
    return NUMBER_SAID.sub(digits, text)
