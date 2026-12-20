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

## How the agent works

An agent here is a program that uses a language model to decide what information it needs, asks for tools, gets their results, and produces an outcome. A tool is a function of this program: the model can ask for a call, the program checks the request and runs the function.

1. The prompt holds only the number of lines of the transcript and who spoke. It does not hold the transcript.
2. The model asks for tool calls. The tools (`tools/toolbox.py`):
   `get_meeting_info` (date, time, place, attendees, size of the transcript), `read_lines(start, end)`, `search_transcript(query)`, `find_commitments(start, end)` (lines where somebody takes on or is given a task) and `resolve_date(phrase)` ("next Friday" counted from the date of the meeting).
3. The loop (`model/agent.py`) sends the tools to Ollama (`tools=`), checks every call the model asks for (unknown tool, missing or wrong argument, lines that do not exist, too many lines: the model gets an error message and can try again), runs it, and sends the result back as a `tool` message. It calls the model again until the model stops asking for tools and says READY. If it says READY before it has read the whole meeting, it is sent back once. A step limit and a check for repeated calls stop a model that goes round in circles: once every line is read and the task lines were looked for, a tool call can only repeat what the model has, so the loop ends after 2 replies that bring nothing new (3 before that). Each reply in the loop is capped at 300 tokens (a tool call is about 30), so a model that writes prose instead of calling a tool cannot run for minutes. "What the agent did" shows how long each model call took and how many tokens it wrote.
4. The minutes are then written in one structured call from the lines the model was given (`minutes/build.py`). A bullet can only cite a line the agent read, and the same checks as before apply (words near the cited lines, who led a topic, who owns a task, a bullet that starts with a person whose name is nowhere in the meeting is dropped, and when the cited lines are one person saying "I'll ..." and the bullet names somebody else, the owner is corrected). The agent can only look up a date phrase that was said in the meeting. A meeting too long for the context is read in parts, one agent run for each part.
5. "What the agent did" under the minutes lists every tool call and its result.

**Method: Chatbot baseline.** The sidebar can switch to the baseline: the whole transcript is pasted into the prompt and the model answers directly (then the checks, and the last lines are read again for tasks). Use it to compare with the agent.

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
