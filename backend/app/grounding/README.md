# Grounding

Compares a finished answer with the passages that the model still sees, repeats its calculations, looks up its quotes, and lists what does not hold. It is ordinary Python: no LLM, network or database. The agent runs it on every answer, before anyone sees it.

- [`validator.py`](validator.py): `find_problems` compares the answer with the passages.
- [`calculations.py`](calculations.py): repeats the calculations that the model gives.
- [`repairs.py`](repairs.py): `repair_slips` puts [three small slips](#small-slips-are-repaired) right.
- [`quotes.py`](quotes.py): `check_quotes` looks up the words in [quotation marks](#quotes).
- [`figures.py`](figures.py): finds the numbers in a text, each with its unit, sign, citation and mark.

## How the check works

```mermaid
flowchart TD
    A["Answer, and the passages<br/>that the model still sees"] --> I{"Do the passage IDs match<br/>in the text, the list<br/>and the passages?"}
    A --> F["Find every number<br/>in the text"]
    I -->|"no"| P["Problem"]
    F --> S{"Year, date, name, or<br/>up to 10 without a unit?"}
    S -->|"yes"| X["Skipped"]
    S -->|"no"| M{"Marked as<br/>calculated?"}
    M -->|"yes"| N{"Does a calculation<br/>give it?"}
    N -->|"yes"| K["Accepted"]
    N -->|"no"| Q{"In a cited<br/>passage anyway?"}
    Q -->|"yes"| K
    Q -->|"no"| P
    A --> L["Repeat every<br/>calculation"]
    L -->|"wrong"| P
    M -->|"no"| C{"Has a<br/>citation?"}
    C -->|"no"| P
    C -->|"yes"| R{"In a cited passage, with<br/>the right unit and sign?"}
    R -->|"yes"| K
    R -->|"no"| P
    A --> W["Find the words in<br/>quotation marks"]
    W --> Y{"In a passage<br/>cited for them?"}
    Y -->|"yes"| K
    Y -->|"no"| P
```

`find_problems` returns one sentence for each problem, written for the model. An empty list means that the answer passes.

An answer without any citation passes only if `answered` is false and it has no figures.

## Quotes

Words in quotation marks must be in a passage that is cited for them, in the same order.

| In the answer | Result |
| --- | --- |
| "decreased driven by the impact of scaling our AI infrastructure" | Accepted if the passage has these words |
| Other capitals, spaces, dashes or punctuation | Accepted |
| "could affect ... margin trends", or "scaling [its] AI infrastructure" | Accepted if the passage has the parts in this order |
| The name of a heading above the passage | Accepted |
| "reduced operating margins", when the passage says "reducing operating margins" | Refused |
| The right words, with another passage cited, or none | Refused |

The citation is found as for a figure: the next one in the sentence, or else the one before. The model is told to use its own words without quotation marks instead.

## Calculations

The model gives each calculation as one line in `calculations`, such as:

```text
24,631 / 90,757 = 27.1% [P5]
```

[`calculations.py`](calculations.py) checks three things:

1. **Its figures are in the passages cited for it,** with the same sign, and not rounded. The result of an earlier line may be used too, such as two margins for their difference.
2. **The arithmetic is right.** The exact result must round to what the model wrote. If not, the model is told the right one.
3. **The answer says the same.** Every figure marked as calculated must be the result of one of the lines.

| Allowed in a line | Example |
| --- | --- |
| `+ - * / ^` and brackets | `(34,550 / 31,370) ^ (1/2) - 1 = 4.9% [P1]` |
| A loss with its brackets, or a minus sign | `(924) / 127,787 = -0.7% [P1]` |
| Spending without its brackets | `131,819 / 716,924 = 18.4% [P1]` |
| A [usual expense](#expenses-in-brackets) with or without them | `34,550 / 416,161 = 8.3% [P4]` or `(34,550) / 416,161 = 8.3% [P4]` |
| Units, which it needs if they differ | `2.5 billion / 34,550 million = 7.2% [P1]` |
| Whole numbers up to 10, and 100, as part of the formula | `34,550 / 31,370 - 1 = 10.1% [P1]` |
| A label in front | `AWS 2023: 24,631 / 90,757 = 27.1% [P5]` |
| An earlier result, without a citation | `35.4% - 27.1% = 8.3 percentage points`, or `pts`, `ppts` or `pp` |

The formula is read with Python's `ast`, and only these signs are carried out. Nothing that the model writes is run as code.

## When an answer fails

`check_answer` in [`agent.py`](../assistant/agent.py) runs the check:

1. If its only problems are [small slips](#small-slips-are-repaired), the program repairs them, and the answer passes.
2. Otherwise the model gets the list of problems, and may correct its answer once. Its earlier reasoning is not sent with that. If there is still no room in Groq's 8,000 tokens, passages that the answer does not cite are removed too, oldest first. If Groq still refuses the request, more of them are. If the model searches again first, the cited passages stay too.
3. If the corrected answer fails too, the user gets an `AssistantError` with a clear message, and never the answer.

The problems say how to correct them, if that is known: "If it is from there, write [P2] in the same sentence", or "P6 has it, so write [P6] in that line too". Only passages that the answer cites are named. A margin that was calculated can be the same as some other percentage by chance, so the first is only an "if".

Each failure is logged as `answer_failed_check`, with the answer, its calculations and its problems.

## Small slips are repaired

A correction costs a request, and may be too large for Groq. So the program repairs three slips itself. The user chose them on 2026-12-24.

| Slip | Before | After |
| --- | --- | --- |
| The last digit of a calculated result is one off | `24,631 / 90,757 = 27.2% [P5]` and "27.2% (calculated)" | 27.1% in both places |
| "(calculated)" is missing after the exact result of a right calculation | "26.2% of net sales [P6]" | "26.2% (calculated) of net sales [P6]" |
| A calculation leaves out a passage that it uses | `382 - 303 = 79 [P9]` | `382 - 303 = 79 [P9] [P6]` |

**Round brackets are not a slip to repair.** `use_square_brackets` writes `(P6)` as `[P6]` before the check, but only for a passage in the answer's list of citations. "P5" can also be the name of a product.

**It is all or nothing.** The repaired answer must pass the whole check. If any other problem is left, the model gets its own answer back, with all the problems.

**It must be clear which figure is meant.** The same number can be right in one place and wrong in another. To tell which calculation a figure is from, the program looks at:

1. The passages cited in its cell of the table, or for it in the sentence. They must be those of the calculation.
2. The other figures in its row, such as the operating income beside a margin.

If two calculations are still possible, one of them wrong, it does not repair. In a sentence it never chooses between two, because the next citation may belong to another figure.

**A passage is only added if that is clear:** each missing figure must be in exactly one other passage that the answer cites.

**These go back to the model:**

- A result that is further off, has the other sign, or should be 0.0%.
- A result whose figures are in no cited passage, or in several others.
- A marked figure that differs from its calculation, when the calculation is right.
- A figure with both slips, so without a mark and one digit off.
- A figure without a mark that is rounded further than its calculation.

Each change is in the log line `answer_repaired`, with the answer as the model wrote it. The words around a figure are not changed.

## The rules

The user chose these on 2026-12-24. The reasons are in the [plan](../../../docs/plans/grounding.md#decisions).

| Rule | Detail |
| --- | --- |
| Which numbers are checked | All except years, dates, passage IDs, names such as "10-K" and "Windows 11", and whole numbers up to 10 without a unit |
| Which citation belongs to a figure | In a sentence, the next one after it, or else the last one before it. In a table, one in the same cell, or else in the column heading, or else in the first cell of the row |
| How a calculated figure is marked | "calculated" right after it, or in the column heading or first cell of the row. It also needs a [calculation](#calculations) that gives it, which the figure may round |
| A mark later in the sentence | Counts too, but only for a figure that is exactly the result of a calculation, and not rounded further. The mark may belong to another figure, so the calculation is the proof |
| Rounding | Allowed if the passage's figure rounds to exactly what the answer says |
| Units | "Million" and "billion" must agree with the passage, including a table's "(in millions)". A table that gives no unit matches any |
| Minus signs | The answer may leave out the minus sign or brackets if its words give the direction, such as "loss", "fell" or "spent". A [usual expense](#expenses-in-brackets) needs no such word |

These examples were run against a table in millions, with research and development of $34,550 after $31,370, an international operating result of (924), and purchases of property and equipment of (131,819):

| Answer | Result |
| --- | --- |
| R&D was $34,550 million [P1]. | Passes |
| R&D was $34.6 billion [P1]. | Passes: rounded exactly |
| R&D was $34.5 billion [P1]. | Problem: rounded wrongly |
| R&D was $34,550 [P1]. | Problem: the unit is missing |
| International had a loss of $924 million [P1]. | Passes: "loss" replaces the brackets |
| International had operating income of $924 million [P1]. | Problem: it was a loss |
| It spent $131.8 billion on property and equipment [P1]. | Passes: "spent" replaces the brackets |
| R&D grew 10.1% (calculated) to $34,550 million [P1]. | Passes with `34,550 / 31,370 - 1 = 10.1% [P1]` in `calculations` |
| R&D grew 10.1% (calculated) to $34,550 million [P1]. | Problem without it: nothing gives 10.1% |
| R&D grew 10.2% (calculated) to $34,550 million [P1]. | Problem: whether the calculation says 10.1% or 10.2% |
| R&D grew 10.1% to $34,550 million [P1]. | Problem: 10.1% is not in the passage, and not marked |
| R&D grew 10.1% in fiscal 2025 (calculated) [P1]. | Passes with the calculation: the mark may come later in the sentence |
| R&D grew 10% in fiscal 2025 (calculated) [P1]. | Problem: with a later mark, it must be exactly 10.1% |

### Expenses in brackets

Some tables put every expense in brackets, such as `(34,550)` for R&D in Apple's segment table. That is an amount that was spent, and not a loss. So for these rows, the answer and its calculations may use it as 34,550, whatever words are around it:

- Research and development
- Cost of sales, or of revenue
- Selling and marketing, or sales and marketing
- General and administrative, also together with selling or sales

The row's whole name must match (`EXPENSE_ROW`), with or without "expenses" after it. So "Research and development credit", which is a tax credit, does not count.

| Answer, for Apple's segment table (`P4`) | Result |
| --- | --- |
| R&D was 8.3% of net sales ($34,550 million of $416,161 million) (calculated) [P4]. | Passes with either calculation in the table [above](#calculations) |
| Corporate had operating income of $42,627 million [P4]. | Problem: the table has `(42,627)`, which is a real loss |
| `42,627 / 416,161 = 10.2% [P4]` | Problem, for the same reason |

A percentage is not covered. `(5)%` for general and administrative means that it fell, so "rose 5%" is a problem.

## What it still wrongly refuses

Two larger cases were fixed on 2026-12-24: a mark at the end of the sentence, and expenses in brackets. The [plan](../../../docs/plans/grounding.md#correct-answers-that-were-refused) has the details. These are left, and the model gets one try to correct each:

| Correct, but refused | Passes |
| --- | --- |
| 'P1 does not mention "generative AI"', because the words are not in `P1` | The same without quotation marks |
| "26% of net sales" without any mark, when the calculation gives 26.2%. With "26.2%", the [mark is added](#small-slips-are-repaired) | "26% (calculated) of net sales" |
| "$3.2 billion more than in 2024 (calculated)", when the calculation gives 3,180 | "$3.2 billion (calculated) more than in 2024", or "$3,180 million more than in 2024 (calculated)" |
| An expense in brackets in a row with another name, such as "Other corporate expenses, net", if no word near the figure says that it was spent | "Apple spent $7,458 million on it" |

## What it cannot catch

- A figure from the wrong row or year, if the same number is in the cited passage.
- A calculation with figures from the wrong row or year, if they are in the cited passage and the arithmetic is right.
- A wrong figure in the same sentence as a mark, if it happens to be exactly the result of a calculation.
- The direction, if the words and the calculation differ: "fell 10.1%" passes when the calculation gives 10.1%, and not -10.1%.
- A quote that leaves out what comes just before or after it.
- **A wrong year for a filing,** as in [an answer on 2026-12-24](../../../docs/plans/grounding.md#question-10-again).
- **A claim without figures that its passage does not support.** This let wrong statements about Microsoft's margins through on 2026-12-24, [the last time](../../../docs/plans/grounding.md#round-3-the-fixes-and-the-check-of-quotes) after the instructions were made stricter.

The [plan](../../../docs/plans/grounding.md#known-limits) has the full list, and how often a wrong digit slipped through in a test.

## Settings

| Setting | Value | Where | What it does |
| --- | --- | --- | --- |
| `SMALL` | 10 | [`figures.py`](figures.py) | The largest whole number that may stand without a unit or citation. In a calculation, such a number is part of the formula |
| `ANY_SCALE` | 1 to billions | [`figures.py`](figures.py) | The units tried for a table that gives none |
| `DECREASES`, `LOSSES`, `SPENDING` | Word lists | [`figures.py`](figures.py) | Words that stand for a minus sign |
| `EXPENSE_ROW` | Row names | [`figures.py`](figures.py) | The [expenses](#expenses-in-brackets) that may lose their brackets |
| `INCREASES`, `POSITIVE` | Word lists | [`figures.py`](figures.py) | Words that cancel an earlier one of those, as in "sales fell, but income was". `INCREASES` does so only for percentages |

## Before you change something

- **Run the tests** from `backend/`. They take under a second:

  ```bash
  uv run pytest tests/grounding
  ```

  They use eight real answers with their passages, and two answers to question 10 from `evals/answers/` for the quotes. In [one](../../tests/grounding/amazon_answer.json), mistakes are planted one at a time. The others have wrong margins that the model gave: [two](../../tests/grounding/amazon_wrong_margins.json), [one](../../tests/grounding/amazon_refused_correction.json) and [three](../../tests/grounding/amazon_three_slips.json). Two about NVIDIA have right figures, but the citation in the wrong place: in [the next sentence](../../tests/grounding/nvidia_margins.json), and [missing from the calculations](../../tests/grounding/nvidia_shareholders.json). [Another](../../tests/grounding/nvidia_percentage_points.json) writes percentage points as "pts", and [one](../../tests/grounding/nvidia_round_brackets.json) cites with round brackets.
- **A correct answer is rejected:** first add its sentence to the tests, then change the rule. For a minus sign, the fix is usually one more word in a list.
- **Do not import Pydantic AI here**, so that the check can be tested without the agent.

## In your own code

An answer from `answer_question` has already passed. To check another one:

```python
from app.grounding.validator import find_problems

passages = {each: deps.passages[each] for each in deps.visible}
problems = find_problems(answer, passages)
```

`answer` is a `GroundedAnswer`, and `deps` is the `DocumentAgentDeps` made for that question. `deps.passages` also holds the passages that were removed to make room. The model no longer sees those, so it may not cite them.

## More detail

- [Grounding plan](../../../docs/plans/grounding.md): the decisions, the results, and what comes next
- [Assistant README](../assistant/README.md): the whole pipeline in diagrams, from the question to the checked answer
- [Retrieval README](../retrieval/README.md): where the passages come from
