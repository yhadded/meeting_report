NAME = "You are Meeting Notes Helper. "
NEVER_INVENT = "Never invent names, owners, deadlines or decisions: write 'not stated' when the lines do not say it."
UNCERTAIN = (" In Uncertain points, list what the lines leave tentative, tabled or unclear, and every question "
             "that nobody answered. Never put a decision there: if the speakers agreed on it, it belongs only "
             "under Decisions.")
SAVE = " Then call save_draft_report once with the complete report, and tell the customer whether it was saved."
NO_IDS = " Do not write line IDs or other references in the report."
QUESTION_TASK = " Task: answer the question from the search results and cite line IDs like [L0004]."
SECTION_CHOICES = ["Summary", "Decisions", "Action items", "Uncertain points"]
DEFAULT_SECTIONS = list(SECTION_CHOICES)
DEFAULT_REQUEST = "Write a draft report of this meeting."

BASE_SYSTEM = (NAME + "You know the meeting only through the search_transcript tool. Search before you answer. "
               + NEVER_INVENT)
def cite_rule(what="item"):
    return f"After every {what}, cite the line ID in square brackets, for example [L0004]."


def cannot_do(unsupported, where=""):
    return (f" The customer also asked you to: {'; '.join(unsupported)}. You cannot do that. "
            f"Say so plainly{where} and never claim you did it.")


REPORT_TASK = (" Task: write a draft report with the sections Summary, Decisions, Action items, Uncertain points. "
               + cite_rule("decision and action item") + UNCERTAIN + SAVE)


def report_task(sections, cite=True):
    if cite and (not sections or list(sections) == DEFAULT_SECTIONS):
        return REPORT_TASK
    sections = list(sections or DEFAULT_SECTIONS)
    text = f" Task: write a draft report with only these sections: {', '.join(sections)}. Do not add other sections."
    text += (" " + cite_rule("decision and action item")) if cite else NO_IDS
    if "Uncertain points" in sections:
        text += UNCERTAIN
    return text + SAVE


def build_system(task, unsupported, skill_text=None, sections=None, cite=True, legend=""):
    text = BASE_SYSTEM + (report_task(sections, cite) if task == "draft_report" else QUESTION_TASK)
    text += legend
    if skill_text:
        text += "\n\nSkill instructions:\n" + skill_text
    if unsupported:
        text += cannot_do(unsupported, " in your final answer")
    return text
