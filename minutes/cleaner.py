"""The checks on what the model wrote: every bullet has to stand on the lines it cites."""
import re
from collections import Counter

from meeting.dates import day_first, drop_unsaid_deadline, fix_weekday_dates
from meeting.numbers import in_digits
from meeting.text import ACTION_COMMIT, clean_owner, common_words, is_duplicate, stems
from meeting.transcript import LINE_ID, speaker_name
from minutes.template import clean_text
from model.prompts import MAX_ACTIONS, MAX_BULLETS, MAX_EDGE, MAX_TOPICS


REACH = {"topic": 2, "action": 1, "edge": 3}   # lines either side of a cited line where a bullet's words may be found

EDGE_LINES = 40     # an opening or closing bullet that cites lines this near the start or end is kept whatever its wording

# titles of topics that are really one of the fixed rows: their bullets are moved there
ACTION_TOPIC = re.compile(r"^(?:actions?(?: items?| points?)?(?: and follow[- ]?ups?)?|follow[- ]?ups?|next steps|"
                          r"(?:assigned )?tasks(?: assigned)?|task (?:allocation|assignments?))$", re.I)

OPENING_TOPIC = re.compile(r"^(?:opening(?: and welcome| remarks)?|welcome(?: and introductions?)?)$", re.I)

CLOSING_TOPIC = re.compile(r"^(?:(?:meeting )?closing(?: remarks)?|adjournment|conclusion of (?:the )?meeting)$", re.I)

LEAD_NEAR = 3       # the lead has to speak within this many lines of a line the topic cites

SAME_TOPIC = 0.5    # word overlap of two titles that makes consecutive topics one

NO_LEAD = ("", "none", "n/a", "nobody", "no one", "unknown", "not stated", "unclear", "everyone", "the group")

NO_ACTIONS = "No action items were identified in the transcript."

PERSON_DOES = re.compile(r"^((?:[A-Z][a-z]+ )*[A-Z][a-z]+) (?:to|will|presented|suggested|proposed|asked|reported|raised|noted|"
                         r"said|agreed|confirmed|volunteered|offered|explained)\b")   # 'Rose to send ...', 'Rose suggested ...'

FIRST_PERSON = re.compile(r"\bI(?:'ll| will| can| shall|'m going to| am going to)\b")

TITLES = {"dr", "prof", "professor", "mr", "mrs", "ms", "miss"}

GROUP_SUBJECT = re.compile(r"^(?:each|every|all|both|everyone|everybody|anyone|members?|the (?:members|group|team|department))\b", re.I)



