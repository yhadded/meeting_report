"""The lines that sound like a task or a decision."""
import re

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


