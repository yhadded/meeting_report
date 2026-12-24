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
   4. Write              new model call: the lines read -> minutes as JSON
        |
   5. Finish             program: digits, chair, time, leads, fallbacks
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
- the description of its one tool, `read_lines`, from `tools/toolbox.py`.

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

## Who is speaking (model)

If the transcript only says `Speaker A`, `Speaker B`, ..., a separate model call comes after the reading loop. The model gets the lines it read, the invitees and the chair, and works out each name from what is said: people introducing themselves, being called by name, being thanked, or accepting a task. It gives its clue before each name. With an invite it can only answer with an invited person or `unknown`; without one, the name must be said in the meeting. A name given to two speakers is dropped, and so is a name the speaker says about somebody else (introducing oneself does not count). The names then go into the lines the writer reads. A speaker the model cannot place keeps the letter.

## 4. Writing the minutes

**Discussion in blocks.** The writer gets the lines about 120 at a time (a last block under 40 lines is joined to the one before), so it has less to condense in one go. These calls write only the opening, the topics and the closing: the first block alone can write the opening and the last alone the closing. Each block is told the topic titles already written, so it continues them under the same title. Topics with the same title are merged and identical bullets are removed.

**Actions in their own call.** After the blocks, one more call reads all the lines together and writes only the action items. A very long meeting is split for this call too.

A meeting of 439 lines takes 4 discussion calls and 1 actions call. Reworded repeats can still happen.

**Repeats.** When everything is written, topics about tasks or follow-up are removed (tasks belong under Actions), and one short call gets the topics and points, numbered. The model only says which points repeat others and which topics are the same subject; it cannot write new text. A point with a figure that the kept point lacks is not removed, and topics with different leads are not merged.

**Time.** A clock runs while the minutes are generated, and each finished step is listed with its time. Afterwards the total and the list stay under the minutes.

A **new** model call (`minutes/writer.py`). The reading loop only collected the lines; this call does the actual work. It does not see the chat of the loop. It gets:

- the writing rules (`model/prompts.py`): formal third person, past tense, one point per bullet, one topic per presenter, nothing invented;
- who the speakers are;
- the lines that were read.

No tool and no hints from the program: the model finds the topics, decisions and tasks itself.

The answer must follow a fixed JSON form:

| Part | Content | Limit |
|---|---|---|
| `opening` | how the meeting started | 1 to 2 bullets |
| `topics` | title, lead and bullets for each subject | 18 topics, 12 bullets each |
| `actions` | who does what after the meeting | 30 |
| `closing` | how the meeting ended | 0 to 2 bullets |

Each bullet also names the transcript lines it came from.

The answer is streamed, so the page fills in while the model writes (the **live view**). An empty answer is asked for again, up to twice. If Ollama refuses the length limits of the JSON form, the call is repeated without them.

## 5. Finishing (no model)

`minutes/build.py` builds the rows of the template from what the model wrote:

1. Opening, the topics, **Actions and Follow-up**, Closing.
2. Identical bullets in a row are kept once.
3. Numbers and dates said in words become digits ("the fifteenth of January" becomes "15 January").
4. **Chair:** from the invite, or else the speaker of most lines the opening came from.
5. **Time:** from the invite, or else from what was said in the first 30 lines ("it's twelve thirteen", "we have forty minutes").
6. **Leads:** the chair for opening and closing, "All / Respective Leads" for actions, and the model's choice for each topic.
7. If there is no opening or no action, a default sentence is written.

## 6. Review and download

The page is editable: any text, attendee names, rows and topics. **Minutes recorded by** is chosen under the minutes (or in the top table) from the faculty list, or typed. Download gives the Word file with the edits. **Signature:** is at the bottom right, left blank for signing.

**Agent activity** under the minutes shows every tool call, what it returned and how long it took.

Nothing is saved on disk: after a page refresh, upload the transcript again.

## Long meetings

Up to about 800 lines, the agent reads the meeting in one go. A longer one is read in parts of 120 lines that overlap by 10, with step 2, step 3 and the naming call run for each part. The writing is done as above, over all the lines read.

## What is not checked

The minutes are **not** compared with the transcript. A wrong owner, a missed task or an invented detail goes into the document as written. Read the minutes before sending them.

## Model settings

`config.py`: model `qwen2.5:7b`, context 32768 tokens, 4 CPU threads, model kept loaded for 30 minutes. Temperature and seed are 0, so the same transcript gives close to the same result.
