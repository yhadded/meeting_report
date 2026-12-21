# Meeting Notes Helper

A local assistant for meeting transcripts. It runs on your own machine with Ollama (`qwen2.5:7b`), so no transcript leaves it.
It is an agent: the model is told only how long the meeting is, and it asks for the lines, searches and dates it needs with tools. It writes the minutes of a meeting on the Word template of the college (header, attendees, topics, actions, closing). The minutes are editable on the page and download as `.docx`.

## Run

```powershell
pip install -r requirements.txt
ollama pull qwen2.5:7b      # once; the Ollama app must be running
streamlit run main.py
```

In the app, upload the transcript (`.txt` or `.docx`, one line per turn like `Rose: Let's start.`, or `L0001 [A 49.7-54.0] Let's start.`) and, if you have it, the calendar invite (`.ics`). Nothing is saved on disk: upload the transcript again after a page refresh.
`data\minutes_logo.png` is the college logo (`data\` is not in git).

## The two workflows

Choose a method in the sidebar. Both methods produce the same editable Word minutes template, but they gather information differently.

### Agent with tools (recommended)

This is the combined agent + writer workflow:

```text
Transcript + meeting details
          |
          v
Agent investigates with tools
  - reads the transcript in order
  - searches for relevant topics and names
  - scans for action/commitment candidates
  - scans for possible decision candidates
  - resolves relative dates when the meeting date is known
          |
          v
Evidence and date notes
          |
          v
Shared minutes writer
  - writes opening, discussion, actions and closing
  - cites transcript line IDs for each bullet
          |
          v
Evidence checks, merged minutes and editable Word page
```

The agent does not write a separate set of minutes. It gathers evidence first, then the minutes writer creates the document from the evidence the agent collected.

The tools are defined in `tools/toolbox.py`:

- `get_meeting_info`: meeting date, time, place, chair, attendees and transcript size.
- `read_lines(start, end)`: read transcript lines in order.
- `search_transcript(query)`: retrieve lines containing relevant words.
- `find_commitments(start, end)`: scan for lines that may contain assigned or accepted tasks.
- `find_decisions(start, end)`: scan for possible decisions, such as agreements, approvals, rejections, selections or postponements. These are candidates; the agent must inspect context and must not report a suggestion as an agreed decision.
- `resolve_date(phrase)`: resolve a date phrase such as "next Friday" relative to the meeting date.

The agent loop (`model/agent.py`) validates tool requests and returns tool results to the model until it is ready. Long meetings are handled in parts. The writer then uses the evidence gathered for that part. The shared cleaner checks that bullets cite lines that were shown to the writer and applies the project's wording, attribution and action checks.

The "Agent activity · tool calls and evidence trail" expander below the generated minutes makes the investigation visible: it lists the tools called, their arguments, what they returned, and timing/token information when available.

### Chatbot baseline (for comparison)

The baseline skips the investigation/tool-use stage. It places the transcript directly in the writing prompt and asks the model to write the minutes. It uses the same minutes-writing format and downstream cleaning/merging checks, so the main comparison is how the evidence is gathered.

## Folders

| Folder / file | What is in it |
|---|---|
| `main.py`, `config.py` | Entry point. `config.py` holds the model name, context size, paths and the list of departments, labs and committees (`UNITS`). |
| `model/llm.py` | The Ollama call (also streamed). |
| `model/agent.py` | The agent loop: model call with tools, run the tool calls, send the results back, repeat. |
| `model/prompts.py` | What the model is asked: the agent's instructions, the minutes instructions and answer format, the action-item pass (baseline). |
| `tools/toolbox.py` | The tools the model can call: schemas, argument checks, the functions. |
| `tools/transcript.py` | The transcript: lines, speakers, reading an uploaded `.txt` or `.docx`. |
| `tools/people.py` | The calendar invite, who attended, and the people for the "Minutes recorded by" list. |
| `tools/text.py` | Checks on the text the model writes: duplicates, dates, report sections, owners. |
| `tools/faculty.json` | The people of the college (Computer Science, Computer and Information Engineering, Mathematics), from the KU faculty directory and the department pages. `tools/scrape_faculty.py` reads only the department pages and replaces this file, so check its `--show` output before using it. |
| `minutes/agent.py` | Sets up one agent run for one part of a meeting. |
| `minutes/build.py` | Writes the minutes: the agent way and the chatbot way, the checks on what the model wrote, the action-item pass (baseline). |
| `minutes/document.py` | The minutes as a document: template, edits, live preview, Word file. |
| `ui/dashboard.py` | The app: the sidebar steps and the page. |
| `ui/minutes_page.py` | The minutes page: the editable Word page, the live view, the download. |
| `ui/theme.py` | Look of the app: stylesheet, icons, top bar, cards. |
| `ui/page_assets/` | The editable Word page (`index.html`, `page.css`, `page.js`). |

## Adding a department, lab or committee

Add a line to `UNITS` in `config.py` (`name`, `title`, `chair_role`). It then shows in the sidebar list. "Other…" lets the user type any title.
