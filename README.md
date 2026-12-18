# Meeting Notes Helper

A local assistant for meeting transcripts. It runs on your own machine with Ollama (`qwen2.5:7b`), so no transcript leaves it.
It writes the minutes of a meeting on the Word template of the college (header, attendees, topics, actions, closing). The minutes are editable on the page and download as `.docx`.

## Run

```powershell
pip install -r requirements.txt
ollama pull qwen2.5:7b      # once; the Ollama app must be running
streamlit run main.py
```

Put transcripts in `data\passages\` (AMI Meeting Corpus files named `*_full.json`). Transcripts uploaded in the app (`.txt` or `.docx`) are saved there too.
`data\` is not in git.

## Files

| File | What is in it |
|---|---|
| `main.py`, `config.py` | Entry point. `config.py` holds the model name, context size, folders and the list of departments, labs and committees (`UNITS`). |
| `meeting.py` | The meeting itself: transcripts, speakers, uploads (txt/docx), the calendar invite, and the people for the "Minutes recorded by" list. |
| `model.py` | The Ollama call, and reading the sections and owners of the action items the model writes. |
| `minutes/build.py` | Meeting minutes: the model call, the checks on what it wrote, the action-item pass. |
| `minutes/document.py` | Meeting minutes as a document: template, edits, live preview, Word file. |
| `ui/dashboard.py` | The app: the sidebar steps and the page. |
| `ui/minutes_page.py` | The minutes page: the editable Word page, the live view, the download. |
| `ui/theme.py` | Look of the app: stylesheet, icons, top bar, cards. |
| `ui/page_assets/` | The editable Word page (`index.html`, `page.css`, `page.js`). |
| `faculty.json` | The people of the college (Computer Science, Computer and Information Engineering, Mathematics), from the KU faculty directory and the department pages. `scripts/scrape_faculty.py` reads only the department pages and replaces this file, so check its `--show` output before using it. |

## Adding a department, lab or committee

Add a line to `UNITS` in `config.py` (`name`, `title`, `chair_role`). It then shows in the sidebar list. "Other…" lets the user type any title.
