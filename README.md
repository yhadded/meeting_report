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
Agent reads the transcript with its tool (read_lines)
          |
          v
Program finds task lines, decision candidates and dates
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

The model has one tool, defined in `tools/toolbox.py`:

- `read_lines(start, end)`: read transcript lines in order.

The program does the rest itself: it gives the model the meeting information at the start, and after the reading it finds the lines that may hold tasks or decisions and works out the date phrases from the meeting date.

The agent loop (`model/agent.py`) validates tool requests and returns tool results to the model until it is ready. Long meetings are handled in parts. The shared cleaner checks that bullets cite lines shown to the writer and applies the project's wording, attribution and action checks.

The **Agent activity · tool calls and evidence trail** expander below the generated minutes makes the investigation visible: it lists the tools called, their arguments, what they returned, and timing/token information when available.

## Folders

| Folder / file | What is in it |
|---|---|
| `main.py`, `config.py` | Entry point. `config.py` holds the model name, context size, paths and the list of departments, labs and committees (`UNITS`). |
| `evaluate.py` | Scores the minutes against your own notes, next to a plain chatbot. Not used by the app. |
| `model/llm.py` | The Ollama call (also streamed). |
| `model/agent.py` | The agent: model call with tools, run the tool calls, send the results back, repeat, for one part of a meeting. |
| `model/prompts.py` | What the model is asked: the agent's instructions, the minutes instructions and answer format. |
| `tools/toolbox.py` | The model's tool (`read_lines`), its argument checks, and what the program finds after the reading. |
| `meeting/transcript.py` | The transcript: lines, speakers, reading an uploaded `.txt` or `.docx`. |
| `meeting/invite.py` | Reading the calendar invite (`.ics`). |
| `meeting/people.py` | Who attended, and the people for the "Minutes recorded by" list. |
| `meeting/dates.py` | Dates and times: written, said ("next Friday", "twelve thirteen") and worked out. |
| `meeting/numbers.py` | Numbers said in words, written as digits. |
| `meeting/text.py` | Comparing words: duplicates, the lines that sound like a task or a decision, owners. |
| `meeting/faculty.json` | The people of the college (Computer Science, Computer and Information Engineering, Mathematics), from the KU faculty directory and the department pages. `scripts/scrape_faculty.py` reads only the department pages and replaces this file, so check its `--show` output before using it. |
| `minutes/build.py` | Makes the minutes: splits a long meeting into parts, runs the agent, then the writer and the checks. |
| `minutes/writer.py` | The model call that writes the minutes. |
| `minutes/cleaner.py` | The checks on what the model wrote, and merging the parts of a long meeting. |
| `minutes/template.py` | Fixed titles, the header and the departments. |
| `minutes/word.py` | The Word file. |
| `minutes/editing.py` | The edits made on the preview page. |
| `minutes/live.py` | The minutes filling in while the model writes. |
| `ui/dashboard.py` | The app: the sidebar steps and the page. |
| `ui/minutes_page.py` | The "Meeting minutes" page: header from the invite, the run, what it shows. |
| `ui/editor.py` | The editable Word page and the download. |
| `ui/preview.py` | The live view, drawn as HTML. |
| `ui/activity.py` | The agent activity list under the minutes. |
| `ui/theme.py` | Look of the app: stylesheet, icons, top bar, cards. |
| `ui/page_assets/` | Files of the editable Word page (`index.html`, `page.css`, `page.js`). |

## Scoring the agent

Read a meeting yourself and write what you found in a text file, one item per line with its transcript line(s):

```
action 47: Lena adds the deadlines to the calendar
decision 120-123: the remote will have no screen
```

Then run `python evaluate.py meeting.txt notes.txt`. It runs the agent and, only for comparison, a chatbot given the whole transcript, and prints what each found, missed and added. It matches by cited lines, so read the printed pairs to see that they say the same thing.

## Adding a department, lab or committee

Add a line to `UNITS` in `config.py` (`name`, `title`, `chair_role`). It then shows in the sidebar list. "Other…" lets the user type any title.
