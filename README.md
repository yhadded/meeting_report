# Meeting Notes Helper: workflow

The app turns a meeting transcript into minutes on the college's Word template. It runs on your own machine with Ollama (`qwen2.5:7b`), so the transcript does not leave it.

```text
Transcript (.txt / .docx) + calendar invite (.ics, optional)
        |
   1. Prepare            program: number the lines, read the invite
        |
   2. Start the agent    model gets meeting info, line count and one tool
        |
   3. Reading loop  <--  model asks read_lines, program checks and answers
        |
   4. Write              model: opening -> topics -> actions -> closing
        |
   5. Finish             program: digits, time, fallbacks
        |
   6. Review             you edit the page and download the .docx
```

## 1. Prepare the input (no model)

**Transcript.** One line per turn, either `Rose: Let's start.` or `L0001 [A 49.7-54.0] Let's start.` A line without a speaker is joined to the one before it. In a Word file, tables are read too. At least 3 turns and at most 26 speakers. Every turn gets a number (`L0001`, `L0002`, ...) and a speaker letter.

**Invite.** If there is one, the program takes the title, date, start and end time, location, organizer (used as chair) and invitees.

**Attendance.** The app suggests a status for each invitee: **excused** if they declined and did not speak, otherwise **present**, because someone can attend without saying anything. Present people are listed as attendees and excused people as apologies. Remove anyone who did not come on the page. Without an invite, every speaker is an attendee.

**Department.** The choice in the sidebar sets the title of the minutes and the chair's role.

## 2. The agent: how the model gets the transcript

### Who does what

| | The model (`qwen2.5:7b`) | The program (Python) |
|---|---|---|
| Can see | only the text it is sent | the whole transcript |
| Does | decides what to ask for, reads, writes the minutes | checks each request, copies the lines, sends them back |
| Never does | open a file or run code | choose lines for the model or judge what matters |

A model cannot open a file. It can only **ask**, in a fixed format, and the program answers. That request is a **tool call**, and a model that works this way, asking in a loop until it has what it needs, is the **agent**.

### What the model is sent first

`model/agent.py` sends:

- instructions: get the transcript with your tool, read all of it, never guess what a line says, reply `READY` when done;
- the meeting info: date, time, location, chair, attendees, apologies, speakers;
- the number of lines, for example "439 lines, numbered 1 to 439";
- the description of its one tool, `read_lines`, also in `model/agent.py`.

The transcript itself is **not** in this message.

| Tool | Arguments | Returns |
|---|---|---|
| `read_lines` | `start`, `end` (line numbers) | those lines with their speakers, at most 120 per call |

## 3. The reading loop, step by step

Example for a meeting of 439 lines:

```text
Model    ->  read_lines(start=1, end=120)
Program  ->  Lines 1 to 120:
             L0001 [A] Good morning everyone...
             ...
             You have read 120 of 439 lines.
Model    ->  read_lines(start=121, end=240)
Program  ->  Lines 121 to 240: ...
Model    ->  read_lines(start=241, end=360)
Program  ->  Lines 241 to 360: ...
Model    ->  read_lines(start=361, end=439)
Program  ->  Lines 361 to 439: ...
All lines read: the loop stops.
```

The model may also ask for several ranges in one reply.

On each request the program checks: does the tool exist, are `start` and `end` whole numbers, are those lines in the meeting? If not, it sends back an error in words, and the model can ask again correctly. A request for more than 120 lines gets the first 120. Lines already read are not sent twice. If the model writes the request as plain text instead of a tool call, it is still understood.

The loop ends when one of these happens:

- every line has been read;
- the model says it is done. If lines are missing, it is first sent back **once** with the list of them;
- three replies in a row bring nothing new;
- the maximum number of calls is reached (10, plus 2 for every 120 lines).

A reply in this stage is limited to 200 tokens, so it stays short and fast. If the model read nothing at all, the run stops with an error.

**How much the model really decides:** it chooses the ranges and when to stop. Because minutes need the whole meeting, the usual result is reading from start to end.

## 4. Writing the minutes, section by section

The reading loop only collected the lines. The writing is done by new model calls, in the order of the page. There is no separate naming or review call.

| Order | Call | The model gets | It writes |
|---|---|---|---|
| 1 | Opening | all the lines together | who is speaking, then the chair, the opening and the main topics |
| 2 | Discussion | about 120 lines per call | each sub-topic: main topic, title, lead, then its points and decisions |
| 3 | Actions and closing | all the lines together | each task with its owners, then the closing |

A meeting of 439 lines takes 1 opening call, 4 discussion calls and 1 actions call. Writing rules are in `model/prompts.py`: formal, third person, past tense, one point per bullet, one topic per presenter, nothing invented.

