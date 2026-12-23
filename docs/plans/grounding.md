# Grounding plan: block answers that their sources do not support

Written 2026-12-24 for the Grounding part of Phase 7 in the [checklist](../todo.md#grounding). The checklist tracks progress; this file explains how to build it. **Step 1 is built and tested.** It is not connected to the agent yet, which is step 2.

## Goal

Compare every finished answer with the passages that the agent was shown, before anyone sees it. An answer that fails is corrected or replaced by a clear message. The client's rule is that a confident wrong answer is worse than no answer.

The check is ordinary Python code. It uses no LLM, network or database.

## Decisions

### Agreed with the user on 2026-12-24

1. **Citations:** each one must point to a passage that the agent was shown for this question.
2. **Figures:** each one must be in the passage cited for it, or be marked as calculated.
3. **Quotes:** analysts see the passage's real text, not the model's quote. Quotes do not have to be exact, because that would have rejected a correct answer ([below](#what-the-live-answers-showed)).
4. **No Groq calls while building.** Ask the user before sending any live question.

### Settled with the user before building, also on 2026-12-24

| Question | Decision |
| --- | --- |
| How does the model mark a calculated figure? | The word "calculated" right after it, as in "29.8% (calculated)", or in its table's column heading or row label. The arithmetic is not checked |
| Which numbers count as figures? | All except years, dates, passage IDs, names such as "10-K" and "Windows 11", and whole numbers up to 10 without a unit |
| May the model round, such as "$34.6 billion" for "$34,550 million"? | Yes, if the passage's figure rounds to exactly what the answer says. The unit must be right too |
| When may an answer leave out the minus sign or brackets? | When its words give the direction: "a loss of $924 million", "spent $131.8 billion". Filings also put ordinary spending in brackets, so a stricter rule would reject correct answers about capital expenditures |
| What happens when an answer fails? | Tell the model what is wrong and let it correct the answer once. If that fails too, the user gets an `AssistantError`. Three requests are kept for the answer instead of two, so at most 9 per question |
| When may an answer have no citations? | Only if it has no figures and the model sets the new field `answered` to false, because the filings do not answer the question or it must decline |
| What does the `quote` field become? | It is removed in step 2. In the Amazon answer, the quotes were about a third of the output tokens |

## What the live answers showed

From the brief's Amazon question, answered on 2026-12-24:

- **All 30 cited figures are in the exact passage cited**, in the right row and year.
- **The 15 margins are calculated correctly, but not marked as calculated.** Under decision 2 this answer fails until they are, so the instructions need to ask for it more clearly.
- **None of the 6 quotes is in its passage word for word.** They skip table columns, often without a mark, and one changes the order of the rows.
- **The model uses unusual characters:** a non-breaking hyphen (U+2011) in `2021‑2025`, a narrow space (U+202F) and a curly apostrophe. Normalise them before comparing.
- **Losses are in brackets,** such as `(924)`. The filing may put a dollar sign or a space in between: `$ (924)`.
- **In a table, the ID follows each figure in the same cell:** `18,532 [P1]`. In a sentence, it comes after the claim.

## Build order

### Step 1: The check itself (done on 2026-12-24)

- `backend/app/grounding/validator.py`: `find_problems` takes the answer and the passages, and returns a list of problems. It must not import Pydantic AI.
- `backend/app/grounding/figures.py`: finds the numbers in a text, with their unit, sign, citation and mark.
- `answered` in `backend/app/assistant/outputs.py`. It is true unless the model says otherwise. The model already sees its description, but this is not tested live.
- `backend/app/grounding/README.md`: how the check works, its rules, and examples.
- Problems it finds: an ID that was never shown, an ID in the text that is missing from `citations` or the other way round, a figure that is not in its cited passage, a figure with neither a citation nor a mark, and an answer with no citations that does not say so.

**Check:** in the saved answer, the 30 cited figures pass and the 15 margins are reported. With the margins marked as calculated, there are no problems. Each of these mistakes, planted one at a time, is found: a changed digit, a wrong ID, two citations swapped, a missing minus sign or brackets, and a removed citation.

**Result:** passed, in `backend/tests/grounding/test_validator.py`. The code was also broken on purpose in 29 ways, and each made at least one test fail. Beyond the tests, in one-off trials whose scripts were not kept:

- In the saved answer, all 1,386 ways to change one digit of a cited figure were found, and so were all 30 removed citations. Of 150 wrong IDs, 135 were found. The other 15 are not mistakes, because the figure is in that passage too.
- 1,282 figures from the tables of the filings, each written as an answer, were all accepted. After changing one digit, 16 of them (1.2%) still passed, because the passage had that number somewhere else.

### Step 2: Connect it to the agent

**This is next.** It needs no Groq calls: use a stand-in model, as in `backend/tests/assistant/test_agent.py`. Do the parts in this order, so that the tests pass after each one.

1. **Run the check on every answer** in `backend/app/assistant/agent.py`. A Pydantic AI `output_validator` that raises `ModelRetry` with the problems sends them back to the model as the result of its `final_result` call.
2. **Allow one correction, and keep a spare for Groq:**
   - In `backend/app/assistant/groq_limits.py`, raise `ANSWER_REQUESTS` to 3 and the request limit to 9. The searches stay at 6.
   - Set `retries={"output": 2}` on the agent. The default of 1 is shared by failed checks and by malformed `final_result` calls, so one of each would end the run.
   - With 2, a model that Groq never rejects would get two corrections. The decision is one, so count the failed checks, for example in `DocumentAgentDeps`.
3. **Give the user a clear message** when the corrected answer fails too. Today it would be "The model gave no usable answer, after at most 6 searches", which is not what happened.
4. **Make room for the correction** ([below](#room-for-a-correction)).
5. **Tell the model the rules** in `instructions.md` and in the descriptions in `outputs.py`: write "(calculated)" after a calculated figure or in its heading, and set `answered` to false when the filings do not answer or it must decline. The problem for a figure that is not in its cited passage should mention the mark too. Now it does not, and in a sentence a calculated figure often stands beside a citation.
6. **Remove `quote`** from `outputs.py`, `instructions.md`, `ask.py`, the tests and [architecture.md](../architecture.md). Let `ask.py` print the start of the passage instead.
7. **Let `ask.py` use the check.** `print_answer` has its own test for unknown passage IDs, which `find_problems` replaces.

**Check:** with a stand-in model, a wrong answer is corrected on the second try, one that stays wrong gives an `AssistantError`, and a rejection by Groq in between does not use up the correction. No request is over 8,000 tokens.

How the retries work was tried with a stand-in model on 2026-12-24:

| The model's answers | Default retries | `retries={"output": 2}` |
| --- | --- | --- |
| Wrong, then right | Works | Works |
| A tool that does not exist, wrong, right | Works | Works |
| Malformed `final_result`, wrong, right | Fails | Works |
| Wrong, wrong, right | Fails | Works, which is one correction too many |

#### Room for a correction

Groq refuses a request over 8,000 tokens. The request for a correction holds the conversation, the first answer and the problems, and needs room for the new answer. The conversation may already take 7,000 (`REQUEST_TOKENS`). With an answer like Amazon's, by the app's own estimate:

| Part | Tokens |
| --- | --- |
| Conversation, at most | 7,000 |
| First answer, without quotes | 747 (1,108 with) |
| Problems, for the 15 margins | 259 |
| New answer | 747 |
| Total | 8,753 |

So a correction does not always fit, even without quotes. Suggestion, not decided or tried: before asking for one, remove passages that the answer does not cite, oldest first, until it fits. `remove_passages` in `backend/app/assistant/context.py` already takes everything out that is not in `deps.visible`. The six passages that the Amazon answer cites take only 2,759 tokens. The risk is a wrong passage ID, because the right passage may then be gone.

### Step 3: Try it with Groq, with the user's permission

- Add questions that must be refused: outside the corpus, stock picks, and "did AI improve margins?".
- Ask the refusal questions and the brief's 10 questions, and check every answer by hand with the user.
- Plan it over about two days. The Amazon question took 7 requests and about 29,000 tokens. Groq allows 100 requests a day, and its docs list 200,000 tokens a day, which is about 7 such questions.

**Done when:** all 10 brief questions are checked by hand, with no invented facts and correct refusals.

## The saved test case

`backend/tests/grounding/amazon_answer.json` holds the real Amazon answer: the question, the answer, its citations, and all 24 passages that the agent was shown, by ID. The fast tests can therefore use it without the database or Groq.

The answer was copied from the output of `ask.py`. The passages come from repeating the same searches the same day, and their IDs, years and pages match the log of the live run.

## Known limits

- **A mark is trusted.** A wrong figure marked as calculated passes. Recomputing it from the figures beside it is a possible later step.
- **The minus sign depends on a list of words** in `figures.py`, such as "loss", "fell" and "spent". An answer that uses another word is sent back once for nothing. If that happens in step 3, add the word.
- **A plain number after a capitalised word counts as a name,** like "Windows 11", if it has at most three digits. "AWS 924" in a sentence is therefore not checked, but "$924", "924 million" and table cells are.
- **The check proves that a figure is in the passage, not that it means what the answer says.** "Wearables grew 4%" passes if iPhone did, in the same table. A table often has several years side by side, so the right number for the wrong year or segment would pass. Checking rows and columns is a possible later step.
- **Claims without figures are not checked,** beyond needing a citation. "Sales fell because of lower demand" passes whatever its passage says.
- For the last two, analysts still need to open the passage, which Phase 8 makes one click.
