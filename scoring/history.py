import json
import re
from datetime import datetime
from pathlib import Path

from config import TRACE_DIR
from meeting.passages import load_passage
from report.sections import report_text, section_counts
from scoring.scores import auto_checks, auto_numbers, score_text


MAX_RUNS = 200

_seen_runs = {}

RUN_NAME = re.compile(r"run_(\d{8}-\d{6})(?:-(\d+))?\.json")


def save_trace(record):
    TRACE_DIR.mkdir(exist_ok=True)
    now = datetime.now()
    for attempt in range(100):
        path = TRACE_DIR / f"run_{now:%Y%m%d-%H%M%S}{'' if attempt == 0 else f'-{attempt}'}.json"
        try:
            with open(path, "x", encoding="utf-8") as f:
                json.dump(record, f, ensure_ascii=False, indent=1)
            return path
        except FileExistsError:
            continue
    raise OSError(f"could not find a free trace file name in {TRACE_DIR}")


def settings_text(settings):
    if not isinstance(settings, dict) or not settings:
        return ""
    parts = ["cites" if settings.get("cite_lines", True) else "no cites"]
    action = settings.get("action_pass")
    if settings.get("search_only"):
        parts.append("search only")
    elif settings.get("max_steps"):
        parts.append("model steps")
    else:
        parts.append("tail pass" if action == "tail" else "line pass" if action else "no action pass")
    parts.append("names" if settings.get("names_in_lines") else "letters")
    if settings.get("gap_pass"):
        parts.append("coverage pass")
    if settings.get("force_windows"):
        parts.append("parts")
    if settings.get("model_saves"):
        parts.append("model saves")
    if settings.get("section_rules"):
        parts.append("uncertain rule")
    if settings.get("fill_gaps"):
        parts.append("gap fill + check" if settings.get("fill_check") else "gap fill")
    return " · ".join(parts)


def _when(record, path):
    started = record.get("started")
    if isinstance(started, str):
        try:
            return datetime.fromisoformat(started)
        except ValueError:
            pass
    try:
        return datetime.strptime(path.stem, "run_%Y%m%d-%H%M%S")
    except ValueError:
        return datetime.fromtimestamp(path.stat().st_mtime)


def summarize_run(path, record):
    stages = record["stages"]
    gathering = stages["information_gathering"]
    task = stages["triage"]["task"]
    text, _ = report_text(record)
    settings = record.get("settings")
    timing = stages.get("timing_seconds") or {}
    row = {
        "file": path.name,
        "when": _when(record, path),
        "passage": str(record["passage_id"]),
        "task": task,
        "mode": str(gathering.get("mode", "")),
        "seconds": timing.get("total"),
        "counts": section_counts(text) if task == "draft_report" else {},
        "prompt": str(record.get("prompt_id") or ""),
        "settings": settings if isinstance(settings, dict) else {},
        "model": str(record.get("model") or ""),
    }
    return row, text, (gathering.get("speakers") or {}).get("list") or {}


def _newest_first(path):
    found = RUN_NAME.fullmatch(path.name)
    return (found.group(1), int(found.group(2) or 0)) if found else (path.stem, 0)


def read_run(name, trace_dir=None):
    if not RUN_NAME.fullmatch(str(name)):
        return None
    try:
        record = json.loads((Path(trace_dir or TRACE_DIR) / name).read_text(encoding="utf-8"))
        summarize_run(Path(name), record)
        return record
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def list_runs(trace_dir=None, directory=None, limit=MAX_RUNS):
    rows, unreadable, memo, lines = [], 0, {}, {}
    for path in sorted(Path(trace_dir or TRACE_DIR).glob("run_*.json"), key=_newest_first, reverse=True):
        if len(rows) >= limit:
            break
        try:
            info = path.stat()
        except OSError:
            unreadable += 1
            continue
        key = (info.st_mtime_ns, info.st_size)
        cached = _seen_runs.get(path)
        if cached is None or cached[0] != key:
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                cached = (key, *summarize_run(path, record))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                cached = (key, None, "", {})
            _seen_runs[path] = cached
        _, row, text, speakers = cached
        if row is None:
            unreadable += 1
            continue
        row = dict(row)
        if "auto" not in row:
            row["auto"] = None
            if row["task"] == "draft_report":
                if row["passage"] not in lines:
                    try:
                        lines[row["passage"]] = load_passage(row["passage"])["utterances"]
                    except (OSError, ValueError, KeyError, TypeError):
                        lines[row["passage"]] = []
                row["auto"] = auto_numbers(auto_checks(text, lines[row["passage"]], speakers))
            _seen_runs[path] = (cached[0], row, text, speakers)
        row["known"] = score_text(row["passage"], text, speakers, directory, memo) if row["task"] == "draft_report" else None
        rows.append(row)
    return rows, unreadable
