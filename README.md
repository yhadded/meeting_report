# Meeting Notes Helper: workflow

The app turns a meeting transcript into minutes on the college's Word template. It runs on your own machine with Ollama (`qwen2.5:7b`), so the transcript does not leave it.

```text
Transcript (.txt / .docx) + calendar invite (.ics, optional)
        |
   1. Prepare            program: number the lines, read the invite
        |
   2. Start the agent    model gets meeting info and line count, no transcript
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

## 2. Start the agent

`model/agent.py` sends the model:

- instructions: get the transcript with the tool, read all of it, never guess a line, reply `READY` when done;
- the meeting info: date, time, location, chair, attendees, apologies, speakers;
- the number of lines. The transcript itself is **not** in the message.

The model has one tool, defined in `tools/toolbox.py`:

| Tool | Arguments | Returns |
|---|---|---|
| `read_lines` | `start`, `end` (line numbers) | those lines with their speakers, at most 120 per call |

## 3. The reading loop

```text
model call  ->  asks read_lines(1, 120)
                    |
            program checks the request
            (known tool? whole numbers? lines that exist?)
                    |
            sends back the lines, or an error the model can correct
                    |
model call  ->  asks the next range ...  ->  until everything is read
```

The model only asks; the program runs the request. Lines already read are not sent twice. If a small model writes the call as plain text instead of a tool call, it is still understood.

The loop ends when one of these happens:

- every line has been read;
- the model says it is done. If lines are missing, it is first sent back **once** with the list of them;
- three replies in a row bring nothing new;
- the maximum number of calls is reached (10, plus 2 for every 120 lines).

A reply in this stage is limited to 200 tokens. If the model read nothing at all, the run stops with an error.

## 4. Writing the minutes

A **new** model call (`minutes/writer.py`). It does not see the chat of the reading loop. It gets:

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

The page is editable: any text, attendee names, rows and topics. **Minutes recorded by** is chosen under the minutes (or in the top table) from the faculty list, or typed. Download gives the Word file with the edits.

**Agent activity** under the minutes shows every tool call, what it returned and how long it took.

Nothing is saved on disk: after a page refresh, upload the transcript again.

## Long meetings

Up to about 800 lines, the meeting is handled in one piece. A longer one is cut into parts of 120 lines that overlap by 10. Steps 2 to 4 run once for each part, and the results are put one after another: the opening from the first part and the closing from the last. The same topic or action can appear twice.

## What is not checked

The minutes are **not** compared with the transcript. A wrong owner, a missed task or an invented detail goes into the document as written. Read the minutes before sending them.

## Model settings

`config.py`: model `qwen2.5:7b`, context 32768 tokens, 4 CPU threads, model kept loaded for 30 minutes. Temperature and seed are 0, so the same transcript gives close to the same result.