**Main topics and sub-topics.** The opening call reads the whole meeting and lists up to 6 main topics (the agenda items, when the chair announces them). Every topic a discussion block writes must be filed under one of that list (the answer format allows nothing else, apart from "Other Matters"), so a subject that comes back later joins its main topic. The minutes have one row per main topic: its title, then each sub-topic as a bold heading with its points, in the same cell. The Lead cell names everyone who led a part of it. Sub-topic headings can be edited on the page; clearing one removes it.

**Who is speaking.** If the transcript only says `Speaker A`, `Speaker B`, ..., the opening call names them first, from what is said: introductions, being called by name, being thanked, accepting a task. With an invite it can only answer with an invited person or `unknown`; without one, the name must be said in the meeting. A name given to two speakers is dropped, and so is a name the speaker says about somebody else. A speaker who cannot be placed keeps the letter. All later calls see the names in the lines, so they write them directly.

**Lead column.** It is filled while the page is being written: the chair (from the invite, or chosen by the model) appears before the opening and the closing, the model picks each topic's lead from the speakers before writing its points, and Actions shows "All / Respective Leads".

**Discussion blocks.** A last block under 40 lines is joined to the one before. Each block is given everything already written and told never to write it again, so it adds only what is new, under the same title when the subject is already there.

**No redundancy.** Opening and Welcome, Actions and Follow-up and Closing are rows of the template: a topic with one of those names is left out, and the closing does not list the tasks again. Topics with the same title, or the same words before "and" (two or more, such as "Target Group"), are merged. A point that uses mostly the same words as an earlier one, in any topic, is written only once. A "Speaker A" written after that speaker was named is replaced by the name.

**Outcomes, not the back-and-forth.** The model is told to write only the decision where one was made, without who suggested what, and to write the options discussed ("Left open: ...") only where nothing was decided. Findings and requirements that a presenter reports are kept.

**Checks on what the model wrote.** "The group agreed" becomes "It was suggested" when the cited lines all come from one speaker who is not the chair. A topic's lead is changed to the speaker of most of the cited lines when that is clear. Receiving something, such as instructions by e-mail, is not kept as a task.

**Actions.** For each task the model writes what is to be done and then everyone who has to do it. The program writes it as one sentence, such as "Ian and Rose to ...", or "All to ..." when it is for everyone or for every speaker, and joins entries that are the same task.

Each entry also names the transcript lines it came from. The answer is streamed, so the page fills in while the model writes (the **live view**). An empty answer is asked for again, up to twice. If Ollama refuses the length limits of the JSON form, the call is repeated without them. A clock runs during generation and each step is listed with its time.

## 5. Finishing (no model)

`minutes/build.py` completes the template:

1. Opening, the topics, **Actions and Follow-up**, Closing.
2. Numbers and dates said in words become digits ("the fifteenth of January" becomes "15 January").
3. **Time:** from the invite, or else from what was said in the first 30 lines ("it's twelve thirteen", "we have forty minutes").
4. If there is no opening or no action, a default sentence is written.

## 6. Review and download

The page is editable: any text, attendee names, rows and topics. **Minutes recorded by** is chosen under the minutes (or in the top table) from the faculty list, or typed. Download gives the Word file with the edits. **Signature:** is at the bottom right, left blank for signing.

**Agent activity** under the minutes shows every tool call, what it returned and how long it took.

Nothing is saved on disk: after a page refresh, upload the transcript again.

## Long meetings

Up to about 800 lines, the agent reads the meeting in one go. A longer one is read in parts of 120 lines that overlap by 10, with steps 2 and 3 run for each part. The writing is done as above; the opening call gets the first part that fits, and the actions are written part by part.

## What is not checked

The minutes are **not** compared with the transcript. A wrong owner, a missed task or an invented detail goes into the document as written. Read the minutes before sending them.

## Code map

| File | What it holds |
|---|---|
| `main.py`, `config.py` | start of the app, settings |
| `model/prompts.py` | every instruction sent to the model and the JSON forms |
| `model/agent.py` | the reading loop and its `read_lines` tool |
| `model/llm.py` | the calls to Ollama and the three writing calls |
| `minutes/build.py` | the whole run: names, live view, grouping, no repeats |
| `minutes/template.py` | template texts and the edits made on the page |
| `minutes/word.py` | the Word file |
| `meeting/transcript.py` | transcript, invite and attendance |
| `meeting/dates.py` | dates, times and numbers |
| `data/faculty.json` | the faculty list |
| `ui/dashboard.py`, `ui/minutes_page.py`, `ui/editor.py`, `ui/theme.py` | the screens |
| `ui/page_assets/` | the styling and the editable page |

## Model settings

`config.py`: model `qwen2.5:7b`, context 32768 tokens, 4 CPU threads, model kept loaded for 30 minutes. Temperature and seed are 0, so the same transcript gives close to the same result.