class Cleaner:
    """Checks what the model wrote against the lines of the meeting."""

    def __init__(self, utterances, speakers, labels, meeting_day=None):
        self.meeting_day = meeting_day
        self.utterances = utterances
        self.by_id = {u["line_id"]: u["text"] for u in utterances}
        self.index = {u["line_id"]: i for i, u in enumerate(utterances)}
        self.words = [stems(u["text"]) for u in utterances]
        self.common = common_words(self.words, utterances)
        self.speakers, self.labels = speakers or {}, labels or {}
        self.removed = []   # what the checks took out, and why: shown with the agent activity
        # every word of the meeting and every name of the people in it: a person named outside these was made up
        self.known = set(re.findall(r"[a-z]+", " ".join(u["text"] for u in utterances).lower()))
        for name in [speaker_name(entry) for entry in self.speakers.values()] + list(self.labels.values()):
            self.known |= set(re.findall(r"[a-z]+", name.lower()))

    def made_up_person(self, text):
        """'Rose to send the slides': the bullet starts with a person, and no word of that name is in the meeting."""
        found = PERSON_DOES.match(text)
        names = [w.lower() for w in found.group(1).split()] if found else []
        names = [w for w in names if w not in TITLES]
        return bool(names) and not any(w in self.known for w in names)

    def drop(self, text, why):
        if text:
            self.removed.append({"text": text, "why": why})

    def bullet(self, item, shown, need_commit=False, reach=REACH["topic"], edge=None):
        if not isinstance(item, dict):
            return None
        text = day_first(clean_text(item.get("text")))
        raw = item.get("line_ids") or []
        ids = list(dict.fromkeys(LINE_ID.findall(" ".join(map(str, raw)) if isinstance(raw, list) else str(raw))))
        good = [i for i in ids if i in shown]
        if not text or not good:
            return self.drop(text, "it cites no line that was read")
        if self.made_up_person(text):
            return self.drop(text, "it names somebody who is not in the meeting")
        near, around = set(), set()
        for i in good:
            at = self.index[i]
            for j in range(max(0, at - reach), min(len(self.words), at + reach + 1)):
                near |= self.words[j]
                around.add(j)
        text = fix_weekday_dates(text, self.meeting_day, " ".join(self.utterances[j]["text"] for j in sorted(around)))
        mine = stems(text) - self.common
        at_edge = (edge == "opening" and all(self.index[i] < EDGE_LINES for i in good)
                   or edge == "closing" and all(self.index[i] >= len(self.utterances) - EDGE_LINES for i in good))
        if mine and not mine & near and not at_edge:
            return self.drop(text, "its words are not in the lines it cites")
        if need_commit:
            if not any(ACTION_COMMIT.search(self.utterances[j]["text"]) for j in around):
                return self.drop(text, "nobody takes on or gives a task in the lines it cites")
            text = drop_unsaid_deadline(text, " ".join(self.utterances[j]["text"] for j in sorted(around)))
        return {"text": in_digits(text), "ids": good}

    def main_speaker(self, bullets):
        """Who leads a fixed row: the speaker of most of the lines its bullets start from."""
        said = Counter(self.utterances[self.index[b["ids"][0]]]["speaker"] for b in bullets if b["ids"])
        return self.display(said.most_common(1)[0][0]) if said else ""

    def fix_owner(self, text, ids, owner):
        """'Grace Liu to put the deadlines in the calendar', when the lines it cites are Lena saying 'I'll put them in the
        calendar': the person who said 'I'll ...' in the cited lines is the owner. Only changed when that is clear: one person
        says 'I'll' in the lines, the named person is not mentioned or speaking in them. Returns (text, owner)."""
        found = PERSON_DOES.match(text)
        named = self.letter_of(found.group(1)) if found else None
        promised = {self.utterances[self.index[i]]["speaker"] for i in ids if FIRST_PERSON.search(self.by_id[i])}
        if named is None or len(promised) != 1:
            return text, owner
        (speaker,) = promised
        if speaker == named or speaker not in self.speakers:
            return text, owner
        cited = " ".join(self.by_id[i] for i in ids).lower()
        speaking = {self.utterances[self.index[i]]["speaker"] for i in ids}
        words = re.findall(r"[a-z]{3,}", self.display(named).lower())
        if named in speaking or any(re.search(rf"\b{w}\b", cited) for w in words):
            return text, owner
        shown = self.display(speaker)
        return shown + text[len(found.group(1)):], shown

    def letter_of(self, name):
        wanted = clean_text(re.split(r"[,(]", name)[0]).lower()
        if not wanted:
            return None
        spoken = {u["speaker"] for u in self.utterances}
        said = re.fullmatch(r"(?:speaker\s+)?([a-z])", wanted)
        if said and said.group(1).upper() in spoken:
            return said.group(1).upper()
        for letter, entry in self.speakers.items():
            full = speaker_name(entry).lower()
            options = {full, self.labels.get(letter, "").lower(), full.split()[0] if full.split() else ""}
            if wanted in options:
                return letter
        return None

    def display(self, letter):
        return speaker_name(self.speakers[letter]) if letter in self.speakers else f"Speaker {letter}"

    def lead(self, name, ids):
        name = clean_text(name)
        if name.lower() in NO_LEAD:
            return ""
        letter = self.letter_of(name)
        if letter is None:
            return ""
        near = [j for i in ids for j in range(max(0, self.index[i] - LEAD_NEAR),
                                              min(len(self.utterances), self.index[i] + LEAD_NEAR + 1))]
        if not any(self.utterances[j]["speaker"] == letter for j in near):
            return ""
        return self.display(letter)

    def owner_note(self, owner, text):
        """The text already starts with who does the task. If it does not name the owner, add the owner in brackets."""
        raw = clean_owner(owner, self.speakers, self.labels)
        if raw == "not stated":
            return text
        if GROUP_SUBJECT.match(text.strip()):
            return text
        letter = self.letter_of(raw) or self.letter_of(clean_text(owner))
        if letter is None:
            return text
        shown = self.display(letter)
        mentioned = re.findall(r"[A-Za-z]{3,}", shown.lower())
        if any(re.search(rf"\b{re.escape(w)}\b", text.lower()) for w in mentioned):
            return text
        return f"{text} ({shown})"

    def part(self, data, shown, first, last):
        """Clean one answer. first/last say whether the lines include the start / the end of the meeting."""
        edges = {}
        for key, allowed in (("opening", first), ("closing", last)):
            given = [i for i in data[key][:MAX_EDGE]]
            if allowed:
                edges[key] = [b for b in (self.bullet(i, shown, reach=REACH["edge"], edge=key) for i in given) if b]
            else:
                edges[key] = []
        topics = []
        for topic in data["topics"][:MAX_TOPICS]:
            listed = topic.get("bullets") if isinstance(topic, dict) else None
            if not isinstance(listed, list):
                continue
            bullets = [b for b in (self.bullet(i, shown) for i in listed[:MAX_BULLETS]) if b]
            title = clean_text(topic.get("title")).strip(" .:")[:80]
            if not title or not bullets:
                continue
            ids = [i for b in bullets for i in b["ids"]]
            topics.append({"title": title, "lead": self.lead(topic.get("lead"), ids), "bullets": bullets})
        actions = []
        for item in data["actions"][:MAX_ACTIONS]:
            kept = self.bullet(item, shown, need_commit=True, reach=REACH["action"])
            if kept:
                kept["text"], owner = self.fix_owner(kept["text"], kept["ids"], item.get("owner"))
                kept["text"] = self.owner_note(owner, kept["text"])
                actions.append(kept)
        kept_topics = []
        for topic in topics:
            title = topic["title"]
            row = (actions if ACTION_TOPIC.match(title) else edges["opening"] if OPENING_TOPIC.match(title)
                   else edges["closing"] if CLOSING_TOPIC.match(title) else None)
            if row is None:
                kept_topics.append(topic)
                continue
            for bullet in topic["bullets"]:     # nothing is lost: what the row does not have yet moves into it
                if not is_duplicate(bullet["text"], [b["text"] for b in row], loose=True):
                    row.append(bullet)
        return {"opening": edges["opening"], "topics": kept_topics, "actions": actions, "closing": edges["closing"]}



