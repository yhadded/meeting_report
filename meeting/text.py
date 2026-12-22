"""Comparing words: stems, duplicates, the lines that sound like a task or a decision, and owners."""
import re

from meeting.transcript import LINE_ID, with_role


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
