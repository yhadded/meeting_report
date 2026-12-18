# Meeting Notes Helper

A local assistant for meeting transcripts. It runs on your own machine with Ollama (`qwen2.5:7b`), so no transcript leaves it.
Two outputs:

- **Meeting minutes**: the Word template of the college (header, attendees, topics, actions, closing), editable on the page and downloadable as `.docx`.
- **Search**: ask a question about the meeting, or ask for a draft report.

## Run

```powershell
pip install -r requirements.txt
ollama pull qwen2.5:7b      # once; the Ollama app must be running
streamlit run main.py
```

Put transcripts in `data\passages\` (AMI Meeting Corpus files named `*_full.json`). Transcripts uploaded in the app (`.txt` or `.docx`) are saved there too.
`data\` and `outputs\` are not in git.

## Folders

| Folder | What is in it |
|---|---|
| `main.py`, `config.py` | Entry point; model name, context size, folders |
| `ui/` | The Streamlit app: `dashboard.py` (sidebar and flow), `minutes_*` (minutes page), `search_view.py` (Search page), `word_page.py` + `page_assets/` (the editable Word page), `theme.py` |
| `minutes/` | The minutes feature: `build.py` (model call and checks), `template.py` (header and footer defaults), `units.json` (department, lab or committee choices), `docx_export.py`, `action_items.py`, `windows.py`, `similarity.py` |
| `search/` | The Search feature: `run.py` (the loop), `triage.py`, `prompts.py`, `tools.py`, `word_export.py` |
| `meeting/` | The meeting itself: `passages.py` (transcripts), `speakers.py`, `upload.py` (txt/docx), `attendance.py` (calendar invite), `faculty.py` + `faculty.json` (people for the "Minutes recorded by" list) |
| `core/` | Shared by both features: `llm.py` (the Ollama call), `sections.py` and `owners.py` (reading the report text) |
| `scripts/` | `scrape_faculty.py`: rebuilds `meeting/faculty.json` from the KU department pages. Run by hand: `python scripts/scrape_faculty.py --show` first. |

## Adding a department, lab or committee

Add an entry to `minutes/units.json` (`name`, `title`, `chair_role`). It then shows in the sidebar list. "Other…" lets the user type any title.