def same_topic(first, second):
    a, b = stems(first), stems(second)
    return bool(a and b) and len(a & b) / len(a | b) >= SAME_TOPIC



def topics_can_merge(first, second):
    """Do not merge similarly titled agenda items led by different speakers (notably presentations)."""
    first_lead, second_lead = clean_text(first.get("lead")), clean_text(second.get("lead"))
    if first_lead and second_lead and first_lead.casefold() != second_lead.casefold():
        return False
    return same_topic(first.get("title", ""), second.get("title", ""))



def merge_parts(parts):
    """Join the cleaned parts: the opening from the first, the closing from the last, topics that run on are one."""
    merged = {"opening": parts[0]["opening"], "topics": [], "actions": [], "closing": parts[-1]["closing"]}
    for part in parts:
        for topic in part["topics"]:
            last = merged["topics"][-1] if merged["topics"] else None
            if last and topics_can_merge(last, topic):
                have = [b["text"] for b in last["bullets"]]
                for bullet in topic["bullets"]:
                    if not is_duplicate(bullet["text"], have, loose=True):
                        last["bullets"].append(bullet)
                        have.append(bullet["text"])
                last["lead"] = last["lead"] or topic["lead"]
            else:
                merged["topics"].append({**topic, "bullets": list(topic["bullets"])})
        for action in part["actions"]:
            texts = [a["text"] for a in merged["actions"]]
            # Only collapse genuinely similar action wording. Broad word overlap can erase
            # distinct deliverables such as "upload minutes" and "upload own work".
            if not is_duplicate(action["text"], texts, loose=True):
                merged["actions"].append(action)
    return merged
