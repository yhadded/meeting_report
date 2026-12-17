import re
from collections import Counter

from meeting.passages import LINE_ID
from report.sections import split_sections


WORD = re.compile(r"[a-z]+")


def _words(text):
    return set(re.sub(r"[^a-z0-9 ]", " ", LINE_ID.sub("", text).lower()).split())


def is_duplicate(item, kept, loose=False):
    words, ids = _words(item), set(LINE_ID.findall(item))
    for other in kept:
        other_words = _words(other)
        if words == other_words:
            return True
        if loose and words and other_words and len(words & other_words) / len(words | other_words) >= 0.6:
            return True
        if ids and ids == set(LINE_ID.findall(other)) and words and other_words:
            if len(words & other_words) / len(words | other_words) >= 0.5:
                return True
    return False


def _stem(word):
    for suffix in ("ing", "ed", "s"):
        if len(word) >= len(suffix) + 4 and word.endswith(suffix) and not word.endswith("ss"):
            word = word[:-len(suffix)]
            break
    return word.rstrip("e")


def word_counts(text, minimum):
    counts, shown = Counter(), {}
    for word in WORD.findall(text.lower()):
        if len(word) >= minimum:
            stem = _stem(word)
            counts[stem] += 1
            shown.setdefault(stem, word)
    return counts, shown


def report_body(report):
    blocks = [b["body"] for b in split_sections(report) if b["name"]]
    return LINE_ID.sub(" ", "\n".join(blocks) if blocks else (report or ""))
