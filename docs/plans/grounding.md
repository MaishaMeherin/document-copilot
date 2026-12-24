# Grounding plan: block answers that their sources do not support

Written 2026-12-24 for the Grounding part of Phase 7 in the [checklist](../todo.md#grounding). The checklist tracks progress; this file explains how to build it. **Steps 1 and 2 are built and tested.** Step 3, trying it with Groq, has started. Its first answer led to the [check of calculations](#the-check-of-calculations). That check found a wrong margin in the next answer, but [the correction did not fit](#a-correction-that-did-not-fit), so the user got no answer. Two rules that [refused correct answers](#correct-answers-that-were-refused) were changed after that. [What to do about corrections that do not fit](#next-avoid-corrections-that-do-not-fit) is next.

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
| How does the model mark a calculated figure? | The word "calculated" right after it, as in "29.8% (calculated)", or in its table's column heading or row label. Since the first live answer, the calculation is needed too, and is repeated ([below](#the-check-of-calculations)). Since the change [below](#correct-answers-that-were-refused), the mark may also come later in the same sentence, if a calculation gives exactly that figure |
| Which numbers count as figures? | All except years, dates, passage IDs, names such as "10-K" and "Windows 11", and whole numbers up to 10 without a unit |
| May the model round, such as "$34.6 billion" for "$34,550 million"? | Yes, if the passage's figure rounds to exactly what the answer says. The unit must be right too |
| When may an answer leave out the minus sign or brackets? | When its words give the direction: "a loss of $924 million", "spent $131.8 billion". Filings also put ordinary spending in brackets, so a stricter rule would reject correct answers about capital expenditures. The usual expense rows, such as R&D, need no such words ([below](#correct-answers-that-were-refused)) |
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

**How much room:** the request for a correction is brought down to 6,000 tokens (`CORRECTION_TOKENS`), which leaves 2,000 for the new answer. The live Amazon answer took 1,726 with its reasoning, and calculations add about 20 each. It was 1,000 at first, as for other answers, until a test with calculations went over 8,000.

With the saved Amazon answer after six searches, all six passages that it does not cite were removed, together 1,406 tokens. The six that it cites stayed, so 6,000 was not reached. By our estimate, the request for the correction was 6,732 tokens, and 7,826 with the new answer and its 15 calculations, but without any reasoning.

What can still go wrong:

- **The right passage may be gone,** if the answer cited a wrong one. The model can only search for it again if it has tool calls left.
- **Everything may be cited.** Then nothing can be removed. If Groq refuses the request, the user is told to ask a narrower question. [This happened live.](#a-correction-that-did-not-fit)
- **The new answer may bring the total over 8,000,** because the model also reasons, with about 1,000 tokens for the Amazon answer. That is probably allowed. Groq's [docs](https://console.groq.com/docs/rate-limits) do not say what counts. In a [report from another project](https://meta.discourse.org/t/ai-exceeds-llm-token-thresholds-randomly-and-unpredictably/402334), a request with the same limit was accepted after its maximum output was lowered, so Groq seems to count that maximum. We do not set one. Not tested.
- **Groq may reject the correction too.** The model then writes it again, with the rejected one still in the conversation. In the same test, that request was 7,860 tokens, and 8,954 with the new answer.

### Step 3: Try it with Groq, with the user's permission

- Add questions that must be refused: outside the corpus, stock picks, and "did AI improve margins?".
- Ask the refusal questions and the brief's 10 questions, and check every answer by hand with the user.
- Plan it over about two days. The Amazon question took 7 requests and about 29,000 tokens the first time, and 2 requests and 8,609 tokens the second. Groq allows 100 requests a day, and its docs list 200,000 tokens a day, which is about 7 questions like the first.

**Progress:** 1 of the brief's 10 questions, asked twice, and none of those that must be refused. Its second try gave no answer.

- **Amazon (number 2), first try, on 2026-12-24:** passed the check on the first try, in 2 requests and 8,609 tokens. The 15 operating incomes and the conclusion are right. All 15 margins are marked, but **two are 0.1 points too high**: AWS had 27.1% in 2023 and 37.0% in 2024, not 27.2% and 37.1%. The answer also leaves out the net sales it used, although the instructions ask for the figures behind a calculation. The correction was not needed.
- **Amazon, second try, the same day, with the check of calculations:** no answer. The check found one wrong margin, and Groq refused the request to correct it ([below](#a-correction-that-did-not-fit)). It took 8 responses, 35,589 tokens and about 5 minutes.

#### The check of calculations

Built on 2026-12-24, after the Amazon answer above. The user decided that the model also gives the figures behind each calculation, and that the check repeats it. Before that, a mark was simply trusted.

- **The model** fills the new field `calculations`, with one line for each: `24,631 / 90,757 = 27.1% [P5]`. It comes before `answer`, so that the model works them out first.
- **The check** is in `backend/app/grounding/calculations.py`. The figures must be in the passages cited, the arithmetic must be right, and each marked figure must be the result of a line. The [README](../../backend/app/grounding/README.md#calculations) has the rules.
- **A wrong one is sent back with the right result,** such as "it is 27.1%, not 27.2%". It uses the same single correction as the other problems.
- **The text no longer has to show the figures used,** because the lines do. `ask.py` prints them, and Phase 8 should show them in the chat.

A simpler check was considered: looking for any two figures in the passage that give the result. Within the same year's column it would have caught these two margins, but it would accept 17 of 30 margins that are 0.1 points off, because other figures happen to give them.

**Result:** passed with a stand-in model. With Groq, the model gave all 12 calculations in the right form on its first try.

- In the second Amazon answer, exactly the two wrong margins are reported, with the right values. Once they are corrected, there are no problems.
- In one-off trials on that answer, all 1,701 ways to change one digit of a calculation were found, and all 30 margins that are 0.1 points off.
- The code was broken on purpose in 46 ways, and each made at least one test fail. Four did not at first, which showed four missing tests.
- `ask.py` was run on the live filings with a stand-in model. A wrong growth rate was corrected, and one that stayed wrong gave the message.

**Cost:** about 300 tokens for 15 calculations, and about 170 more for the instructions and the tool in every request.

#### A correction that did not fit

The Amazon question's second try, on 2026-12-24, by our estimate:

| Part of the request for the correction | Tokens |
| --- | --- |
| Conversation, as Groq counted it | 6,964 |
| The answer that failed | 958 |
| The model's reasoning for it, which is sent back too | 1,089 |
| The problem | 92 |
| Total | 9,103 |

- **The check was right.** The model gave International's margin in 2024 as 2.6%. It is 2.7% (3,792 / 142,906 = 2.653%). The other 11 margins were right.
- **Nothing could be removed,** because the answer cited all nine passages that the model still saw.
- **Leaving out the reasoning for that answer is not enough:** the request would still be about 8,014 tokens. Earlier reasoning takes about 780 more.
- **Rounding mistakes are common:** 2 of 15 margins in one answer and 1 of 12 in the next. Each one needs a correction, which costs as much as the longest request.
- **The answer had other faults, which the check cannot see.** It said that the other segments were profitable in 2023 to 2025, although its own table has a loss for International in 2023. It also found no net sales for 2025, because five passages for that year did not fit.
- **Groq also rejected two responses.** One was again a search with `Item 8` as the section, so the warning in the tool's description does not prevent it. The other was empty.
- **Not known:** the numbers in Groq's refusal, because the app does not log them.

#### Correct answers that were refused

**Fixed on 2026-12-24**, with two rule changes that the user approved ([below](#the-two-rule-changes)). What follows first is how it was before.

Found on 2026-12-24 with `backend/notebooks/research_pipeline.ipynb`. **Two questions that need a calculation gave no answer in three live runs.** The first run's output was not kept. In the other two, the check refused figures that are right:

| Question | Requests, tokens | Wrongly refused |
| --- | --- | --- |
| How did Apple's R&D change from fiscal 2024 to 2025, and what share of net sales was it? | 3, 14,216 | Both calculations, and $34,550 million |
| How much did Apple's Services net sales grow from fiscal 2024 to 2025, and what share of net sales were they? | 3, 9,791 | 26.2%, the only problem left after the correction |

The first answer to the R&D question also had a real fault: 10.1% without a mark or a calculation. Its correction left that figure out.

Both causes were then reproduced without Groq, with the real passages:

**1. The mark had to be directly after the figure.** The model often writes it at the end of the sentence:

| Answer, with `109,158 / 416,161 = 26.2% [P6]` in `calculations` | Result |
| --- | --- |
| Services were 26.2% (calculated) of total net sales in fiscal 2025 [P6]. | Passes |
| Services were 26.2% of total net sales in fiscal 2025 (calculated) [P6]. | Refused |

The problem that the model gets says "write (calculated) after it". It had done that, so it could not tell what to change.

**2. An expense in brackets could not be used in a calculation.** Apple's segment table (fiscal 2025, page 47) has R&D as `(34,550)`:

| Calculation | Result |
| --- | --- |
| `34,550 / 416,161 = 8.3%` | Refused: "34,550 is not in P4", because the check reads it as negative |
| `(34,550) / 416,161 = 8.3%` | Refused: "it is -8.3%, not 8.3%" |

- **No way of writing it passed** with the positive share that an analyst expects. The first message asks for the brackets, and so leads to the second.
- **The same happened with** "Selling and marketing" and "General and administrative", which are not in the list `SPENDING` in `figures.py`, and with "Cost of sales". "Cost" is in the list, but "sales" comes after it, and the last word counts.
- **In a sentence it depended on the words before it.** "R&D expense was $34,550 million" passes. "8.3% of net sales ($34,550 million of $416,161 million)" does not, because "sales" is the last word that gives a direction.

##### The two rule changes

The user approved both on 2026-12-24:

- **The mark** counts anywhere later in the same sentence, if a line in `calculations` gives exactly that figure. Exactly means not rounded further: with a line that gives 3,180, "$3.18 billion" passes and "$3.2 billion" does not. A mark directly after the figure still allows rounding. The reason is that a later mark may belong to another figure.
- **The usual expense rows** count as spending when their amount is in brackets: R&D, cost of sales or revenue, selling (or sales) and marketing, and general and administrative. `34,550 / 416,161`, `(34,550) / 416,161` and "8.3% of net sales ($34,550 million of $416,161 million)" all pass. A real loss, such as `(924)` for operating income, is still refused as a positive figure.

The [README](../../backend/app/grounding/README.md#expenses-in-brackets) has the rules with examples.

**Tested without Groq:**

- The sentences above were added as failing tests first. No existing test had to change.
- The three saved Amazon answers give the same results as before. So do 6,963 copies of them with one planted mistake each: a changed digit, or a sign or citation taken out. The old and the new code were compared on all of them. Two messages to the model are worded differently.
- In the 25 filings, only two kinds of rows are affected: 60 amounts in Apple's segment tables, and 7 of Amazon's percentage changes, such as `(4)`. "Rose 4%" is still refused for those.
- The new code was broken on purpose in 30 ways, and each made at least one test fail. At first, 8 of 32 did not. Two of those showed conditions that were not needed, which were removed, and six showed missing tests.

**With Groq,** both questions got an answer, each after one correction. Every figure was checked against the cited pages, and is right:

| Question | Requests, tokens | Answer |
| --- | --- | --- |
| Apple's R&D | 3, 14,170 | $31.4 billion to $34.6 billion, $3.2 billion more. 8.0% of net sales in 2024, and 8.3% in 2025 |
| Apple's Services | 4, 10,781 | $96,169 million to $109,158 million, $12,989 million more. 24.6% of net sales in 2024, and 26.2% in 2025 |

- **The R&D answer needed both changes.** The old rules find four problems in it. The Services answer would have passed the old rules too, because its marks came directly after the figures.
- **Both first answers were sent back.** The first one about R&D had figures in its text without a citation or mark. The first one about Services was right, with three right calculations, but had no "(calculated)" anywhere. That costs a request, and is not covered by the two changes. If the [program fills in the results](#next-avoid-corrections-that-do-not-fit), it can also write the mark.
- **Groq rejected one response** to the Services question, which was empty. The spare request covered it.

**What did work with Groq, for the first time:** the request for a correction was accepted both times, and the model did change its answer. A question about buying NVIDIA stock was declined with `answered` set to false, in each of two runs. A question without a calculation passed on the first try, in 2 requests and 4,714 tokens.

#### Next: avoid corrections that do not fit

**Suggested on 2026-12-24, and not confirmed by the user yet.** They want to start this in a new session. It needs no Groq calls: use a stand-in model and the [saved answer](#the-saved-test-cases) whose correction was refused.

1. **Let the program do the arithmetic.** The model writes only `24,631 / 90,757` and where the result goes in the text, and the program fills it in. Rounding mistakes are then impossible, and this answer would not have needed a correction.
   - `check_calculation` in `calculations.py` already finds the exact result, and `describe_value` writes it. What is missing is a name for each calculation, such as `C1`, and putting its result in the text before the answer is checked and returned.
   - To settle with the user: how the model says that the result is a percentage, an amount or a ratio, and how many decimals it gets.
2. **Leave the model's earlier reasoning out of the request for a correction,** for the other mistakes. This request would then have been about 7,240 tokens.
   - Pydantic AI sends each `ThinkingPart` back as text. `remove_passages` in `context.py` already changes the messages before each request, so it can leave them out there.
   - Do it only for corrections at first. Between searches, the model may need its earlier reasoning.
3. **Log what Groq says when it refuses a request.** `answer_question` in `agent.py` turns the error with status 413 into a message for the user, and its `body` is lost. It would show what Groq counts.
4. **Accept `Item 8` as a section.** Groq compares the call with the list of allowed names, and rejects it before our code runs. If `section` were plain text, the tool could translate it. This cost one request in two of the three Amazon runs.

##### What to build to finish this phase

**Recommended on 2026-12-24, after the live runs above, and not confirmed by the user yet.** The aim is to close Phase 7 with as little new work as possible.

- **Instead of 1: let the program repair small slips.** The model keeps writing its calculations as it does now, so nothing about the prompt or the format has to be settled. The program changes the answer only in two cases, and logs each change:
  - **The last digit is one off,** as in 27.2% for 27.1%. It puts the right result in the line and at the marked figure. All three wrong margins seen so far were like this.
  - **The mark is missing,** but the figure is exactly the result of a right calculation. It adds "(calculated)". This was the only fault in the first answer about Apple's Services.
  - Anything else still goes back to the model, such as a result that is further off or a figure that is not in its passage. The repaired answer goes through the whole check again.
- **Build 2, 3 and 4 as they are.** They are small. 2 is the one that makes a correction fit.
- **Then ask the 10 brief questions,** and one outside the filings. A right answer, a partial one that says what is missing, and a clear message instead of an answer all count as safe. An invented or wrong statement does not. Questions 6 and 9 cover all five companies, and may be too large for Groq's free plan. If so, write that down as a limit, and do not build around it.
- **Leave everything else for later,** such as checking rows and columns, and the [faster search](retrieval.md#searching-faster).

**Check:** with the saved answer, no correction is needed for the margin. With another mistake planted in it, the request for the correction is under 8,000 tokens, although every passage is cited.

**Done when:** all 10 brief questions are checked by hand, with no invented facts and correct refusals.

## The saved test cases

`backend/tests/grounding/amazon_answer.json` holds the first real Amazon answer: the question, the answer, its citations, and all 24 passages that the agent was shown, by ID. The fast tests can therefore use it without the database or Groq.

The answer was copied from the output of `ask.py`. The passages come from repeating the same searches the same day, and their IDs, years and pages match the log of the live run.

`backend/tests/grounding/amazon_wrong_margins.json` holds the second one, with its two wrong margins and the three passages that it cites, saved in the same way.

The `calculations` in both files are not from the model, which was not asked for them yet. They were made from each answer's own figures, and the net sales of the second from the first.

`backend/tests/grounding/amazon_refused_correction.json` holds the third one, whose [correction did not fit](#a-correction-that-did-not-fit), with the nine passages that it cites. Its `calculations` are the model's own. The answer comes from the log line `answer_failed_check`, and the passages from repeating two of its searches. The check reports the same problem as in the live run.

## Known limits

- **A mark in the same sentence can cover a wrong figure,** if that figure is exactly the result of a calculation. A rounded one is not enough: "Net sales grew 10%, and R&D grew 10.1% (calculated)" is refused if net sales did not grow 10%.
- **A calculation may use the wrong figures.** If they are in the cited passage and the arithmetic is right, it passes, even for another year or segment.
- **One calculation can cover two figures.** If two margins are both 2.9%, a line for one is enough.
- **Whole numbers up to 10, and 100, count as part of the formula.** An amount of 5 in a table in millions is therefore read as 5, and the calculation is reported as wrong.
- **The minus sign depends on a list of words** in `figures.py`, such as "loss", "fell" and "spent". An answer that uses another word is sent back once for nothing. If that happens in step 3, add the word. The usual expense rows no longer depend on it, but others still do, such as "Other corporate expenses, net".
- **A plain number after a capitalised word counts as a name,** like "Windows 11", if it has at most three digits. "AWS 924" in a sentence is therefore not checked, but "$924", "924 million" and table cells are.
- **The check proves that a figure is in the passage, not that it means what the answer says.** "Wearables grew 4%" passes if iPhone did, in the same table. A table often has several years side by side, so the right number for the wrong year or segment would pass. Checking rows and columns is a possible later step.
- **Claims without figures are not checked,** beyond needing a citation. "Sales fell because of lower demand" passes whatever its passage says. An answer can even contradict its own table, which [happened live](#a-correction-that-did-not-fit).
- For the last two, analysts still need to open the passage, which Phase 8 makes one click.
