"""Instructions and JSON answer format for the agent and the shared minutes writer."""

# ----------------------------------------------------------------------------------------------------------------------
# The minutes writer: one call turns the agent's gathered lines into the opening, topics, actions and closing.
# ----------------------------------------------------------------------------------------------------------------------

MAX_TOPICS = 12     # topics one call may return
MAX_BULLETS = 4     # bullets under one topic
MAX_ACTIONS = 12
MAX_EDGE = 2        # bullets for the opening and for the closing

SYSTEM = (
    "You are Meeting Notes Helper. You write the minutes of a meeting, as a careful minute-taker would. You know the "
    "meeting only from the lines in the customer's message. Each line starts with its ID and the speaker. "
    "Write these parts. opening: how the meeting started (called to order, welcome, purpose or agenda), at most 2 "
    "bullets, an empty list if the lines show nothing of it. topics: the subjects discussed, in the order they came up. "
    "Talk about the same subject that follows on is one topic. Give each topic a short title of 2 to 6 words that "
    f"names its subject, and 1 to {MAX_BULLETS} bullets; at most {MAX_TOPICS} topics. actions: what a speaker "
    "takes on or is given to do after the meeting. One bullet per task, starting with who does it, then 'to', then the task and "
    "its deadline if one was said. Say exactly what is to be done or produced. An idea that nobody takes on is not an action. An empty list if there are none. closing: "
    "how the meeting ended (thanks, next meeting, adjourned), at most 2 bullets, an empty list if the lines show "
    "nothing of it. "
    "A bullet is formal and neutral, in the third person and the past tense, one or two sentences of at most 35 words "
    "that say what was presented, discussed, agreed or decided, like 'The group agreed to ...' or 'It was noted that ...'. "
    "Name the concrete thing that was said about the subject (the choice, figure, problem or reason); a bullet that only "
    "says that something was discussed is not enough. Do not quote the speakers and do not write in the first person. A wish or an "
    "opinion is reported as a suggestion by the person who said it, never as a decision. "
    "lead: for each topic, the speaker who introduced or presented it, written as the name that starts their lines. "
    "Leave it empty when nobody led the topic or you cannot tell. "
    "line_ids: for each bullet the IDs of 1 to 4 lines it comes from. "
    "Never invent names, numbers, dates or decisions. Write only what the lines show."
)
STYLE = (" Write the bullets of the opening, the topics and the closing in the past tense, also for deadlines and plans. "
         "Write a date as the day number and then the month name, without ordinal endings. Actions keep the form: who, "
         "'to', the task.")
STYLE_REMINDER = ("Reminder: past tense for every bullet except the actions, dates with the day number before the month, and "
                  "only what the lines show.")


def window_note(number, total):
    if total <= 1:
        return ""
    return (f" These lines are part {number} of {total} of the meeting. Write opening only if they include the start "
            f"of the meeting and closing only if they include its end.")


def _bullet_schema(plain, owner=False):
    ids = {"type": "array", "items": {"type": "string"}} if plain else {
        "type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 4}
    props = {"text": {"type": "string"} if plain else {"type": "string", "maxLength": 320}, "line_ids": ids}
    if owner:
        props["owner"] = {"type": "string"}
    return {"type": "object", "properties": props, "required": ["text", "line_ids"] + (["owner"] if owner else [])}


def _list(item, cap, plain):
    return {"type": "array", "items": item} if plain else {"type": "array", "items": item, "maxItems": cap}


def schema(plain=False):
    topic = {"type": "object", "properties": {
        "title": {"type": "string"} if plain else {"type": "string", "maxLength": 80},
        "lead": {"type": "string"},
        "bullets": _list(_bullet_schema(plain), MAX_BULLETS, plain)},
        "required": ["title", "lead", "bullets"]}
    return {"type": "object", "properties": {
        "opening": _list(_bullet_schema(plain), MAX_EDGE, plain),
        "topics": _list(topic, MAX_TOPICS, plain),
        "actions": _list(_bullet_schema(plain, owner=True), MAX_ACTIONS, plain),
        "closing": _list(_bullet_schema(plain), MAX_EDGE, plain)},
        "required": ["opening", "topics", "actions", "closing"]}

# ----------------------------------------------------------------------------------------------------------------------
# The agent: it is not given the meeting. It is told how big it is and asks for what it needs with tools.
# ----------------------------------------------------------------------------------------------------------------------

AGENT_SYSTEM = (
    "You are Meeting Notes Helper, an agent that prepares the minutes of a meeting. You do not have the transcript in front "
    "of you: you get it with tools. The tools are get_meeting_info (date, time, place, attendees and transcript size), "
    "read_lines (read lines start to end), search_transcript (find lines containing words), find_commitments (find lines "
    "where somebody takes on or is given a task), find_decisions (find candidate lines where a decision may have been made) "
    "and resolve_date (work out a date phrase from the meeting date). "
    "Work like a careful minute-taker. First call get_meeting_info. Then read the whole transcript in order with read_lines, "
    "up to 120 lines at a time. Call find_commitments for the whole meeting to check that no task was missed; if more task "
    "lines follow, call it again from the line it names. Then call find_decisions for the whole meeting; if more candidate "
    "lines follow, call it again from the line it names. Decision matches are candidates only: inspect their context and "
    "include only decisions actually made, never a proposal or suggestion as a decision. Call resolve_date once for each "
    "different deadline said without a month, exactly as spoken. A date said with its day and month needs no call. Never "
    "look up a phrase nobody said. Use search_transcript when you need to find where something was said. You know only "
    "what the tools return: never guess what a line says. When you have everything you need, reply with the single word "
    "READY and nothing else."
)
AGENT_START = ("Meeting {passage_id}. The transcript has {count} lines, numbered {first} to {last}. {part}You have not read "
               "any of them yet. Prepare the minutes: use the tools to read what you need, then reply READY.")
AGENT_PART = "This is part {number} of {total} of the meeting: you can read lines {first} to {last}. "
AGENT_FACTS = ("What the tools told you besides the lines. Write a date it gives next to the phrase it was worked out for "
               "('by Monday' becomes 'by Monday 21 December 2026') and use it for that phrase only:\n{facts}\n\n")

