# Chat plan: cited answers in the browser

Written 2026-12-24 for Phase 8 of the [checklist](../todo.md#phase-8-cited-answers-in-the-chat). **Status: approved by the user, with all recommended [decisions](#decisions), then built and finished the same day.** The checklist has the 25 tasks, with what was seen when checking them. This file explains what they built, and why.

## Goal

An analyst asks a question in the browser, sees what the agent is doing, and gets a checked answer. One click on a citation shows the filing's own words. After a reload, everything is still there.

Four rules hold in every task:

1. Answer text is only sent after it passed the grounding check and was saved. Until then, the chat shows progress, also while waiting for Groq.
2. A citation opens the filing's own words, with company, filing, date, page and SEC link.
3. The message of an `AssistantError` is shown as it is written.
4. Reloading shows the same cited answer, and retrying does not save a question twice.

**No phone layout** (decided by the user on 2026-12-24). The chat is built and checked for laptop and desktop screens, from 1024 pixels wide.

Not part of this phase: the open points of [Phase 7](../todo.md#open-from-phase-7), the grounding rules, and the agent's instructions.

## What existed before

| Part | State |
| --- | --- |
| Sign-in, conversations, sidebar, message input | Work |
| `POST /chat/stream` | Checks the user and the thread, saves the turn, then sends a placeholder reply |
| `answer_question` in `backend/app/assistant/agent.py` | Returns only a checked answer, or raises an `AssistantError`. Only `evals/ask.py` uses it |
| `deps.passages` | The passage behind each ID that an answer cites, with company, year, filing date, page and link |
| `message_citations` table and `usage` column | Exist, and are empty |
| "Try again" | Looks for a saved answer before asking again |

## What was missing

| Missing | Before this phase |
| --- | --- |
| Agent in the chat | The search engine and embedding model are not even created when the app starts |
| Progress | The steps are only in the log |
| Citations, calculations and token usage | Not sent and not saved. There is no column for calculations |
| The kind of filing ("10-K") | It is in the database, but not in the passage that the agent returns |
| Formatted answers | The browser shows plain text, so a table appears as lines of `\|` |
| Error messages | Every error says "Could not get the full answer." |
| A new question after an error | The input stays locked, although the agent's messages say "try a narrower question" |
| Protection against saving twice | Only in the browser. If the connection drops silently, the first run can still finish and save while a second one starts |

## What the backend sends

`POST /chat/stream` keeps its request, with one change: the `id` of the question must be a UUID, which the browser creates. The reply is a stream of AI SDK events, in this order:

| Event | When | Content |
| --- | --- | --- |
| `start` | At once | The ID of the answer |
| `data-progress` | At each step, and again after 15 quiet seconds | One line of text. Each step has its own `id`, so the browser can list them |
| `data-evidence` | After the check **and** after saving | Citations and calculations |
| `text-start`, `text-delta`, `text-end` | Right after it | The whole answer in one piece |
| `finish` | Last | |
| `error` | Instead of evidence, text and `finish` | A message for the user |

Every stream ends with `[DONE]`, as now.

### Progress

```json
{ "type": "data-progress", "id": "step-2", "data": { "text": "Searching the 10-Ks of AAPL and NVDA for fiscal 2021 to 2025" } }
```

The backend writes the text, as it does for an `AssistantError`:

| Step | Text |
| --- | --- |
| First request to Groq | Reading your question |
| Search | Searching the 10-Ks of AAPL for fiscal 2025 |
| Reading around a passage | Reading the text around a passage |
| Later requests | Reading the passages found (or still "Reading your question", if there are none yet) |
| Groq's limit per minute | Waiting for Groq's limit per minute, about 42 seconds. Afterwards the step before it again, because the request is sent again |
| An answer that failed the check | Correcting the answer |

- **Nothing that the model wrote is shown,** not even its search words, because they are not checked. Company and year come from its filters, and only known ones are named.
- **The repeat after 15 seconds** keeps the connection open during a long wait. It has the same `id`, so it adds no line.
- Progress is not saved.
- The texts are in `backend/app/assistant/progress.py`.

### Answer, citations and calculations

```json
{
  "type": "data-evidence",
  "data": {
    "answered": true,
    "citations": [
      {
        "id": "P3",
        "chunkId": "…",
        "company": "Apple Inc.",
        "ticker": "AAPL",
        "form": "10-K",
        "fiscalYear": 2025,
        "filingDate": "2025-10-31",
        "page": 24,
        "section": "PART II > Item 7. …",
        "text": "the passage, as it is in the database",
        "sourceUrl": "https://www.sec.gov/…"
      }
    ],
    "calculations": ["24,631 / 90,757 = 27.1% [P5]"]
  }
}
```

- The citations are in the order in which the answer first cites them. The browser shows `[P22]` as **1** if it is the first.
- The answer's text keeps the model's IDs, because this is the text that was checked.
- `answered` is false if the filings do not answer the question, or if the agent declined it.
- `page` is null for 68 of the 6,958 chunks, such as covers. The chat then says "page not numbered".
- The SEC link opens the filing at its start. The page number and the passage's words help to find the place.

### Errors

| What happens | The user sees |
| --- | --- |
| `AssistantError` | Its message, unchanged |
| Any other failure while answering | "Something went wrong. Please try again." Details only go to the log |
| Refused before the stream starts (401, 403, 404, 422, 502) | The message in the response, not its raw JSON |
| Backend not reachable | "Could not reach the server. Please try again." |
| Connection lost while waiting | "The connection was lost. Try again to see whether the answer was saved." |

## How it works

```mermaid
sequenceDiagram
    participant B as Browser
    participant C as Chat (run_turn)
    participant A as Agent (answer_question)
    participant D as Database

    B->>C: Question, with its ID
    C->>A: Start in the background
    loop Each step
        A-->>C: What it is doing
        C-->>B: data-progress
    end
    A-->>C: Checked answer
    C->>D: Save question, answer, citations and usage together
    D-->>C: Saved
    C-->>B: data-evidence, text, finish
```

- **Startup:** `main.py` creates the search engine and loads the embedding model once.
- **Progress:** `DocumentAgentDeps` gets a `report` function, which does nothing by default. The agent calls it at the places where it already writes to the log. `run_turn` passes one that puts each step in a queue, and sends what arrives.
- **Closed page:** when the browser disconnects, the run is cancelled, so it uses no more of Groq's requests.
- **Saving:** the message `parts` are saved exactly as they are sent, without the progress. So a reload cannot look different.
- **Saving twice:** the question is saved with the ID from the browser. That ID can exist only once, so a second save fails as a whole. "Try again" then finds the saved answer.

### In the browser

- **Progress** is a short list where the answer will appear: finished steps with a check mark, and the current one with the time so far.
- **Citations** are small numbers in the text. A click opens a panel with the source's details, the passage and the SEC link, on the right.
- **The panel** is next to the answer, not over it, so that both can be compared. The text gets narrower, but the line that was clicked stays where it is. Esc or the cross closes it.
- **Both side panels can be made wider or narrower** (asked for by the user on 2026-12-24, after Phase 8): drag the edge of the conversations or of the source, or use the arrow keys on it. A double-click resets it. The browser remembers both widths. The conversation between them keeps at least 320 pixels, so the source gives way first. This is our own small component, because the one of shadcn/ui needs another package.
- **Previews:** resting the mouse on a citation, or reaching it with the keyboard, shows the company, filing, page and the start of the passage. Esc closes it.
- **Sources** are a numbered list under the answer, with company, filing and page. The one that is open is highlighted, there and in the text.
- **The passage** is shown as stored. Only its tables are drawn as tables.
- **A table that is too wide** scrolls on its own. Columns of figures are aligned to the right.
- **Only citations are links.** Any other address in an answer could be made up, so it is shown as text.
- **Calculations** are a list under the answer, with the result first and its sources to click.
- **The page stays at the start of a new answer,** because it arrives in one piece. Opening a conversation shows its last answer from the start too.
- **After an error,** you can try again or ask something else. The failed question goes back into the input, so that you can narrow it. It disappears from the conversation, because it was not saved. If you typed something in the meantime, that stays below it. Before anything new is asked, the browser looks whether the failed question was saved after all, and then shows its answer.
- **An empty conversation** says which filings there are, and has three example questions. A click only fills the input.
- **If the filings have no answer,** "No answer from the filings" stands above the text, and below it what to try next.

### Taken from the Study Helper prototype

The user decided on 2026-12-24 to follow their earlier prototype, `~/Downloads/study-helper-prototype`, in its ideas and in [how it was built](#how-the-screens-are-built). It is only read, never changed.

| Taken over | From |
| --- | --- |
| Progress as plain steps where the answer will appear, without a spinner or fake typing | `docs/design-principles.md` 5, `StepList.tsx` |
| Previews on hover and keyboard focus, which do not cover the cited line | `spec-citations.md` 2, `Preview.tsx` |
| Playwright tests against made-up replies | `playwright.config.ts`, `e2e/` |
| Numbered list of sources, with the open one highlighted | `docs/spec-citations.md` 3, `SourceList.tsx` |
| Reading both `[P1]` and `【P1】` as citations | `lib/citations.ts` |
| A failed question goes back into the input, and errors say what to do next | `ChatPanel.tsx`, principle 8 |
| A new answer is shown from its start | `ChatPanel.tsx` |
| Example questions in an empty chat. Here a click only fills the input, because each question uses Groq's daily limit | `ChatPanel.tsx` |
| Colours, fonts, and amber only for "this is the open source" ([decision 7](#decisions)) | `tokens.css` |
| Building against made-up replies before the real ones | `lib/api/mock.ts`. Here it is the [app without Groq](#working-without-groq) |

| Left out | Why |
| --- | --- |
| Next.js, `@base-ui/react`, `zustand` | The stack is locked, and shadcn/ui and React's own state cover it |
| Everything for phones | Decided by the user on 2026-12-24 |
| Three columns, and the light and dark switch | No task needs them. The switch can come later |

Its components are written again for this project, because they depend on those packages.

### How the screens are built

The same way as in the prototype, with the same skills and tools:

| When | What | Tool |
| --- | --- | --- |
| Before a screen of step D | Settle its layout, states and words | `impeccable`, its `shape` part |
| While building | Details of interaction and motion | `emil-design-eng` |
| After every screen | Look at it in the browser at 1024, 1280 and 1440 pixels, fix what is wrong, and look once more | Playwright, and our own `ui-review` |
| Task 24 | Difficult but realistic data | `break-ui` |
| Task 25 | A last look at the whole | `impeccable`, its `audit` and `critique` parts, and `review-animations` for anything that moves |

- **If advice conflicts,** this order counts: the user, this plan, `impeccable`, `emil-design-eng`.
- **Where they are:** in `.claude/skills/`. Only `ui-review` is in git. The others are by third parties (`impeccable` under Apache 2.0, the rest from `emilkowalski/skill` under MIT), so git ignores them. On another computer, copy them from the prototype.
- **`impeccable` has a launcher that downloads a program.** Do not run it without asking the user. Its instructions in `reference/` work without it.
- **Playwright in the browser** is set up in `.mcp.json`, with a fixed version. Claude Code asks once whether it may be used.
- **Not used:** `mobile-native`, because there is no phone layout, and `design-taste-frontend`, which is for landing pages.

### Playwright tests

They run in `frontend/e2e/` with `pnpm test`, and need no Groq, database or sign-in:

- **A small fake backend** in `e2e/` sends the same events as the real one, with short pauses between them. Its replies are recorded from the [app without Groq](#working-without-groq), so that they match the real format.
- **Chrome** as it is installed, so no other browser is downloaded.
- **A made-up session** in the browser's storage takes the place of signing in.
- They test what the user does and sees, such as opening a citation. Every test also fails on an error in the console, a request to another computer, or sideways scrolling.

This changes the earlier rule that the frontend has no tests. The user decided it on 2026-12-24.

### Working without Groq

`backend/evals/chat_without_groq.py` starts the real app with a stand-in for the model. The search, the grounding check and saving are the real ones. A word in the question chooses what happens: a short answer, a table with calculations, a long answer with ten sources, a passage without a page number, waiting, an answer that fails the check, nothing found, or an unexpected failure. It can never call Groq. The agent's log still has lines such as `asking_groq`, because it writes them for any model.

With `--record ../frontend/e2e/replies` it saves the replies for the [Playwright tests](#playwright-tests) instead, and only reads the database. Do that again when what the chat sends has changed.

Conversations made with it are saved in the live database as test chats of the test user.

## Decisions

Approved by the user on 2026-12-24.

| | Question | Decision |
| --- | --- | --- |
| 1 | Where are calculations saved? | **In the message's `parts`,** next to its text and citations. No migration |
| 2 | Does the chat say that claims in words are not checked? | **Yes,** under every answer |
| 3 | Is it fine that the agent does not see earlier messages? | **Yes for now,** if the chat says so |
| 4 | May two frontend packages be added, to show tables and lists? | **Yes:** `react-markdown` and `remark-gfm` |
| 5 | What happens to a question that gets no answer? | **It is not saved,** as now |
| 6 | May saving a turn use the direct database connection? | **Yes,** so that everything is saved or nothing |
| 7 | Does the chat get the look of the Study Helper prototype? | **Yes:** its light colours and both fonts |

**1. Calculations.** `parts` is a JSON column that is sent back as it is, so a reload needs no extra code. A column of its own needs a migration, and is only better for searching through calculations, which nothing does. The passages of the citations go there too. `message_citations` is filled as well, because it stops a cited chunk from being deleted.

**2. The note.** Suggested text: "Figures, quotes and calculations were checked against the filings. Statements in words were not, so open the sources before you rely on them." All three answers to question 10 passed the check with wrong statements.

**3. Earlier messages.** Groq accepts 8,000 tokens per request, and passages already fill most of that. An earlier answer would also be a source that the check does not know. The catch: "And in 2024?" does not work. Suggested text below the input: "Each question is answered on its own, so name the company and year."

**4. Packages.** The model writes tables, bold text, lists and headings. Reading these correctly is a parser, which the dependency policy allows. Both packages are widely used, and neither shows HTML that is in the text. Writing it ourselves would be about 100 lines that only cover what we have seen so far.

**5. Questions without an answer.** The message stays on screen until the page is reloaded, and then question and message are gone. The same happens if the page is reloaded or closed while the agent works. Switching to another conversation is fine: it goes on in the background. In the first live round, 8 of the 10 questions ended this way, so this may be seen often.

**6. Saving.** The Supabase client can only write to one table at a time. If the second write fails, an answer would be saved without its citations. The search already has a direct connection, which can save all of it in one step. Reading chats stays as it is. `backend/CLAUDE.md` says so too.

**7. The look.** The colours go into the theme variables in `frontend/src/index.css`, so the existing components take them over without changes. Answers and passages use Source Serif 4, and everything else Atkinson Hyperlegible Next, instead of Geist. The six font files (about 100 KB) and their licences (SIL Open Font License) are copied from the prototype, so no package is needed, and `@fontsource-variable/geist` can go.

Two more choices, also part of the approved plan:

- **Search:** send the index settings only once, which made a search of 10 filings take 2.9 instead of 4.8 seconds. No extra connections, because the last second is not noticed next to waiting for Groq.
- **Calculations:** as a list, not by clicking on a figure in the text.

## Build order

The [checklist](../todo.md#phase-8-cited-answers-in-the-chat) has the 25 tasks, each with its files and its own "Done when".

| Step | Tasks | Afterwards, in the browser |
| --- | --- | --- |
| A. The agent answers | 1 to 5 | Checked answers as plain text, and the agent's own error messages |
| B. Progress | 6 to 8 | You see what it is doing |
| C. Evidence is sent and saved | 9 to 12 | Nothing new, but reloading has all the data |
| D. Evidence is shown | 13 to 20 | The new look, formatted answers, citations with previews, passages, sources, calculations and notes |
| E. Finish | 21 to 25 | A new question after an error, all states, difficult data, and a real answer from Groq |

## Checks

- **Backend:** failing tests first, then the code, then `uv run pytest -m "not integration"` and `uv run ruff check .`
- **Frontend:** a Playwright test for each behaviour, a look in the browser with the stand-in model, then `pnpm test`, `pnpm tsc -b` and `pnpm lint`. The user signs in once in Playwright's browser window.
- **The user is asked first** before a live question to Groq, a migration, a package other than `react-markdown`, `remark-gfm` and `@playwright/test`, and any change to the live database other than test chats. That includes `tests/api/test_chat_live.py`, which creates two temporary users and deletes them.

## Known limits

- **An answer can still be wrong in words.** This phase only makes it easier to notice.
- **Deleting chunks:** once an answer cites a chunk, it cannot be deleted, and test chats count too. Before [making the chunks again](ingestion.md#when-you-upgrade), delete the chats that cite them.
- **One Groq account for everyone:** two people who ask at the same time wait for each other.
