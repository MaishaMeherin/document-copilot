# Grounding plan: block answers that their sources do not support

Written 2026-12-24 for the Grounding part of Phase 7 in the [checklist](../todo.md#grounding). The checklist tracks progress; this file explains how to build it. **Steps 1 and 2 are built and tested,** with a stand-in model. Step 3, trying it with Groq, is next.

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
| What does the `quote` field become? | It was removed in step 2. In the Amazon answer, the quotes were about a third of the output tokens |
| How is there room for a correction? | Passages that the answer does not cite are removed, oldest first, and only if needed ([below](#room-for-a-correction)) |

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

### Step 2: Connect it to the agent (done on 2026-12-24)

- **The check runs on every answer:** `check_answer` in `backend/app/assistant/agent.py`, an `output_validator`. It sends the problems back to the model as the result of its `final_result` call.
- **One correction, and a spare for Groq:** `ANSWER_REQUESTS` is 3 and the request limit 9, in `backend/app/assistant/groq_limits.py`. `retries={"output": 2}` alone would allow two corrections, so `has_failed_check` in `DocumentAgentDeps` allows only one.
- **A clear message** when the corrected answer fails too: it did not match the filings, so it is not shown.
- **Room for the correction:** `make_room` in `backend/app/assistant/context.py` ([below](#room-for-a-correction)).
- **The model is told the rules** in `instructions.md`, `outputs.py` and the problems themselves: when to write "(calculated)", and when to set `answered` to false.
- **`quote` is gone.** `ask.py` prints the start of the passage instead, and no longer checks the IDs itself.

If tool calls are left, the model may also search again before it corrects its answer.

**Result:** passed, in `backend/tests/assistant/`:

- A wrong answer is corrected on the second try, and one that stays wrong gives an `AssistantError`.
- A rejection by Groq, or a malformed answer, does not use up the correction, in either order.
- The saved Amazon answer, after six searches, is corrected with no request over 8,000 tokens.
- The code was also broken on purpose in 22 ways, and each made at least one test fail.

`ask.py` was also run on the live filings with a stand-in model. A wrong digit was corrected, and a wrong passage ID in the correction gave the message.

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

So a correction does not always fit, even without quotes. The user decided on 2026-12-24: before asking for one, remove passages that the answer does not cite, oldest first, until it fits. If there is room, nothing is removed.

With the saved Amazon answer after six searches, four passages, together 993 tokens, were removed, and the six that it cites stayed. By our estimate, the request for the correction was 6,891 tokens, and 7,647 with the new answer.

What can still go wrong:

- **The right passage may be gone,** if the answer cited a wrong one. The model can only search for it again if it has tool calls left.
- **Everything may be cited.** Then nothing can be removed. If Groq refuses the request, the user is told to ask a narrower question.
- **The model may write more than we assume.** Its live Amazon answer took 1,726 tokens with its reasoning, and `REQUEST_TOKENS` leaves 1,000. We do not know whether Groq counts them when it decides to refuse a request.
- **Groq may reject the correction too.** The model then writes it again, with the rejected one still in the conversation. In the same test, that request was 7,681 tokens, and 8,437 with the new answer. We do not know whether Groq refuses that, because the request itself is under 8,000.

### Step 3: Try it with Groq, with the user's permission

- Add questions that must be refused: outside the corpus, stock picks, and "did AI improve margins?".
- Ask the refusal questions and the brief's 10 questions, and check every answer by hand with the user.
- Plan it over about two days. The Amazon question took 7 requests and about 29,000 tokens the first time, and 2 requests and 8,609 tokens the second. Groq allows 100 requests a day, and its docs list 200,000 tokens a day, which is about 7 questions like the first.

**Progress:** 1 of the brief's 10 questions, and none of those that must be refused.

- **Amazon (number 2), on 2026-12-24:** passed the check on the first try, in 2 requests and 8,609 tokens. The 15 operating incomes and the conclusion are right. All 15 margins are marked, but **two are 0.1 points too high**: AWS had 27.1% in 2023 and 37.0% in 2024, not 27.2% and 37.1%. The answer also leaves out the net sales it used, although the instructions ask for the figures behind a calculation. The correction was not needed, so it is still untried with Groq.
- **Not decided: how to check calculations.** Looking for any two figures in the passage that give the result is not enough. Within the same year's column it would have caught these two, but it would accept 17 of 30 margins that are 0.1 points off, because other figures happen to give them. Suggestion: the model also returns the figures behind each calculation, and the check repeats it.

**Done when:** all 10 brief questions are checked by hand, with no invented facts and correct refusals.

## The saved test case

`backend/tests/grounding/amazon_answer.json` holds the real Amazon answer: the question, the answer, its citations, and all 24 passages that the agent was shown, by ID. The fast tests can therefore use it without the database or Groq.

The answer was copied from the output of `ask.py`. The passages come from repeating the same searches the same day, and their IDs, years and pages match the log of the live run.

## Known limits

- **A mark is trusted.** A wrong figure marked as calculated passes. This happened live, with 2 of 15 margins ([step 3](#step-3-try-it-with-groq-with-the-users-permission)).
- **The minus sign depends on a list of words** in `figures.py`, such as "loss", "fell" and "spent". An answer that uses another word is sent back once for nothing. If that happens in step 3, add the word.
- **A plain number after a capitalised word counts as a name,** like "Windows 11", if it has at most three digits. "AWS 924" in a sentence is therefore not checked, but "$924", "924 million" and table cells are.
- **The check proves that a figure is in the passage, not that it means what the answer says.** "Wearables grew 4%" passes if iPhone did, in the same table. A table often has several years side by side, so the right number for the wrong year or segment would pass. Checking rows and columns is a possible later step.
- **Claims without figures are not checked,** beyond needing a citation. "Sales fell because of lower demand" passes whatever its passage says.
- For the last two, analysts still need to open the passage, which Phase 8 makes one click.
