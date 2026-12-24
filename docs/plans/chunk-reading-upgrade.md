# Chunk reading upgrade: a better read tool and neighbour setting

Written 2026-12-24. **Status: proposed. Nothing is built, and the user has not approved it yet.** The [open questions](#open-questions) are at the end.

It covers two parts of the retrieval system:

1. The tool that lets the agent read a chunk
2. The neighbour setting, which controls how many surrounding chunks are read

**The upgrade is worth doing, but keep it small, and it is not the project's biggest problem.**

- **Neighbours help.** Reading one chunk either side takes the evidence found from 106 to 115 of 121 pieces.
- **The real model never uses the tool.** In the first round of the brief's 10 questions it made 21 searches and 0 neighbour reads.
- **Something else blocked most answers.** Groq refused 8 of those 10 questions as [too large](grounding.md#the-size-that-groq-counts).

**How this was checked:** by reading the code, running the fast tests, read-only database queries, and reproducing failures in memory with the stand-in model from the tests. No Groq calls were made. Findings are marked Verified (seen in the code or measured) or Inferred.

**The code was changing at the time.** Another session was adding a retry for requests that Groq refuses as too large. This plan therefore names functions, not line numbers. Check them before building.

## Step 1: How it works today

### One question, from start to finish

All Verified.

1. `answer_question` in [`agent.py`](../../backend/app/assistant/agent.py) starts the agent, with a limit of 9 model requests (`LIMITS` in [`groq_limits.py`](../../backend/app/assistant/groq_limits.py)).
2. The model calls `search_filings`.
3. Up to 10 filings are searched one by one, by meaning and by keywords. The two rankings are then fused (`search_each_filing` in [`retriever.py`](../../backend/app/retrieval/retriever.py)).
4. `show_passages` in [`context.py`](../../backend/app/assistant/context.py) gives each passage a short ID such as P3, and removes older ones if space runs out.
5. The model searches again, reads neighbours, or answers.
6. `check_answer` checks citations, figures and calculations, and allows one correction.

The chat does not use the agent yet. It returns a placeholder ([`orchestrator.py`](../../backend/app/chat/orchestrator.py)).

### Findings

| Topic | Finding | Label |
| --- | --- | --- |
| Chunking | At most 512 tokens. Never crosses a page, no overlap. Short pieces merge only if heading and page match (`merge_neighbours` in [`chunking.py`](../../backend/ingest/chunking.py)) | Verified |
| Stored per chunk | Document, position (`chunk_index`), page, headings, text, token count, embedding, and metadata including the 10-K Item (`build_row` in [`load_chunks.py`](../../backend/ingest/load_chunks.py)) | Verified |
| Read-chunk tool | **There isn't one.** Only `read_surrounding_chunks`, which returns the neighbours without the chunk itself | Verified |
| Neighbour setting | **There isn't one.** "One before, one after" is hard-coded in `build_neighbours` in [`queries.py`](../../backend/app/retrieval/queries.py) | Verified |
| What the model gets | Plain text: ID, company, year, page, headings, passage, and calls left. No chunk position | Verified |
| Loop limits | 6 tool calls, 3 requests kept for the answer, about 7,000 tokens per request | Verified |
| Tests | Unit tests for the SQL, tools and token limits, plus live read-only tests | Verified |
| Logging | Tool inputs and passages shown. No time, tokens or question ID per tool call | Verified |
| Evaluation | 25 questions with 121 pieces of evidence. It scores search only, never neighbours | Verified |
| Why the model skips the tool | Perhaps because broad questions favour more searches | Inferred |

## Step 2: The real problems

| # | Problem and evidence | Example | Impact |
| --- | --- | --- | --- |
| 1 | **Never used live:** 0 of 21 calls | All 10 brief questions | Any upgrade is worth nothing until this changes |
| 2 | **Two wrong IDs in a row end the question.** Reproduced: a tool gets only 1 retry by default | The model asks for P9, then P8 | Reliability: the user gets no answer |
| 3 | **A removed passage cannot be read again.** Reproduced: asking around P2 returns its neighbours, not P2 | P2 was removed for space, then turns out to matter | Quality, plus a wasted search |
| 4 | **One passage per call** | Checking 3 filings takes 3 of the 6 calls | Speed and cost: each request resends the conversation |
| 5 | **Always both sides** | The table is just before the text, but the chunk after comes too | About 260 wasted tokens |
| 6 | **Misleading advice when space runs out.** `show_passages` says "search again", even after a read | A neighbour does not fit | A wasted call |
| 7 | **Two calls in one reply spend the same space twice.** Reproduced: 14 passages instead of 7. Not seen live | Two searches at once | Request too large |
| 8 | **No tool or database timeout** in the app code | The database hangs | The question hangs |

**Not a problem: the database query.** It runs in 0.33 ms using an existing index. The full call takes about 0.69 s, nearly all of it network and connection overhead. No new index or migration is needed.

### What neighbours are worth

An "anchor" is the passage that you read around. Every search result was expanded by each setting, and the evidence found was counted:

| Setting | 15 lookups | 106 brief items, one topic per search | Median tokens per topic search |
| --- | --- | --- | --- |
| 0 | 14 | 92 | 1,742 |
| **1 each side** | **15** | **100** | 4,016 |
| 2 each side | 15 | 101 | 6,024 |
| Full section | 14 | 100 | 3,158 (max 11,332) |

- **One is the right default.** Two finds one more piece for 50% more tokens.
- **Do not stop at section borders.** 71% of neighbours have a different heading. Apple's R&D amount is under "Operating Expenses", next to the "Research and Development" text, so a section limit would miss it.
- **Both sides matter.** Before only and after only each find 111 of 121. Together they find 115.
- **Expanding only the top result does not work.** It rescues 1 of the 9 pieces.

**These are best-case numbers.** They expand every result, and the topics are the `needs` labels in `retrieval_questions.json`, not the model's own words. The live gain will be smaller.

**How it was measured:** a one-off script ran `search_each_filing` for the 15 lookups and for 50 topics, with the companies and years of the expected evidence as filters. Evidence counts as found if a chunk that contains one of its phrases is among the results or their neighbours. Tokens come from `estimate_tokens`, for the passage text only. "Full section" means the unbroken run of chunks with the same headings. Phase 0 turns this into a script that can be repeated.

## Step 3: The upgrade ideas

| Idea | Verdict | Reason |
| --- | --- | --- |
| One tool, several IDs, before/after | **Recommend** | Fixes problems 3, 4 and 5 |
| Token budget | **Recommend, mostly built** | `show_passages` already does it. Add "nearest chunks first" |
| Never cross documents | **Keep** | The SQL already ensures it |
| Full section or parent chunk | **Reject** | No better than 1 each side, and misses the R&D case |
| Remove duplicates, keep document order | **Recommend** | Needed once windows can overlap |
| Merge chunk text | **Reject** | Chunks do not overlap, and merged text would lose its one-page citation |
| One database query | **Recommend** | Saves about 0.7 s per extra passage |
| Typed inputs and outputs | **Recommend inside the code** | The model should still get plain text, which costs fewer tokens than JSON |
| Recoverable errors | **Recommend** | Fixes problem 2 |
| Call and context limits | **Keep** | Already there |
| Timeouts | **Recommend** | Pydantic AI has a `tool_timeout` setting |
| Log each tool call | **Recommend** | We cannot improve what we cannot see |
| Compare 0, 1, 2 and section | **Recommend** | Turn the one-off measurement into a script |
| *Added:* one tool call per reply | **Recommend** | Fixes problem 7. Whether Groq obeys the setting is Not verified |

## Step 4: The plan

### 1. Summary

- **Now:** one tool reads exactly one chunk either side of one passage.
- **Recommended:** replace it with `read_passages`, which reads up to 3 passages with 0 to 2 chunks on each side. It can restore a removed passage, uses one query, and recovers from mistakes.

### 2. Diagrams

**Current**

```mermaid
flowchart LR
    M[Model] -->|one passage ID| T[read_surrounding_chunks]
    T -->|unknown ID twice| X[Question fails]
    T --> Q[SQL: fixed 1 before, 1 after]
    Q --> S[show_passages: fit to budget]
    S -->|neighbours only| M
```

**Recommended**

```mermaid
flowchart LR
    M[Model] -->|1 to 3 IDs, before, after| T[read_passages]
    T --> C[Clamp to limits]
    C --> Q[One SQL query, same document only]
    Q --> D[Remove duplicates]
    D --> S[Fit to budget: anchor, then nearest]
    S --> O[Show in document order]
    O -->|passages and notes| M
    T -->|unknown ID| E[Error listing valid IDs]
    E --> M
    T --> L[Log inputs, chunks, tokens, time]
```

### 3. Options

| Option | Advantages | Disadvantages | Effort |
| --- | --- | --- | --- |
| A. Fix only the bugs | Least risk | Cannot restore passages, still one per call | Small |
| **B. One `read_passages` tool** | Fixes problems 2 to 6, no migration | The model must choose to use it | Medium |
| C. Search adds neighbours automatically | The model needs to do nothing | About 2.3 times the tokens, and 8 of 21 live searches already left passages out | Medium |

**Recommendation: B.** Option C spends tokens on every search, and tokens are the scarcest resource here.

### 4. Tool interface

```python
MAX_ANCHORS = 3
MAX_EACH_SIDE = 2

async def read_passages(
    ctx: RunContext[DocumentAgentDeps],
    passage_ids: list[str],   # 1 to 3 IDs, such as ["P3", "P7"]
    keep: list[str],          # unchanged
    before: int = 1,          # 0 to 2
    after: int = 1,           # 0 to 2
) -> str: ...

# DocumentRetriever
async def read_window(
    self, chunk_ids: Sequence[UUID], before: int, after: int
) -> list[SourcePassage]: ...
```

`before=0, after=0` reads a removed passage again.

**Returned for each passage:** ID, company, ticker, year, page, headings and text, as today. Inside the code, `SourcePassage` keeps `chunk_id` and `source_url` for citations and gains `chunk_index`.

| Situation | What the model is told |
| --- | --- |
| Some IDs unknown | The valid ones are read, and a note names the others |
| All IDs unknown | An error listing the valid IDs, and it may try again |
| Too many IDs, or a window over 2 | Reduced to the limit, with a note |
| Not enough space | Which passages were left out, and to use a smaller window or keep fewer |
| Timeout | A prompt to try again |

**Why reduce the value in code, and not declare a maximum in the tool?** Groq refuses a whole call over a value that a list does not allow, as a comment in `search_filings` notes. It probably treats number limits the same way (Inferred).

### 5. Phases

Build them in this order. Do not start one until the one before it is done.

#### Phase 0: Baseline (Required)

- **Goal:** let the other session's work land, then save today's numbers.
- **Files:** new `backend/evals/evaluate_neighbours.py` and a test for it.
- **Risk:** measuring code that is still changing.
- **Tests:** counting and window logic on made-up chunks.
- **Roll back:** delete the script.
- **Done when:** the fast tests pass, and the script reproduces the table in [step 2](#what-neighbours-are-worth).

#### Phase 1: Reliability and logging (Required)

- **Goal:** fix problems 2, 7 and 8, and log each tool call.
- **Files:** `agent.py`, `context.py`, `evals/ask.py` and their tests.
- **Changes:** more tool retries, a tool timeout, one call per reply, a question ID in every log line, and tool calls saved in the JSON results.
- **Risk:** Groq may ignore or reject the one-call setting, so check it with one live question. Ask the user first.
- **Tests:** two wrong IDs in a row still lead to an answer, and a slow tool times out.
- **Roll back:** revert one commit.
- **Done when:** the reproduced failures are passing tests.

#### Phase 2: The new tool (Required)

- **Goal:** replace `read_surrounding_chunks` with `read_passages`.
- **Files:** `queries.py`, `retriever.py`, `passages.py`, `agent.py`, `context.py`, `instructions.md`, their tests, and the docs and notebook that name the old tool.
- **Risks:**
  - The saved test files and answers have no `chunk_index`, so it must be optional or added to them.
  - Removing a passage relies on matching its exact text (`shorten` in `context.py`), so any "just before P3" label must be outside that text.
- **Tests:** overlapping windows, first and last chunk, two filings at once, restoring a removed passage, reducing values to the limit, partial errors, and nearest first when space is short.
- **Roll back:** revert one commit. There is no data change.
- **Done when:** all tests pass, and a live database test finds Apple's $34,550 million from the R&D text.

#### Phase 3: Live comparison (Required, needs the user's permission for Groq)

- **Goal:** find out whether the model uses the tool and answers better.
- **Files:** saved results and a notebook.
- **Risk:** the limit of 100 requests a day, and few questions.
- **Tests:** the comparison itself, see [below](#6-proving-that-it-is-better).
- **Roll back:** return to the old tool.
- **Done when:** the rules below give a clear yes or no.

#### Phase 4: Tune the wording (Optional)

- **Goal:** if the tool is still ignored, make one change to its description or the instructions.
- **Files:** `agent.py`, `instructions.md`.
- **Risk:** the model overuses it.
- **Tests:** repeat phase 3.
- **Roll back:** restore the old wording.
- **Done when:** the model uses it, or the user decides to remove it.

#### Later

Show reading progress in the chat, in Phase 8 of the [checklist](../todo.md).

### 6. Proving that it is better

Measure the current version first.

1. **Without Groq:** run settings 0, 1, 2 and full section on all 25 questions. Record evidence found, tokens and time.
2. **With Groq:** compare old and new on about 10 questions: the ones where neighbours rescued evidence, plus some simple lookups as controls. At 2 to 9 requests each, expect 40 to 180 requests, so probably two days.
3. **Then** compare 0, 1 and 2 live, only if the new tool is actually used.

| Measure | Today | Accept the new version if |
| --- | --- | --- |
| Evidence within reach | 106 of 121, or 115 with neighbours | At least 115 |
| Neighbour reads in live runs | 0 of 21 calls | Used on at least half the questions that need it |
| Correct answers, checked by hand | Measure in phase 3 | More than before, and no new wrong ones |
| Tokens and seconds per question | Measure in phase 3 | At most 10% higher on the simple lookups |
| Questions ended by a tool error | Reproduced | None |

The thresholds are suggestions. Ten questions can show a large effect, not a small one.

**Evidence that neighbours rescued,** for choosing the questions:

| Filing | What was needed | The evidence is |
| --- | --- | --- |
| Apple 2025 | R&D expense | Before, under another heading |
| Amazon 2023 | Net sales by segment | After |
| Amazon 2024 | Net sales by segment | After |
| NVIDIA 2024 | What drove Data Center demand | After |
| NVIDIA 2025 | How concentrated its customers are | Before |
| Alphabet 2025 | Investment plans | After, under another heading |
| Apple 2025 | Net sales by region | After one result, and before another |
| NVIDIA 2025 | Revenue by country | Before |
| NVIDIA 2025 | Effect of export controls on sales to China | Before |

### 7. What not to build yet

- **Parent chunks or re-chunking:** section expansion showed no gain, and it would mean embedding everything again.
- **Automatic expansion:** too many tokens on the free plan.
- **A new index or cache:** the query already takes 0.33 ms.
- **An AI-chosen window size without limits:** a default of 1 and a maximum of 2 is enough.
- **An AI judge for answers:** checking 10 by hand is cheaper and more reliable.

## Open questions

For the user:

1. **When should this happen?** The checklist says to finish Phase 7 first, and wrong claims without figures are [still open there](grounding.md#what-is-left-to-decide). Recommended: phases 0 and 1 of this plan now, and phase 2 after Phase 7 closes.
2. **Does the project stay on Groq's free plan?** A larger limit would make automatic neighbours (option C) worth another look.
3. **May phase 3 use up to 180 Groq requests over two days?**
