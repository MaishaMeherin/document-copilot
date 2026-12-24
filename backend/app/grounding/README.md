# Grounding

Compares a finished answer with the passages that the agent was shown, and lists what they do not support. It is ordinary Python: no LLM, network or database. The agent runs it on every answer, before anyone sees it.

- [`validator.py`](validator.py): `find_problems` compares the answer with the passages.
- [`figures.py`](figures.py): finds the numbers in a text, each with its unit, sign, citation and mark.

## How the check works

```mermaid
flowchart TD
    A["Answer, and the passages<br/>shown for this question"] --> I{"Do the passage IDs match<br/>in the text, the list<br/>and the passages?"}
    A --> F["Find every number<br/>in the text"]
    I -->|"no"| P["Problem"]
    F --> S{"Year, date, name, or<br/>up to 10 without a unit?"}
    S -->|"yes"| X["Skipped"]
    S -->|"no"| M{"Marked as<br/>calculated?"}
    M -->|"yes"| K["Accepted"]
    M -->|"no"| C{"Has a<br/>citation?"}
    C -->|"no"| P
    C -->|"yes"| R{"In a cited passage, with<br/>the right unit and sign?"}
    R -->|"yes"| K
    R -->|"no"| P
```

`find_problems` returns one sentence for each problem, written for the model. An empty list means that the answer passes.

An answer without any citation passes only if `answered` is false and it has no figures. A mark does not help there, because a calculation needs figures from the filings.

## When an answer fails

`check_answer` in [`agent.py`](../assistant/agent.py) runs the check:

1. The model gets the list of problems, and may correct its answer once. If there is no room for that in Groq's 8,000 tokens, passages that the answer does not cite are removed first, oldest first.
2. If the corrected answer fails too, the user gets an `AssistantError` with a clear message, and never the answer.

Each failure is logged as `answer_failed_check`, with the answer and its problems.

## The rules

The user chose these on 2026-12-24. The reasons are in the [plan](../../../docs/plans/grounding.md#decisions).

| Rule | Detail |
| --- | --- |
| Which numbers are checked | All except years, dates, passage IDs, names such as "10-K" and "Windows 11", and whole numbers up to 10 without a unit |
| Which citation belongs to a figure | In a sentence, the next one after it, or else the last one before it. In a table, one in the same cell, or else in the column heading, or else in the first cell of the row |
| How a calculated figure is marked | "calculated" right after it, or in the column heading or first cell of the row. The arithmetic is not checked |
| Rounding | Allowed if the passage's figure rounds to exactly what the answer says |
| Units | "Million" and "billion" must agree with the passage, including a table's "(in millions)". A table that gives no unit matches any |
| Minus signs | The answer may leave out the minus sign or brackets if its words give the direction, such as "loss", "fell" or "spent" |

These examples were run against a table in millions, with research and development of $34,550, an international operating result of (924), and purchases of property and equipment of (131,819):

| Answer | Result |
| --- | --- |
| R&D was $34,550 million [P1]. | Passes |
| R&D was $34.6 billion [P1]. | Passes: rounded exactly |
| R&D was $34.5 billion [P1]. | Problem: rounded wrongly |
| R&D was $34,550 [P1]. | Problem: the unit is missing |
| International had a loss of $924 million [P1]. | Passes: "loss" replaces the brackets |
| International had operating income of $924 million [P1]. | Problem: it was a loss |
| It spent $131.8 billion on property and equipment [P1]. | Passes: "spent" replaces the brackets |
| R&D grew 10.1% (calculated) to $34,550 million [P1]. | Passes |
| R&D grew 10.1% to $34,550 million [P1]. | Problem: 10.1% is not in the passage, and not marked |

## What it cannot catch

- A figure from the wrong row or year, if the same number is in the cited passage.
- Wrong arithmetic in a figure marked as calculated.
- A claim without figures that its passage does not support.

The [plan](../../../docs/plans/grounding.md#known-limits) has the full list, and how often a wrong digit slipped through in a test.

## Settings

| Setting | Value | Where | What it does |
| --- | --- | --- | --- |
| `SMALL` | 10 | [`validator.py`](validator.py) | The largest whole number that may stand without a unit or citation |
| `ANY_SCALE` | 1 to billions | [`validator.py`](validator.py) | The units tried for a table that gives none |
| `DECREASES`, `LOSSES`, `SPENDING` | Word lists | [`figures.py`](figures.py) | Words that stand for a minus sign |
| `INCREASES`, `POSITIVE` | Word lists | [`figures.py`](figures.py) | Words that cancel an earlier one of those, as in "sales fell, but income was". `INCREASES` does so only for percentages |

## Before you change something

- **Run the tests** from `backend/`. They take under a second:

  ```bash
  uv run pytest tests/grounding
  ```

  They use a [real answer with its passages](../../tests/grounding/amazon_answer.json), and plant mistakes in it one at a time.
- **A correct answer is rejected:** first add its sentence to the tests, then change the rule. For a minus sign, the fix is usually one more word in a list.
- **Do not import Pydantic AI here**, so that the check can be tested without the agent.

## In your own code

An answer from `answer_question` has already passed. To check another one:

```python
from app.grounding.validator import find_problems

problems = find_problems(answer, deps.passages)
```

`answer` is a `GroundedAnswer`, and `deps` is the `DocumentAgentDeps` made for that question. `deps.passages` also holds the passages that were removed to make room, so those can still be cited.

## More detail

- [Grounding plan](../../../docs/plans/grounding.md): the decisions, the results, and what comes next
- [Retrieval README](../retrieval/README.md): where the passages come from
