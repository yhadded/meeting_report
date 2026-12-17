import re

from report.merge import _stem


STOP = {
    "the", "an", "will", "be", "to", "of", "and", "or", "for", "in", "on", "that", "this", "it", "is", "are", "with",
    "as", "at", "by", "if", "their", "its", "should", "how", "what", "include", "about", "into", "from", "can", "may",
    "use", "exact", "whether", "there", "have", "has", "was", "were", "not", "more", "some",
}
def _stems(text):
    return {_stem(w) for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 2 and w not in STOP}


def _common(words, utterances):
    """Words that are in more than 5% of the lines are the topic of the whole meeting, not of one point."""
    counts = {}
    for line_words in words:
        for w in line_words:
            counts[w] = counts.get(w, 0) + 1
    limit = max(10, int(0.05 * len(utterances)))
    return {w for w, n in counts.items() if n > limit}
