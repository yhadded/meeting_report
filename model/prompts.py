"""Instructions and JSON answer format for the agent and the shared minutes writer."""

# ----------------------------------------------------------------------------------------------------------------------
# The minutes writer: one call turns the agent's gathered lines into the opening, topics, actions and closing.
# ----------------------------------------------------------------------------------------------------------------------

MAX_TOPICS = 18     # allow separate agenda items without forcing unrelated topics together
MAX_BULLETS = 12    # allow detailed topics without forcing separate points together
MAX_ACTIONS = 50
MAX_TASK_ACTIONS = 20   # actions the action call may write: a small model that starts repeating itself stops here
MAX_EDGE = 2        # bullets for the opening and for the closing

SYSTEM = (
    "You are Meeting Notes Helper. You write the minutes of a meeting, as a careful minute-taker would. You know the "
    "meeting only from the lines in the customer's message. Each line starts with its ID and the speaker. "
    "Write these parts. opening: how the meeting started (called to order, welcome, purpose or agenda), at most 2 "
    "bullets, an empty list if the lines show nothing of it. topics: the subjects discussed, in the order they came up. "
    "Talk about the same subject that follows on is one topic, but keep distinct agenda items separate. "
    "CRITICAL PRESENTATION RULE: every presentation by a different speaker MUST be its own topic/agenda item, "
    "with that speaker as lead and a summary of that presentation only. Never combine multiple presenters into one "
    "row called 'Presentations' or a similar umbrella heading. "
    "Also give separate rows to distinct discussion topics even when they concern the same product. Within each topic, use one bullet for each distinct substantive point, in the order discussed. Preserve separate figures, findings, requirements, concerns, suggestions, alternatives and outcomes rather than combining them into a vague summary. Use several bullets when the discussion supports them, but never split one point merely to increase the bullet count. "
    f"Use specific titles of 2 to 7 words, not generic headings. Give each topic 1 to {MAX_BULLETS} substantive bullets; "
    f"at most {MAX_TOPICS} topics. actions: what a speaker "
    "takes on or is given to do after the meeting. Extract every distinct task, including tasks assigned to a named person, "
    "the whole group, or a subset of attendees. Include explicit commitments, direct requests, collective "
    "instructions, role-based assignments, and agreed or planned tasks. Treat each distinct deliverable as a separate action, even when one speaker "
    "lists several tasks in one sentence or the tasks are spread across different topics. Capture both the coordinator's "
    "shared upload and each participant's own upload when both are requested. Include follow-up work such as summaries, "
    "questionnaires, monitoring, research and preparation only when the transcript assigns or requests it. Do not omit "
    "a task just because its owner or deadline is missing; use owner 'not stated' when necessary. Do not turn general "
    "suggestions into actions unless someone was asked or agreed to do them. Start each action with the responsible person "
    "or group when known, followed by 'to' and the task. Keep role labels when no person is named. "
    "An empty list if there are none. closing: "
    "how the meeting ended (thanks, next meeting, adjourned), at most 2 bullets, an empty list if the lines show "
    "nothing of it. "
    "A discussion bullet is formal and neutral, in the third person and the past tense, usually 2 to 3 sentences and "
    "up to 55 words when needed to preserve meaningful detail. Explain the actual substance: key arguments, evidence, "
    "examples, technical components, alternatives considered, concerns and outcomes. Do not replace a detailed "
    "discussion with a generic statement such as 'the group discussed the design'. Preserve important statistics, "
    "percentages, prices, limits, product requirements, named components and reasons stated in the transcript. "
    "Keep different presenters' material in their own topic rows. A bullet should say what was presented, discussed, "
    "agreed or decided, like 'The group agreed to ...' "
    "or 'It was noted that ...'. Do not quote the speakers and do not write in the first person. A wish or an "
    "opinion is reported as a suggestion by the person who said it, never as a decision. "
    "Be careful with proposals that are challenged or left unresolved: do not report them as agreed. "
    "Separate confirmed decisions from preferences, recommendations, open questions and items to investigate. "
    "When the group rejects an option or narrows scope, record that outcome and its stated reason only; never invent "
    "a rationale. Preserve concrete product requirements, numerical limits, brand/identity requirements and rejected "
    "features in the topic bullets when discussed. Do not silently drop a requirement because it is not a formal vote. "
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


# The actions are written in their own call, from the lines the agent found tasks in: in one answer with the whole meeting a
# small model loses them.
ACTION_SYSTEM = (
    "You are Meeting Notes Helper. You write the action items of a meeting. You are given only the lines where somebody may "
    "be taking on or giving a task, each with a few lines around it. A group of lines ends where '...' stands. Each line "
    "starts with its ID and the speaker. "
    "Write one action for each thing that somebody has to do after the meeting. When one sentence gives different people or "
    "groups different tasks, write one action for each of them. Start with who has to do it, as the lines name them, or "
    "'Everyone', then 'to', then exactly what is to be done, and the deadline if one was said. "
    "Leave out ideas and opinions about the subject, how the present meeting is run, and things already done. Somebody saying what they are about to present or talk about now is not an action. "
    "line_ids: the IDs of 1 to 4 lines the action comes from. owner: who has to do it, or 'not stated'. "
    "Never invent a person, a task or a date. An empty list if nobody has anything to do."
)


def action_schema(plain=False):
    return {"type": "object", "properties": {"actions": _list(_bullet_schema(plain, owner=True), MAX_TASK_ACTIONS, plain)},
            "required": ["actions"]}


def window_note(number, total):
    if total <= 1:
        return ""
    return (f" These lines are part {number} of {total} of the meeting. Write opening only if they include the start "
            f"of the meeting and closing only if they include its end.")


def _bullet_schema(plain, owner=False):
    ids = {"type": "array", "items": {"type": "string"}} if plain else {
        "type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 4}
    props = {"text": {"type": "string"} if plain else {"type": "string", "maxLength": 480}, "line_ids": ids}
    if owner:
        props["owner"] = {"type": "string"}
    return {"type": "object", "properties": props, "required": ["text", "line_ids"] + (["owner"] if owner else [])}


def _list(item, cap, plain):
    return {"type": "array", "items": item} if plain else {"type": "array", "items": item, "maxItems": cap}


def schema(plain=False, actions=True):
    topic = {"type": "object", "properties": {
        "title": {"type": "string"} if plain else {"type": "string", "maxLength": 80},
        "lead": {"type": "string"},
        "bullets": _list(_bullet_schema(plain), MAX_BULLETS, plain)},
        "required": ["title", "lead", "bullets"]}
    props = {"opening": _list(_bullet_schema(plain), MAX_EDGE, plain),
             "topics": _list(topic, MAX_TOPICS, plain),
             "actions": _list(_bullet_schema(plain, owner=True), MAX_ACTIONS, plain),
             "closing": _list(_bullet_schema(plain), MAX_EDGE, plain)}
    if not actions:     # they were written in their own call
        del props["actions"]
    return {"type": "object", "properties": props, "required": list(props)}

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
    "up to 120 lines at a time; you may ask for several ranges in one reply. Call find_commitments for the whole meeting to check that no task was missed; if more task "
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
               "and use it for that phrase only. Never add a date that nobody said:\n{facts}\n\n")

