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

## Workflow

The app uses one workflow: **Agent with tools**. There is no direct-transcript chatbot mode.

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

The agent gathers evidence; it does not create a separate document. The shared minutes writer creates the editable Word minutes from the evidence collected by the agent.

The tools are defined in `tools/toolbox.py`:

- `get_meeting_info`: meeting date, time, place, chair, attendees and transcript size.
- `read_lines(start, end)`: read transcript lines in order.
- `search_transcript(query)`: retrieve lines containing relevant words.
- `find_commitments(start, end)`: scan for lines that may contain assigned or accepted tasks.
- `find_decisions(start, end)`: scan for possible decisions, such as agreements, approvals, rejections, selections or postponements. These are candidates; the agent must inspect context and must not report a suggestion as an agreed decision.
- `resolve_date(phrase)`: resolve a date phrase such as "next Friday" relative to the meeting date.

The agent loop (`model/agent.py`) validates tool requests and returns tool results to the model until it is ready. Long meetings are handled in parts. The action items are written in their own model call, from the lines the agent found tasks in. The shared cleaner checks that bullets cite lines shown to the writer and applies the project's wording, attribution and action checks.

The **Agent activity · tool calls and evidence trail** expander below the generated minutes makes the investigation visible: it lists the tools called, their arguments, what they returned, and timing/token information when available.

## Folders

| Folder / file | What is in it |
|---|---|
| `main.py`, `config.py` | Entry point. `config.py` holds the model name, context size, paths and the list of departments, labs and committees (`UNITS`). |
| `evaluate.py` | Scores the minutes against your own notes, next to a plain chatbot. Not used by the app. |
| `model/llm.py` | The Ollama call (also streamed). |
| `model/agent.py` | The agent: model call with tools, run the tool calls, send the results back, repeat, for one part of a meeting. |
| `model/prompts.py` | What the model is asked: the agent's instructions, the minutes instructions and answer format. |
| `tools/toolbox.py` | The tools the model can call: schemas, argument checks, the functions. |
| `tools/transcript.py` | The transcript: lines, speakers, reading an uploaded `.txt` or `.docx`. |
| `tools/people.py` | The calendar invite, who attended, and the people for the "Minutes recorded by" list. |
| `tools/text.py` | Checks on generated text: evidence matching, duplicate bullets, decision/action cues, dates and owners. |
| `tools/faculty.json` | The people of the college (Computer Science, Computer and Information Engineering, Mathematics), from the KU faculty directory and the department pages. `tools/scrape_faculty.py` reads only the department pages and replaces this file, so check its `--show` output before using it. |
| `minutes/build.py` | Investigates with the agent, writes minutes from evidence, and checks the generated content. |
| `minutes/document.py` | The minutes as a document: template, edits, live preview, Word file. |
| `ui/dashboard.py` | The app: the sidebar steps and the page. |
| `ui/minutes_page.py` | The minutes page: the editable Word page, the live view, the download. |
| `ui/theme.py` | Look of the app: stylesheet, icons, top bar, cards. |
| `ui/page_assets/` | The editable Word page (`index.html`, `page.css`, `page.js`). |

## Scoring the agent

Read a meeting yourself and write what you found in a text file, one item per line with its transcript line(s):

```
action 47: Lena adds the deadlines to the calendar
decision 120-123: the remote will have no screen
```

Then run `python evaluate.py meeting.txt notes.txt`. It runs the agent and, only for comparison, a chatbot given the whole transcript, and prints what each found, missed and added. It matches by cited lines, so read the printed pairs to see that they say the same thing.

## Adding a department, lab or committee

Add a line to `UNITS` in `config.py` (`name`, `title`, `chair_role`). It then shows in the sidebar list. "Other…" lets the user type any title.
