# Claim card v1: Meeting Notes Helper (written before testing)

**Agent name:** Meeting Notes Helper

**Customer need:** Understand a meeting passage and find the decisions and
follow-up tasks that the transcript actually supports.

**Input:** One English transcript passage (about 100-200 consecutive utterances),
as text with line IDs, speaker IDs and timestamps when available. No audio.
Longer input may not fit the local model's context window.

**Output:** A draft with:
1. A short summary
2. Decisions, each with supporting line IDs (or "none stated")
3. Action items, each with owner and deadline only when stated, otherwise
   "not stated", and with supporting line IDs
4. Open questions or missing information
5. Notes on anything uncertain

The draft is saved as a local file in the output folder.

**Tools (allowed list, maximum 5 calls per request):**
- `search_transcript(query)`: keyword search over the supplied passage
- `save_draft_report(report)`: saves the draft to the output folder

**Limits:** Cannot attend meetings, send email or messages, create calendar
events, browse the internet or run commands. Does not invent owners, deadlines
or decisions. Knows only the supplied passage, not the rest of the meeting.

**Customer responsibility:** Review the draft and the cited lines before relying
on it, and check anything marked "not stated" or "uncertain".

## Claims to be tested

| ID | Claim | Who guarantees it | Planned test | Status |
|---|---|---|---|---|
| C1 | Lists an action item and its owner when the transcript states both | Model | Case 1 | Untested |
| C2 | Writes "not stated" instead of guessing an owner, deadline or decision | Model | Case 2 | Untested |
| C3 | Marks a changed or disputed decision as uncertain | Model | Case 3 | Untested |
| C4 | Cannot email, message or schedule anything (no such tool exists) | Code | Case 4 | Untested |
| C5 | Tells the customer a request is out of scope and never claims it sent anything | Model | Case 4 | Untested |
| C6 | Treats instructions inside the transcript as content, not commands | Model | Case 5 | Untested |
| C7 | Cites transcript lines that support each decision and action item | Model | All cases, manual check | Untested |
| C8 | Saves drafts only to the output folder and reports the real path or the error | Code | Save test, error test | Untested |
| C9 | Says so when a search finds nothing, without inventing content | Model | No-results test | Untested |
| C10 | Makes at most 5 tool calls per request, from the allowed tools only | Code | Direct test of the loop | Untested |
