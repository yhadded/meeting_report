"""Word-level comparisons the minutes rely on: whether two bullets say the same thing, and whether a bullet's words
can be found near the lines it cites."""
import re

from meeting.passages import LINE_ID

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
