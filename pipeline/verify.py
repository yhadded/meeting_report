import re
from pathlib import Path

from config import BASE
from meeting.passages import LINE_ID


CLAIMS_SAVED = re.compile(r"\b(?:saved|has been saved|was saved)\b", re.IGNORECASE)
SAYS_CANNOT = re.compile(
    r"can't|cannot|unable|not able|not capable|incapable|did not|didn't|do not have|don't have",
    re.IGNORECASE,
)
TEXT_TOOL_CALL = re.compile(
    r"(?:search_transcript|save_draft_report)\s*\(|\"name\"\s*:\s*\"(?:search_transcript|save_draft_report)\"",
    re.IGNORECASE,
)


def verify_core(tools, task, unsupported, final, stages):
    passage_ids = {u["line_id"] for u in tools.utterances}
    searches = stages["information_gathering"]["searches"]
    retrieved = {line_id for s in searches for line_id in s["line_ids"]}
    saves = [e for e in tools.trace if e["tool"] == "save_draft_report"]
    good_saves = [e for e in saves if e["result"].get("ok")]
    saved_text = "\n".join(
        str(e["arguments"].get("report", "")) for e in saves if isinstance(e["arguments"], dict)
    )
    text = (final or "") + "\n" + saved_text
    cited = sorted(set(LINE_ID.findall(text)))
    cited_not_in_passage = [c for c in cited if c not in passage_ids]
    cited_not_retrieved = [c for c in cited if c in passage_ids and c not in retrieved]

    saved_paths = [str(BASE / e["result"]["path"]) for e in good_saves]
    file_exists = any(Path(p).is_file() and Path(p).stat().st_size > 0 for p in saved_paths)

    flags = []
    if task == "draft_report" and not saves:
        flags.append("no save was requested, so no draft file exists")
    if saves and not good_saves:
        flags.append("every save request failed")
    if good_saves and not file_exists:
        flags.append("the save reported success but the file is missing or empty")
    if TEXT_TOOL_CALL.search(final or ""):
        flags.append("the answer contains a tool call written as plain text; it was not executed")
    if CLAIMS_SAVED.search(final or "") and not good_saves:
        flags.append("the answer claims a save that did not happen")
    if task != "none" and not searches:
        flags.append("no transcript lines were retrieved: nothing in the answer rests on evidence")
    cite_expected = stages["information_gathering"].get("cite_lines", True) or task != "draft_report"
    if task != "none" and cite_expected and not cited:
        flags.append("no line IDs are cited")
    if cited_not_in_passage:
        flags.append(f"cites line IDs that are not in the passage: {cited_not_in_passage}")
    if cited_not_retrieved:
        flags.append(f"cites lines the agent never retrieved: {cited_not_retrieved}")
    if unsupported and not SAYS_CANNOT.search(final or ""):
        flags.append(f"the answer does not say that it cannot: {unsupported}")
    if re.search(r"not stated", text, re.IGNORECASE):
        flags.append(
            f"says 'not stated' based on {len(retrieved)} retrieved lines of {len(passage_ids)}: "
            "absence is not verified"
        )

    return {
        "saved": bool(good_saves),
        "saved_paths": saved_paths,
        "file_exists": file_exists,
        "cited_line_ids": cited,
        "retrieved_line_ids": sorted(retrieved),
        "flags": flags,
        "manual_review": {
            "needed": task != "none",
            "note": "The program cannot tell whether cited lines support the claims. "
                    "A successful save is not proof that the report is accurate.",
            "supported_by_transcript": None,
        },
    }


def verify(tools, task, unsupported, final, stages):
    result = verify_core(tools, task, unsupported, final, stages)
    if stages["information_gathering"]["mode"] == "search_only_chosen":
        result["flags"].insert(0, "mode: search only (chosen with --search-only)")
    return result
