# Meeting Notes Helper

A local assistant for meeting transcripts. It runs on your own machine with Ollama (`qwen2.5:7b`), so no transcript leaves it.
It writes the minutes of a meeting on the Word template of the college (header, attendees, topics, actions, closing). The minutes are editable on the page and download as `.docx`.

## Run

```powershell
pip install -r requirements.txt
ollama pull qwen2.5:7b      # once; the Ollama app must be running
streamlit run main.py
```

In the app, upload the transcript (`.txt` or `.docx`, one line per turn like `Rose: Let's start.`) and, if you have it, the calendar invite (`.ics`). Nothing is saved on disk: upload the transcript again after a page refresh.
`data\minutes_logo.png` is the college logo (`data\` is not in git).

## Folders

| Folder / file | What is in it |
|---|---|
| `main.py`, `config.py` | Entry point. `config.py` holds the model name, context size, paths and the list of departments, labs and committees (`UNITS`). |
| `model/llm.py` | The Ollama call (also streamed). |
| `model/prompts.py` | What the model is asked: the instructions and the answer format of the minutes call and the action-item pass. |
| `tools/transcript.py` | The transcript: lines, speakers, reading an uploaded `.txt` or `.docx`. |
| `tools/people.py` | The calendar invite, who attended, and the people for the "Minutes recorded by" list. |
| `tools/text.py` | Checks on the text the model writes: duplicates, dates, report sections, owners. |
| `tools/faculty.json` | The people of the college (Computer Science, Computer and Information Engineering, Mathematics), from the KU faculty directory and the department pages. `tools/scrape_faculty.py` reads only the department pages and replaces this file, so check its `--show` output before using it. |
| `minutes/build.py` | Writes the minutes: reads the meeting, checks what the model wrote, the action-item pass. |
| `minutes/document.py` | The minutes as a document: template, edits, live preview, Word file. |
| `ui/dashboard.py` | The app: the sidebar steps and the page. |
| `ui/minutes_page.py` | The minutes page: the editable Word page, the live view, the download. |
| `ui/theme.py` | Look of the app: stylesheet, icons, top bar, cards. |
| `ui/page_assets/` | The editable Word page (`index.html`, `page.css`, `page.js`). |

## Adding a department, lab or committee

Add a line to `UNITS` in `config.py` (`name`, `title`, `chair_role`). It then shows in the sidebar list. "Other…" lets the user type any title.
