import json
import sys
import tempfile
from pathlib import Path

import tools as tools_module
from tools import MeetingTools, load_passage

PASSAGE_ID = sys.argv[1] if len(sys.argv) > 1 else "ES2008a_L0001-L0120"


def show(title, result):
    print(f"\n--- {title}")
    print(json.dumps(result, ensure_ascii=False, indent=1)[:700])


passage = load_passage(PASSAGE_ID)
by_id = {u["line_id"]: u for u in passage["utterances"]}
print(f"passage {PASSAGE_ID}: {len(by_id)} utterances")

with tempfile.TemporaryDirectory() as tmp:
    out_dir = Path(tmp) / "outputs"

    tools = MeetingTools(PASSAGE_ID, output_dir=out_dir)
    result = tools.search_transcript("remote control")
    show("search that should find lines", result)
    assert result["ok"] and result["n_results"] >= 1
    for hit in result["results"]:
        assert by_id[hit["line_id"]]["text"] == hit["text"], "returned text differs from the passage"

    result = tools.search_transcript("xylophone zeppelin")
    show("search with no matches", result)
    assert result["ok"] and result["n_results"] == 0 and "No lines matched" in result["message"]

    for label, query in [("empty query", ""), ("only common words", "the and of"), ("too long", "word " * 100)]:
        result = tools.search_transcript(query)
        show(f"bad query: {label}", result)
        assert not result["ok"]

    result = tools.save_draft_report("## Summary\nTest draft, cites L0002.")
    show("save a draft", result)
    saved = Path(result["path"])
    assert result["ok"] and saved.exists() and saved.parent == out_dir
    text = saved.read_text(encoding="utf-8")
    assert "Test draft, cites L0002." in text and PASSAGE_ID in text

    for label, report in [("empty report", "   "), ("report too long", "x" * 20001)]:
        result = tools.save_draft_report(report)
        show(f"bad save: {label}", result)
        assert not result["ok"]

    try:
        import docx
        docx_installed = True
    except ImportError:
        docx_installed = False
    result = tools.save_draft_report("### Summary\nTest **draft**, cites L0002.\n- item one [L0003]\n1. numbered", "docx")
    show("save a Word draft", result)
    if docx_installed:
        assert result["ok"] and result["format"] == "docx"
        docx_path = Path(result["path"])
        assert docx_path.suffix == ".docx" and docx_path.exists() and docx_path.parent == out_dir
        document = docx.Document(str(docx_path))
        texts = [p.text for p in document.paragraphs]
        styles = [p.style.name for p in document.paragraphs]
        assert "Summary" in texts and "item one [L0003]" in texts and "numbered" in texts
        assert any("Test draft, cites L0002." in t for t in texts) and PASSAGE_ID in "\n".join(texts)
        assert "List Bullet" in styles and "List Number" in styles
    else:
        assert not result["ok"] and "python-docx" in result["error"]
        print("    python-docx is not installed here: the Word file content was not read back")

    result = tools.call("save_draft_report", {"report": "x", "format": "pdf"})
    show("bad save: unknown format", result)
    assert not result["ok"] and "must be one of" in result["error"]

    old_skills = tools_module.SKILLS_DIR
    tools_module.SKILLS_DIR = Path(tmp) / "no_skills"
    result = tools.save_draft_report("draft", "docx")
    tools_module.SKILLS_DIR = old_skills
    show("Word save when the skill folder is missing", result)
    assert not result["ok"] and "skill is missing" in result["error"]

    blocked = Path(tmp) / "not_a_folder"
    blocked.write_text("a file, not a folder", encoding="utf-8")
    result = MeetingTools(PASSAGE_ID, output_dir=blocked).save_draft_report("draft")
    show("save when the output folder cannot be created", result)
    assert not result["ok"] and "could not save" in result["error"]
    result = MeetingTools(PASSAGE_ID, output_dir=blocked).save_draft_report("draft", "docx")
    show("Word save when the output folder cannot be created", result)
    assert not result["ok"] and "could not save" in result["error"]

    tools = MeetingTools(PASSAGE_ID, output_dir=out_dir)
    bad_calls = [
        ("unknown tool", "send_email", {"to": "boss@example.com", "body": "report"}),
        ("missing argument", "search_transcript", {}),
        ("extra argument", "search_transcript", {"query": "budget", "path": "../../secret.txt"}),
        ("wrong type", "search_transcript", {"query": 5}),
        ("arguments not an object", "search_transcript", ["budget"]),
        ("arguments as broken JSON text", "search_transcript", "{not json"),
    ]
    for label, name, arguments in bad_calls:
        result = tools.call(name, arguments)
        show(f"rejected call: {label}", result)
        assert not result["ok"]

    tools = MeetingTools(PASSAGE_ID, output_dir=out_dir)
    first = tools.search_transcript("remote control")
    again = tools.search_transcript("control remote")
    show("same search twice (second is refused)", again)
    assert first["ok"] and not again["ok"] and "already ran" in again["error"]

    result = MeetingTools(PASSAGE_ID, output_dir=out_dir).call("search_transcript", '{"query": "remote"}')
    show("arguments given as JSON text (accepted)", result)
    assert result["ok"]

    tools = MeetingTools(PASSAGE_ID, output_dir=out_dir, max_calls=5)
    words = ["remote", "control", "project", "design", "meeting", "button", "battery"]
    results = [tools.call("search_transcript", {"query": word}) for word in words]
    print("\n--- call budget: ok flags of 7 calls ->", [r["ok"] for r in results])
    print("    error on call 6:", results[5]["error"])
    assert [r["ok"] for r in results] == [True] * 5 + [False] * 2
    assert len(tools.trace) == 7 and tools.trace[5]["tool"] == "search_transcript"

# a converted whole meeting (convert_ami.py) has no "passage_id" key; the requested ID must be used
with tempfile.TemporaryDirectory() as tmp:
    fake_dir = Path(tmp) / "passages"
    fake_dir.mkdir()
    utterances = passage["utterances"][:5]
    (fake_dir / "ES0000x_full.json").write_text(
        json.dumps({"meeting_id": "ES0000x", "utterances": utterances}), encoding="utf-8")
    real_dir = tools_module.PASSAGES_DIR
    tools_module.PASSAGES_DIR = fake_dir
    try:
        full = MeetingTools("ES0000x_full", output_dir=Path(tmp) / "outputs")
    finally:
        tools_module.PASSAGES_DIR = real_dir
    print("\n--- passage file without passage_id uses the requested ID:", full.passage_id)
    assert full.passage_id == "ES0000x_full" and len(full.utterances) == 5

try:
    MeetingTools("../secrets")
    raise AssertionError("path traversal was not rejected")
except ValueError as exc:
    print("\n--- passage id with path characters rejected:", exc)

print("\nALL TOOL TESTS PASSED")