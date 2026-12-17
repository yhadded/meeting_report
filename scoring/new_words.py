import re

from report.merge import WORD, _stem, report_body, word_counts


ROLE_WORDS = ("project manager industrial designer user interface designer marketing expert "
              "speaker owner everyone stated").split()
ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen").split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()

ORDINAL_ONES = ("_ first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth "
                "fifteenth sixteenth seventeenth eighteenth nineteenth").split()
ORDINAL_TENS = {"twentieth": 20, "thirtieth": 30, "fortieth": 40, "fiftieth": 50}
ORDINAL_WORD = {w: i for i, w in enumerate(ORDINAL_ONES) if i}
ORDINAL_WORD.update(ORDINAL_TENS)
COMPOUND_ORDINAL = re.compile(r"\b(twenty|thirty|forty|fifty)[ -](first|second|third|fourth|fifth|sixth|seventh|eighth|ninth)\b")
ROUND_HOUR = re.compile(r"(?<![\w.:])(\d{1,2}):00(?![\w:])")      # 10:00 is the hour 10, said as "ten" or "ten o'clock"

NAME = re.compile(r"\b[A-Z][A-Za-z]{2,}\b")

LABEL = re.compile(r"^(\s*(?:[-*\u2022]\s+)?[*_]{0,2})(?:[A-Z][A-Za-z'/&-]*,?\s+){0,4}[A-Z][A-Za-z'/&-]*[*_]{0,2}\s*:", re.M)
NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w])")
GROUPED = re.compile(r"(?<![\w.,])\d{1,3}(?:,\d{3})+(?![\w]|,\d|\.\d)")   # 40,000 is one number, not 40 and 000
THOUSAND_SEPARATOR = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
RANGE_LABEL = re.compile(r"\bLines \d+\s*[-–]\s*\d+\s*:")


def spoken(number):
    if number < 20:
        return ONES[number]
    if number < 100:
        return TENS[number // 10] + (" " + ONES[number % 10] if number % 10 else "")
    return None


def ordinals_said(spoken_text):
    """Numbers the meeting says as ordinals: 'the fifteenth' is 15, 'twenty first' is 21."""
    found = {ORDINAL_WORD[w] for w in spoken_text.split() if w in ORDINAL_WORD}
    for tens, ones in COMPOUND_ORDINAL.findall(spoken_text):
        found.add(spoken_value(tens) + ORDINAL_ONES.index(ones))
    return found


def spoken_value(tens):
    return TENS.index(tens) * 10


def grouped_is_said(value, plain, spoken_text):
    """A number written with separators (40,000) is said when the meeting has its digits or its words ('forty thousand')."""
    if str(value) in set(re.findall(r"\d+", plain)):
        return True
    if value % 1000 == 0 and value < 1000000:
        thousands = value // 1000
        words = spoken(thousands)
        if (words and f" {words} thousand " in spoken_text) or re.search(rf"\b{thousands}\s+thousand\b", plain):
            return True
    return False


def new_words(report, utterances, speakers=None):
    meeting = " ".join(u["text"] for u in utterances).lower()
    said = set(word_counts(meeting, 3)[0])
    allowed = set(ROLE_WORDS)
    for entry in (speakers or {}).values():
        allowed.update(WORD.findall(entry.lower()))
    allowed = {_stem(w) for w in allowed}
    text = RANGE_LABEL.sub(" ", LABEL.sub(r"\1:", report_body(report)))
    names = []
    for found in NAME.finditer(text):
        before = text[:found.start()].rstrip(" \t\"'([")
        stem = _stem(found.group().lower())
        if (before and before[-1] not in ".!?:-*\u2022\n" and stem not in said and stem not in allowed
                and found.group() not in names):
            names.append(found.group())
    plain = THOUSAND_SEPARATOR.sub("", meeting)
    digits = set(re.findall(r"\d+", plain))
    spoken_text = " " + " ".join(WORD.findall(meeting)) + " "
    numbers = []
    for found in GROUPED.findall(text):
        if not grouped_is_said(int(found.replace(",", "")), plain, spoken_text) and found not in numbers:
            numbers.append(found)
    text = ROUND_HOUR.sub(r"\1", GROUPED.sub(" ", text))
    dates = ordinals_said(spoken_text)
    for found in NUMBER.findall(text):
        whole = int(found.split(".")[0])
        words = spoken(whole)
        if (str(whole) not in digits and whole not in dates and not (words and f" {words} " in spoken_text)
                and found not in numbers):
            numbers.append(found)
    return {"names": names, "numbers": numbers}
