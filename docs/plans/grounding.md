# Grounding plan: block answers that their sources do not support

Written 2026-12-24 for the Grounding part of Phase 7 in the [checklist](../todo.md#grounding). The checklist tracks progress; this file explains how to build it. **Nothing here is built yet**, apart from [the test case](#the-saved-test-case).

## Goal

Compare every finished answer with the passages that the agent was shown, before anyone sees it. An answer that fails is corrected or replaced by a clear message. The client's rule is that a confident wrong answer is worse than no answer.

The check is ordinary Python code. It uses no LLM, network or database.

## Decisions

### Agreed with the user on 2026-12-24

1. **Citations:** each one must point to a passage that the agent was shown for this question.
2. **Figures:** each one must be in the passage cited for it, or be marked as calculated.
3. **Quotes:** analysts see the passage's real text, not the model's quote. Quotes do not have to be exact, because that would have rejected a correct answer ([below](#what-the-live-answers-showed)).
4. **No Groq calls while building.** Ask the user before sending any live question.

### To settle with the user before building

Each has a suggestion, but none is agreed.

| Question | Suggestion |
| --- | --- |
| How does the model mark a calculated figure? | The word "calculated" next to it, or in the heading of its table column. It is easy for the model, and analysts see it too |
| Which numbers count as figures? | Amounts and percentages. Not years, passage IDs, or names such as "10-K" and "Item 7" |
| May the model round, such as "$34.6 billion" for "$34,550 million"? | Yes, if the passage's figure rounds to exactly what the answer says |
| What happens when an answer fails? | Tell the model what is wrong and let it correct the answer once. If that fails too, the user gets an `AssistantError` |
| When may an answer have no citations? | Only if it has no figures and says that the filings do not answer the question |
| What does the `quote` field become? | Remove it, if nothing uses it any more. It costs output tokens |

A correction costs a request. `ANSWER_REQUESTS` in `backend/app/assistant/groq_limits.py` keeps two for the answer, and the second is already the spare for a response that Groq rejects. Decide whether to keep three.

## What the live answers showed

From the brief's Amazon question, answered on 2026-12-24:

- **All 30 cited figures are in the exact passage cited**, in the right row and year.
- **The 15 margins are calculated correctly, but not marked as calculated.** Under decision 2 this answer fails until they are, so the instructions need to ask for it more clearly.
- **None of the 6 quotes is in its passage word for word.** They skip table columns, often without a mark, and one changes the order of the rows.
- **The model uses unusual characters:** a non-breaking hyphen (U+2011) in `2021‑2025`, a narrow space (U+202F) and a curly apostrophe. Normalise them before comparing.
- **Losses are in brackets,** such as `(924)`. The filing may put a dollar sign or a space in between: `$ (924)`.
- **In a table, the ID follows each figure in the same cell:** `18,532 [P1]`. In a sentence, it comes after the claim.

## Build order

### Step 1: The check itself

- `backend/app/grounding/validator.py`: a function that takes the answer and the passages, and returns a list of problems. It must not import Pydantic AI.
- Problems to find: an ID that was never shown, an ID in the text that is missing from `citations` or the other way round, a figure that is not in its cited passage, a figure with neither a citation nor a mark, and an answer with no citations that does not say so.

**Check:** in the saved answer, the 30 cited figures pass and the 15 margins are reported. With the margins marked as calculated, there are no problems. Each of these mistakes, planted one at a time, is found: a changed digit, a wrong ID, two citations swapped, a missing minus sign or brackets, and a removed citation.

### Step 2: Connect it to the agent

- Run it on every answer in `backend/app/assistant/agent.py`, for example with Pydantic AI's `output_validator`, which can send the problems back to the model.
- Ask for the mark on calculated figures in `instructions.md` and in the descriptions in `outputs.py`.
- Update `print_answer` in `backend/evals/ask.py`. It has its own check for unknown passage IDs, which the validator replaces.

**Check:** with a stand-in model, a wrong answer is corrected on the second try, and one that stays wrong gives an `AssistantError`.

### Step 3: Try it with Groq, with the user's permission

- Add questions that must be refused: outside the corpus, stock picks, and "did AI improve margins?".
- Ask the refusal questions and the brief's 10 questions, and check every answer by hand with the user.
- Plan it over about two days. The Amazon question took 7 requests and about 29,000 tokens. Groq allows 100 requests a day, and its docs list 200,000 tokens a day, which is about 7 such questions.

**Done when:** all 10 brief questions are checked by hand, with no invented facts and correct refusals.

## The saved test case

`backend/tests/grounding/amazon_answer.json` holds the real Amazon answer: the question, the answer, its citations, and all 24 passages that the agent was shown, by ID. The fast tests can therefore use it without the database or Groq.

The answer was copied from the output of `ask.py`. The passages come from repeating the same searches the same day, and their IDs, years and pages match the log of the live run. No test uses the file yet.

## Known limits

- **The check proves that a figure is in the passage, not that it means what the answer says.** A table often has several years side by side, so the right number for the wrong year or segment would pass. Checking rows and columns is a possible later step.
- **Claims without figures are not checked,** beyond needing a citation. "Sales fell because of lower demand" passes whatever its passage says.
- For both, analysts still need to open the passage, which Phase 8 makes one click.
