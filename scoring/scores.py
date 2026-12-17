from meeting.passages import LINE_ID, load_passage
from report.sections import report_text
from scoring.checklist import check_known_points, load_checklist
from scoring.coverage import part_coverage
from scoring.new_words import new_words


def score_text(passage, text, speakers=None, directory=None, memo=None):
    memo = {} if memo is None else memo
    if passage not in memo:
        checklist, ids = None, set()
        try:
            checklist = load_checklist(passage, directory)
            if checklist and checklist["points"]:
                ids = {u["line_id"] for u in load_passage(passage)["utterances"]}
        except (OSError, ValueError, KeyError, TypeError):
            checklist = None
        memo[passage] = (checklist, ids)
    checklist, ids = memo[passage]
    if not checklist or not checklist["points"] or not ids:
        return None
    result = check_known_points(text, checklist, ids, speakers)
    return result if result["points"] else None


def score_record(record, directory=None):
    try:
        if record["stages"]["triage"]["task"] != "draft_report":
            return None
        speakers = record["stages"]["information_gathering"].get("speakers", {}).get("list") or {}
        return score_text(str(record["passage_id"]), report_text(record)[0], speakers, directory)
    except (KeyError, TypeError, AttributeError):
        return None


def ratio_text(done, total):
    return f"{done}/{total}" if total else "-"


def auto_checks(report, utterances, speakers=None):
    if not utterances or not (report or "").strip():
        return None
    return {
        "parts": part_coverage(utterances, report, set(LINE_ID.findall(report))),
        "new": new_words(report, utterances, speakers),
    }


def auto_numbers(checks):
    if not checks:
        return None
    return {"parts": (checks["parts"]["covered"], checks["parts"]["tested"]),
            "new": len(checks["new"]["names"]) + len(checks["new"]["numbers"])}
