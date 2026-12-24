# Grounding plan: block answers that their sources do not support

Written 2026-12-24 for the Grounding part of Phase 7 in the [checklist](../todo.md#grounding). The checklist tracks progress; this file explains how to build it. **Steps 1 and 2 are built and tested, and so are the [repairs of small slips](#what-was-built-to-finish-this-phase) and [making a refused request smaller](#what-was-built-for-the-second-round).** Step 3, asking the brief's questions, **stopped at question 10 three times on 2026-12-24.** The [newest answer](#round-3-the-fixes-and-the-check-of-quotes) says that a filing links generative AI to better margins, which it does not. The other questions were not asked again. Later that day, two questions from the chat led to [more fixes](#two-questions-about-nvidia-from-the-chat). **The rest of the work is paused:** the frontend (Phase 8) is finished, so only the deploy (Phase 9) comes before [what is left](#what-is-left-to-decide).

## Goal

Compare every finished answer with the passages that the agent was shown, before anyone sees it. An answer that fails is corrected or replaced by a clear message. The client's rule is that a confident wrong answer is worse than no answer.

The check is ordinary Python code. It uses no LLM, network or database.

## Decisions

### Agreed with the user on 2026-12-24

1. **Citations:** each one must point to a passage that the agent was shown for this question. Since [round 3](#round-3-the-fixes-and-the-check-of-quotes), the model must also still see it.
2. **Figures:** each one must be in the passage cited for it, or be marked as calculated.
3. **Quotes:** analysts see the passage's real text, not the model's quote. Quotes do not have to be exact, because that would have rejected a correct answer ([below](#what-the-live-answers-showed)). Since [round 3](#round-3-the-fixes-and-the-check-of-quotes), words in quotation marks inside an answer are checked.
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
- `answered` in `backend/app/assistant/outputs.py`. It is true unless the model says otherwise. Seen to work with Groq since: a question about buying a stock was [declined with it set to false](#the-two-rule-changes).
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

**Progress:** [all 10 of the brief's questions were asked](#the-briefs-10-questions), and the last one had a wrong answer. Before that, the Amazon question was asked twice:

- **Amazon (number 2), first try, on 2026-12-24:** passed the check on the first try, in 2 requests and 8,609 tokens. The 15 operating incomes and the conclusion are right. All 15 margins are marked, but **two are 0.1 points too high**: AWS had 27.1% in 2023 and 37.0% in 2024, not 27.2% and 37.1%. The answer also leaves out the net sales it used, although the instructions ask for the figures behind a calculation. The correction was not needed.
- **Amazon, second try, the same day, with the check of calculations:** no answer. The check found one wrong margin, and Groq refused the request to correct it ([below](#a-correction-that-did-not-fit)). It took 8 responses, 35,589 tokens and about 5 minutes.

#### The check of calculations

Built on 2026-12-24, after the Amazon answer above. The user decided that the model also gives the figures behind each calculation, and that the check repeats it. Before that, a mark was simply trusted.

- **The model** fills the new field `calculations`, with one line for each: `24,631 / 90,757 = 27.1% [P5]`. It comes before `answer`, so that the model works them out first.
- **The check** is in `backend/app/grounding/calculations.py`. The figures must be in the passages cited, the arithmetic must be right, and each marked figure must be the result of a line. The [README](../../backend/app/grounding/README.md#calculations) has the rules.
- **A wrong one is sent back with the right result,** such as "it is 27.1%, not 27.2%". It uses the same single correction as the other problems.
- **The text no longer has to show the figures used,** because the lines do. `ask.py` prints them, and the chat shows them under the answer.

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
- **Both first answers were sent back.** The first one about R&D had figures in its text without a citation or mark. The first one about Services was right, with three right calculations, but had no "(calculated)" anywhere. That costs a request, and is not covered by the two changes. The program [adds such a mark itself](#what-was-built-to-finish-this-phase) since then.
- **Groq rejected one response** to the Services question, which was empty. The spare request covered it.

**What did work with Groq, for the first time:** the request for a correction was accepted both times, and the model did change its answer. A question about buying NVIDIA stock was declined with `answered` set to false, in each of two runs. A question without a calculation passed on the first try, in 2 requests and 4,714 tokens.

#### Next: avoid corrections that do not fit

Four suggestions were made on 2026-12-24. The user decided the same day:

| Suggestion | Decision |
| --- | --- |
| 1. The program does all the arithmetic, and fills the results in | No. Instead, it only [repairs two small slips](#what-was-built-to-finish-this-phase) |
| 2. Leave the model's earlier reasoning out of the request for a correction | Built |
| 3. Log what Groq says when it refuses a request as too large | Built |
| 4. Accept `Item 8` as a section | Built |
| [Faster search](retrieval.md#searching-faster) | Not then. Built in Phase 8: the index settings are sent once per search |

##### What was built to finish this phase

**The program repairs two small slips,** in `backend/app/grounding/repairs.py`, and logs each change as `answer_repaired`:

- **The last digit of a calculated result is one off,** as in 27.2% for 27.1%. It is corrected in the line and at the marked figure.
- **"(calculated)" is missing,** and the figure is exactly the result of a right calculation. The mark is added.

Everything else goes back to the model. The repaired answer goes through the whole check again, and if one problem is left, nothing is repaired. The [README](../../backend/app/grounding/README.md#small-slips-are-repaired) has the rules.

**The hard part is to know which figure is meant.** In the saved answer whose correction was refused, 2.6% is there twice: right for North America in 2021, and wrong for International in 2024. The program tells them apart by the citations in the cell, or by the other figures in the row. If it cannot, it does not repair.

**The other three:**

- **Reasoning:** `shorten_messages` in `context.py` leaves it out once an answer has failed the check. Between searches it stays. `make_room` counts it as room, so fewer passages have to go.
- **Groq's refusal:** the log line `request_too_large` has Groq's own words, with the size that it counted. They include the organisation's ID, so take that out before sharing a log.
- **Sections:** the tool takes any text, and `read_section` in `passages.py` understands names such as "Item 8" and "Risk Factors". For one that it does not know, the model is told the four names.

**Tested without Groq:**

- The saved answer whose correction was refused needs none for its margin. With another mistake planted in it, the request for the correction is 7,668 tokens by our estimate, although every passage is cited. **Groq counts more than we do,** so live it would probably still be refused ([below](#the-size-that-groq-counts)).
- In a one-off trial, 17,415 mistakes were planted in the four saved answers. **None was repaired wrongly.** All 114 results that were one digit off, and all 45 missing marks that the check reported, were put right. The rest went back to the model, or passed as they did before.
- The new code was broken on purpose in 32 ways, and all but one made a test fail. That one guards against a result that is one off in two directions at once, which should not happen.

#### The brief's 10 questions

Asked on 2026-12-24 with `ask.py`, in 26 requests. [`brief_questions.ipynb`](../../backend/notebooks/brief_questions.ipynb) has each answer with its passages and verdict. The results are saved in `backend/evals/answers/`. Question 10 was asked again [twice](#question-10-again) later that day.

| Question | Result |
| --- | --- |
| 10. Did generative AI improve margins? | **Wrong statements, and it passed the check.** So the live questions stopped here |
| 2. Amazon's segments | Live a message, and no answer. Its first answer had three margins that were one digit off, and the repair could not tell which figure was meant. It can now. The same answer, put through the check again, is repaired and right |
| 1. Apple's revenue mix | A message. All 25 shares had no mark, and three were also one digit off. The request for the correction was too large |
| 3 to 9 | A message. Groq refused a request as too large while the model was still searching |
| One that the filings cannot answer | Not asked yet |

**What was wrong in question 10:**

- It says that Microsoft's fiscal 2024 filing "directly links" generative AI to a better margin, and that the filings "do show" that the margin benefited from AI scaling. The passage says that the segment's gross margin percentage **decreased slightly**, and only rose without a change in an accounting estimate. It does not mention generative AI.
- It says that no other filing has a comparable statement. Microsoft's fiscal 2025 filing says on pages 38 to 40 that margins fell because of "scaling our AI infrastructure". The model did not search for it.
- It turns what Alphabet says about cloud, subscriptions and devices into a statement about AI, and adds "margin" to what NVIDIA says about revenue and demand.

None of these has a figure, so the check only looked for a citation. This is the most important [known limit](#known-limits).

##### The size that Groq counts

Groq refused eight requests that were below our own limit of 7,000 tokens (`REQUEST_TOKENS`), or just above it:

| Question | Our estimate | Groq's count |
| --- | --- | --- |
| 3 | 6,010 | 8,567 |
| 4 | 5,398 | 8,045 |
| 5 | 5,727 | 8,793 |
| 6 | 6,120 | 8,044 |
| 7 | 5,843 | 8,079 |
| 8 | 7,035 | 9,502 |
| 9 | 5,828 | 8,771 |
| 1, a correction | Not worked out exactly | 8,530 |

- **Our estimate is right for the text itself.** For requests that Groq accepted, it is close to the count that Groq gives afterwards.
- **What Groq adds is not known.** It is between 1,900 and 3,100 tokens here. It is not simply a fixed amount, because requests of 5,492 to 6,019 tokens were accepted. Nor is it the number of characters: one with about 26,000 was accepted, and one with about 22,000 refused.
- **So this is a limit of the free plan for now:** a question that needed more than one or two searches usually ended in a message. Since then, [a refused request is made smaller](#what-was-built-for-the-second-round), which was seen to work live four times on 2026-12-24.

#### What was built for the second round

Decided by the user on 2026-12-24, and built the same day without Groq:

**A request that Groq refuses as too large is made smaller** (`make_smaller` in `backend/app/assistant/context.py`):

- It reads from Groq's message how far over the limit the request was, such as 45 tokens for "Limit 8000, Requested 8045". It takes out passages with at least that many tokens, and 100 more for the note below, and sends the request again, at most twice.
- Passages that are not in the model's last `keep` list go first, oldest first, and then the others. One that a rejected answer cites is never taken out.
- If that would not free enough, nothing is taken out, and the user gets the message as before.
- The model gets a note with the passages that were taken out. It says not to cite them, and not to say that the filings lack them. If tool calls are left, it may search again.
- The log line `request_made_smaller` has `over_by` and `removed`. Groq did not count the refused requests towards the 100 a day.
- `REQUEST_TOKENS` stays at 7,000. At 5,000, only about 1,500 tokens would be left for passages in the first search.

**Tested** with the real passages and Groq's own sizes of questions 3 to 9. One or two passages are enough for five of them, three for question 5, and five for question 8. None of these was in `keep`. The new code was broken on purpose in 16 ways, and each made a test fail. **Seen to work live** four times on 2026-12-24, with the [questions about NVIDIA](#two-questions-about-nvidia-from-the-chat). No request was refused in the second round.

**Stricter instructions** (`instructions.md`): keep a passage's conditions, never say "the only filing" or "no other filing", do not turn a statement about cloud or several factors into one about AI, and search the latest year before a conclusion about several years.

#### Question 10 again

Asked on 2026-12-24 with these changes, in 5 requests and 26,387 tokens. The files are `round_2_question_10` in `backend/evals/answers/`, and the [notebook](../../backend/notebooks/brief_questions.ipynb) has both answers side by side. **It has wrong statements, so the live questions stopped here.**

Better than the first time: the conclusion is right, it found Microsoft's fiscal 2025 filing, and it no longer says "no other filing" or turns cloud into AI.

Still wrong:

- **An invented quote.** It says that scaling AI infrastructure "reduced operating margins", and cites P16 and P17. Both are about the gross margin percentage, and neither has these words. A passage that it does not cite has "reducing operating margins", about cloud-based and AI services together.
- **A wrong year.** It cites Alphabet's fiscal 2025 filing as the fiscal 2024 one, which does not have the sentence.
- **A stronger quote.** NVIDIA is quoted as saying "cannot estimate". The filing says "difficult for us to estimate with any reasonable degree of precision".
- **Too broad.** It says that Amazon's filings do not link AI to margins. They do link AI to profit: shorter server lives, partly because of AI, lowered 2025 net income by $1.0 billion (fiscal 2025, page 41).
- **Left out:** Microsoft's fiscal 2024 filing, whose segment margin rose only without a change in an accounting estimate.

**Why:** when it wrote this answer, the model no longer saw any of the five passages that it cites.

1. Its first draft was sent back because P11 was in the list of citations but not in the text.
2. The model then searched again, with an empty `keep` list, and `show_passages` took out all the passages that the draft cited. The rule that protects them only holds in `make_room` and for a request that is too large.
3. It wrote the answer from memory. The check accepts a citation of any passage that was shown, also one that was taken out since.

That probably explains the wrong year and the invented quote. The stronger NVIDIA quote was already in the first draft.

#### Round 3: the fixes and the check of quotes

Decided by the user on 2026-12-24, and built the same day:

- **What a rejected answer cites is never removed,** also when the model searches again (`show_passages` in `context.py`). There may then be no room for new passages.
- **A citation of a passage that the model no longer sees is refused.** `check_answer` gives the check only the visible passages. This narrows the first [decision](#agreed-with-the-user-on-2026-12-24), which allowed any passage shown for the question.
- **Words in quotation marks must be in the passage cited for them** (`backend/app/grounding/quotes.py`, with [its rules](../../backend/app/grounding/README.md#quotes)). The model is told so in `instructions.md`. Quotes are still not asked for.

**Tested without Groq:** the check now refuses all three quotes of the second answer to question 10, and accepts the exact one of the first. The code was broken on purpose in 17 ways, and each made a test fail.

**Then question 10 was asked again,** in 4 requests and 19,003 tokens (`round_3_question_10`). **It passed the check at once, and is wrong:**

- It says that Microsoft's fiscal 2024 filing is "the only filing that directly links generative AI to margin improvement". The passage does not mention generative AI. The answer adds "(including generative AI)" itself.
- It says that the gross margin percentage increased slightly. It decreased slightly, and increased only without the change in an accounting estimate.
- It leaves out Microsoft's fiscal 2025 filing, which says that scaling AI infrastructure lowered the margin.

**What this shows:** none of the new checks had anything to catch, because the answer has no figure or quote, and cites a passage that the model saw. It breaks two instructions outright: never write "the only filing", and keep a passage's conditions. **So stricter instructions are not enough for claims in words.**

#### Two questions about NVIDIA from the chat

On 2026-12-24 the user asked "nvda's summary over the years" and "invesments of nvdia over the years? did the profit margin went down or up?" in the chat. Both got no answer, although every figure that the check refused was right. The user approved five fixes, built the same day:

| What went wrong | Fix |
| --- | --- |
| The citations were at the end of the next sentence, and the correction only said "has no citation" | The problem names the passage and the place: "If it is from there, write [P2] in the same sentence" |
| `382 - 303 = 79 [P9]` left out P6, which has the 303 | The program adds a passage to a calculation, if each missing figure is in exactly one other that the answer cites |
| The answer said that no gross margin was given for fiscal 2025. That passage had been left out for lack of room | The note about it now says not to claim that, and where to look |
| For "summary", the model searched for "stock" | `instructions.md` has example searches for a broad question and for investments, and says that each filing has three years |
| The message blamed the question, which was not in the log | A new message, and the log line `question_asked` |

**The example searches were chosen by measuring**, without Groq, on all five companies: which wording brings up tables with dollar figures, within the room that there is. The script was not kept. For NVIDIA, the income statements then cover all five years, and so do the cash flow statements. For the other companies it is uneven:

| Example search | Filings of the five years whose passages have the dollar figures |
| --- | --- |
| "consolidated statements of income: total revenue, cost of revenue, gross profit, operating income, net income" | Apple 5, Microsoft 5, NVIDIA 4, Alphabet 2, Amazon 2 |
| "cash flows from investing activities: acquisitions, purchases of property and equipment" | Apple 5, Amazon 5 (without acquisitions), Microsoft 3, NVIDIA 3, Alphabet 0 |

Each filing has two or three years, so a year without its own statement can still be covered. **The same questions about Alphabet and Amazon may still fail.** They were not asked.

**The instructions could not get longer,** because the largest correction in the tests is only just under 8,000 tokens. So some older rules were shortened, and a few that repeated something were left out.

**Asked again live, neither question got an answer at first.** 34 requests were made in five runs:

- **The summary, four runs.** One stopped on a network error, and one on the daily limit. In the third, the model searched for "Revenue $" again and again, and gave wrong dates for the ends of the fiscal years. In the fourth, it had a good table, but looked for fiscal 2024 in five more searches, although the statement of 2025 has it. Two of its margins were 0.1 off, and the correction did not fit. The instructions were changed after each.
- **The investments, one run.** The answer was refused because it wrote "5.4 pts". The check did not know that as percentage points, and told the model that 56.9% - 62.3% is -0.1. It now accepts `pts`, `pt`, `ppts` and `pp`. The saved answer then passes, after a repair.
- **That answer is still partly wrong in words.** It says that no acquisition cost was reported for fiscal 2024 or 2025. The cash flow statements have $83 million and $1,007 million. This is the [open problem of claims in words](#what-is-left-to-decide) again. The example search for investments was added after it.

**Then both were asked once more** the same day, with the user's permission, in 10 requests:

- **The summary: right, but not shown.** One search found the statements for all five years. The first answer had a margin that was 0.1 off. The corrected one cited `(P6)` instead of `[P6]`, and was refused only for that. The program now changes the brackets before the check, and the saved answer passes. Its revenue, net income, margins and dates were compared with the passages by hand, and are right (table below).
- **The investments: passed and shown, but weak.** This is the first of the seven runs to give an answer. All its figures are right, and one margin was repaired by the program. But it gives the net cash flow from investing instead of capital expenditures and acquisitions, which were in the same tables. It has the profit margin only for fiscal 2021 and 2022, because five searches for the rest used other words than the example. It says that the others were not found.

After that, `instructions.md` got two small changes: the example search is also for profit and margins, and "investments" are not the net cash flow. **These two, and the brackets, are not seen live yet.**

**What right answers would say,** from the filings, in millions of dollars:

| Fiscal year | 2021 | 2022 | 2023 | 2024 | 2025 |
| --- | --- | --- | --- | --- | --- |
| Revenue | 16,675 | 26,914 | 26,974 | 60,922 | 130,497 |
| Net income | 4,332 | 9,752 | 4,368 | 29,760 | 72,880 |
| Gross margin | 62.3% | 64.9% | 56.9% | 72.7% | 75.0% |
| Operating margin | 27.2% | 37.3% | 15.7% | 54.1% | 62.4% |
| Research and development | 3,924 | 5,268 | 7,339 | 8,675 | 12,914 |
| Property, equipment and intangible assets bought | 1,128 | 976 | 1,833 | 1,069 | 3,236 |
| Acquisitions, net of cash acquired | 8,524 | 263 | 49 | 83 | 1,007 |

**Also seen, and not fixed:**

- The model repeats the same search with almost the same words, and then runs out of requests.
- A network error while connecting to Groq only gives "Something went wrong. Please try again." in the chat.

#### What is left to decide

Phase 7 cannot be closed yet, and is paused, because Phases 8 and 9 come first (decided by the user on 2026-12-24). Phase 8 is finished, so only Phase 9 is left before it. The [checklist](../todo.md#open-from-phase-7) has the same open points as a list to tick off. These need the user:

1. **Claims in words.** Question 10 went wrong three times out of three, twice in the same way. Options:
   - **A second request that compares each claim with its passage (recommended).** The user decided against it before round 3, so this asks to look at that again. It would get only the answer and the passages that it cites, so it is small. It costs one more of the 100 requests a day for each answer, some waiting, and can be wrong too. It would first be tried on the three saved answers to question 10, in which every wrong claim is known, and on the right answer to question 2, which it must not refuse.
   - **Two cheap rules in Python.** Refuse "the only filing" and "no other filing", and refuse "generative AI" if no cited passage has these words. They would have caught this answer, but only this kind of mistake.
   - **Accept it as a limit.** The chat already warns analysts that claims without figures are not checked. The client's rule is that a confident wrong answer is worse than no answer, and the phase's "Done when" asks for no invented facts, so this would mean changing that.
2. **Then ask again:** question 10, then 4, 1, 3 and 5 to 9, and one that the filings cannot answer. That also shows whether smaller requests help.
3. **Who may use the live site meanwhile.** Recommended: no pilot before this is solved. What the chat says is settled: since Phase 8, a short note under each answer with citations says that claims in words are not checked.

Other ideas, not built:

- **Repair a figure that has both slips,** no mark and one digit off. Question 1 needed only that.
- **Do not count an empty response from Groq as a try.** Two of them used up both tries for question 2.
- **Log Groq's words for the other refusals too,** such as those for the limit per minute. They may show what it counts.
- **Repair a marked figure that is one digit off while its calculation is right.** Not seen yet.
- **Check that a fiscal year named beside a citation is the year of that filing.** It would have found the wrong year in question 10. Hard, because a filing also has figures of earlier years.
- **Repair a passage that is only in the list of citations,** by taking it off the list. In round 2, this small mistake cost a correction.
- **Search each company on its own** when a question covers all five. With more than 10 filings, only the best 10 passages come back, and in round 3 one of them was from Microsoft.
- **Say which filing a removed passage was from.** "[P12] Removed." hides the company and year.
- **Check rows and columns.**

## The saved test cases

`backend/tests/grounding/amazon_answer.json` holds the first real Amazon answer: the question, the answer, its citations, and all 24 passages that the agent was shown, by ID. The fast tests can therefore use it without the database or Groq.

The answer was copied from the output of `ask.py`. The passages come from repeating the same searches the same day, and their IDs, years and pages match the log of the live run.

`backend/tests/grounding/amazon_wrong_margins.json` holds the second one, with its two wrong margins and the three passages that it cites, saved in the same way.

The `calculations` in both files are not from the model, which was not asked for them yet. They were made from each answer's own figures, and the net sales of the second from the first.

`backend/tests/grounding/amazon_refused_correction.json` holds the third one, whose [correction did not fit](#a-correction-that-did-not-fit), with the nine passages that it cites. Its `calculations` are the model's own. The answer comes from the log line `answer_failed_check`, and the passages from repeating two of its searches. The check reports the same problem as in the live run.

`backend/tests/grounding/amazon_three_slips.json` holds the fourth one, from the [brief's questions](#the-briefs-10-questions), with three margins that are one digit off. Its margins have no citation of their own.

Four more are from the [questions about NVIDIA](#two-questions-about-nvidia-from-the-chat), all refused although their figures are right. The answers come from the log, and the passages from the same searches:

| File in `backend/tests/grounding/` | Why it was refused | Now |
| --- | --- | --- |
| `nvidia_shareholders.json` | A calculation leaves out a passage | Repaired |
| `nvidia_margins.json` | The citations are in the next sentence | Still goes back to the model, which is told where they belong |
| `nvidia_percentage_points.json` | "5.4 pts" | Repaired, by adding "(calculated)". Its sentence about acquisitions is wrong, which the check cannot see |
| `nvidia_round_brackets.json` | `(P6)` instead of `[P6]` | Passes |

## Known limits

- **Claims without figures are not checked,** beyond needing a citation. "Sales fell because of lower demand" passes whatever its passage says. An answer can even contradict its own table, which [happened live](#a-correction-that-did-not-fit). In question 10, this let several wrong statements through, [three times](#round-3-the-fixes-and-the-check-of-quotes). The user decided on 2026-12-24 to only make the instructions stricter, without a second request that checks claims.
- **A quote is only compared word by word.** It may leave out what comes just before or after it, or join two distant parts with "...". Text in a block quote without quotation marks is not checked.
- **A term in quotation marks counts as a quote.** 'It does not mention "generative AI" [P1]' is sent back, because the words are not in P1.
- **Larger questions may get no answer on Groq's free plan.** Eight of the brief's 10 were [refused as too large](#the-size-that-groq-counts). A refused request is now made smaller, but the model then sees fewer passages, and it is not known yet whether these questions get an answer.
- **A repair does not change the words around a figure.** "The same margin as in 2021" stays, even if one of the two is corrected.
- **A missing mark may be added to a wrong figure,** if that figure is exactly the result of a right calculation from the same passage.
- **A mark in the same sentence can cover a wrong figure,** if that figure is exactly the result of a calculation. A rounded one is not enough: "Net sales grew 10%, and R&D grew 10.1% (calculated)" is refused if net sales did not grow 10%.
- **A calculation may use the wrong figures.** If they are in the cited passage and the arithmetic is right, it passes, even for another year or segment.
- **One calculation can cover two figures.** If two margins are both 2.9%, a line for one is enough.
- **Whole numbers up to 10, and 100, count as part of the formula.** An amount of 5 in a table in millions is therefore read as 5, and the calculation is reported as wrong.
- **The minus sign depends on a list of words** in `figures.py`, such as "loss", "fell" and "spent". An answer that uses another word is sent back once for nothing. If that happens in step 3, add the word. The usual expense rows no longer depend on it, but others still do, such as "Other corporate expenses, net".
- **A plain number after a capitalised word counts as a name,** like "Windows 11", if it has at most three digits. "AWS 924" in a sentence is therefore not checked, but "$924", "924 million" and table cells are.
- **The check proves that a figure is in the passage, not that it means what the answer says.** "Wearables grew 4%" passes if iPhone did, in the same table. A table often has several years side by side, so the right number for the wrong year or segment would pass. Checking rows and columns is a possible later step.
- For wrong rows and claims without figures, analysts still need to open the passage. In the chat, that is one click on the citation.
