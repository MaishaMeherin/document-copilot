# From a question to a checked answer

How the whole pipeline works: the search finds passages, the agent reads them and writes an answer, and the grounding check compares that answer with the passages. It is described here because the agent connects the other two.

**Read it next to [`research_pipeline.ipynb`](../../notebooks/research_pipeline.ipynb).** The numbers in the diagrams, such as **1.3**, are the notebook's sections. The example is the question in that notebook, with the answer that Groq gave on 2026-12-24.

## The whole pipeline

```mermaid
flowchart TD
    Q["<b>Analyst's question</b>"] --> A

    subgraph S2["Stage 2: Agent"]
        A["<b>2.2</b> The model decides<br/>what to do next"]
        T["<b>2.3</b> Tool call:<br/>search, or read around<br/>a passage"]
        W["<b>2.5</b> Structured answer:<br/>text, citations, calculations"]
        A -->|"needs evidence"| T
        A -->|"has enough"| W
    end

    subgraph S1["Stage 1: Retrieval"]
        R["<b>1.1 to 1.5</b> Two searches,<br/>combined into one list"]
        D[("Supabase<br/>6,958 chunks of<br/>25 filings")]
        R <--> D
    end

    T --> R
    R -->|"<b>2.4</b> passages P1, P2, ..."| A

    subgraph S3["Stage 3: Grounding"]
        G{"<b>3.1 to 3.4</b><br/>Do the passages<br/>support it?"}
    end

    W --> G
    G -->|"only small slips:<br/>the program repairs them"| V
    G -->|"no, first time:<br/>list of problems"| A
    G -->|"no, second time"| X["<b>3.8</b> An error message,<br/>and never the answer"]
    G -->|"yes"| V["<b>4.1</b> Answer with<br/>its sources"]
    V --> P["<b>4.2</b> Shown in the chat,<br/>and saved"]

    classDef good fill:#b7e4c7,stroke:#2d6a4f,color:#000
    classDef bad fill:#f4b6b6,stroke:#9b2226,color:#000
    classDef check fill:#ffe08a,stroke:#7f6000,color:#000
    class V good
    class X bad
    class G check
```

Three things to notice:

- **Only the model's box uses Groq.** The searches run in the database, and the check is ordinary Python.
- **The agent starts the searches.** Stage 1 in the notebook does by hand what happens each time the agent calls its search tool.
- **Nothing goes around the check.** `answer_question` in [`agent.py`](agent.py) returns only an answer that passed.

## Stage 1: Retrieval finds candidate passages

```mermaid
flowchart TD
    Q["Search words and filters<br/><i>Services net sales, AAPL, 2025</i>"] --> F["<b>1.1</b> Find the filings<br/>that match"]
    F --> E["<b>1.2</b> Turn the words<br/>into 384 numbers"]
    F --> K["<b>1.3</b> Search by keywords<br/>Postgres full-text<br/>best 50"]
    E --> M["<b>1.3</b> Search by meaning<br/>pgvector<br/>best 50"]
    M --> C["<b>1.4</b> Combine by place<br/>1 / (60 + place), added up"]
    K --> C
    C --> P["<b>1.5</b> Up to 10 passages,<br/>with page and SEC link"]
```

| Search | Good at | Weak at |
| --- | --- | --- |
| By meaning | Passages that say the same in other words | Exact names and terms |
| By keywords | Exact names and terms | Anything worded differently |

A chunk that both searches rank well rises to the top. That is why both run every time.

**The wording of a search matters.** In the notebook, the analyst's full question puts the table with the figure in place 8 (section 1.4), so it is not among the 5 passages in 1.5. The agent searched for just "Services net sales", and got that table as `P3`.

The settings, and how many passages each filing gives, are in the [retrieval README](../retrieval/README.md).

## Stage 2: The agent reads them and writes an answer

This is the real run in section 2.2:

```mermaid
sequenceDiagram
    participant A as Agent (our code)
    participant G as Groq (the model)
    participant R as Retrieval
    participant C as Grounding check

    A->>G: Request 1: question, instructions, tools
    G-->>A: Call search_filings("Services net sales", AAPL, 2025)
    A->>R: Search
    R-->>A: 5 passages
    Note over A: Gives them short IDs: P1 to P5
    A->>G: Request 2: the same, and the 5 passages
    G-->>A: Call final_result(answer, citations P3 and P1)
    A->>C: Check the answer
    C-->>A: No problems
    Note over A: Only now is there an answer
```

The model has two tools, and one way to answer:

| It calls | To | Code |
| --- | --- | --- |
| `search_filings` | Search the filings, as in stage 1 | [`agent.py`](agent.py) |
| `read_surrounding_chunks` | Read just before and after a passage, because a figure is often next to the text about it | [`agent.py`](agent.py) |
| `final_result` | Give the answer, by filling in the fields of `GroundedAnswer` | [`outputs.py`](outputs.py) |

**Why short IDs?** The model only sees and cites `P1`, `P2` and so on. Our code keeps the company, year, page and link that belong to each, so the model cannot invent a source.

**Why a structured answer?** Code can check fields. In free text, it would have to guess what is a citation.

### Staying within Groq's limits

| Limit | What the agent does |
| --- | --- |
| 100 requests a day | At most 9 for each question: up to 6 tool calls, and 3 kept for the answer |
| 8,000 tokens a minute | Waits as long as Groq asks, up to a minute at a time |
| 8,000 tokens in one request | Takes out earlier passages that the model no longer needs, oldest first. If Groq still refuses, takes out more and sends it again, at most twice |

**This does not always work.** Groq counts a request as larger than its text, by 1,900 to 3,100 tokens in the ones that it refused on 2026-12-24. It is [not known why](../../../docs/plans/grounding.md#the-size-that-groq-counts). So when Groq refuses one, `make_smaller` reads from its message how many tokens were too many, and takes out passages with at least that many:

1. First those that the model did not list in `keep` with its last tool call, oldest first.
2. Then the others, oldest first.
3. Never one that a rejected answer cites.

The model gets a note that says which were taken out, and that it may search again. If this cannot free enough, or Groq refuses a third time, the analyst gets a message.

A passage that was taken out keeps its ID, in case it is found again. **The model may not cite it any more,** because it would write about it from memory, which [went wrong live](../../../docs/plans/grounding.md#question-10-again). What a rejected answer cites is never taken out. The code is in [`groq_limits.py`](groq_limits.py) and [`context.py`](context.py).

## Stage 3: Grounding checks the answer

**The idea: do not trust the model, compare.** Every number and every citation in the answer is looked up in the passages that the model was shown for this question.

```mermaid
flowchart TD
    A["Structured answer"] --> I{"<b>3.1</b> Is every<br/>citation real?"}
    A --> L{"<b>3.2</b> Is every<br/>calculation right?"}
    A --> F["Find every figure<br/>in the text"]
    L -->|"correct results"| N
    F --> N{"<b>3.3</b> Where is each<br/>figure from?"}
    N -->|"in the passage cited,<br/>same unit and sign"| OK["Supported"]
    N -->|"marked (calculated) in<br/>its sentence or table, and<br/>a calculation gives it"| OK
    N -->|"neither"| BAD
    I -->|"no"| BAD["Problem, written as a<br/>sentence for the model"]
    L -->|"no"| BAD
    I -->|"yes"| OK
    OK --> V{"<b>3.4</b> Any problem<br/>at all?"}
    BAD --> V
    V -->|"no"| PASS["Answer passes"]
    V -->|"yes"| FAIL["Answer fails"]

    classDef good fill:#b7e4c7,stroke:#2d6a4f,color:#000
    classDef bad fill:#f4b6b6,stroke:#9b2226,color:#000
    class OK,PASS good
    class BAD,FAIL bad
```

- **3.1 Citations:** each ID must be in the text, in the list of citations, and among the passages that the model still sees.
- **3.2 Calculations:** the figures must be in the passages cited, and the arithmetic must be right.
- **3.3 Figures:** years, dates, names such as "10-K" and small whole numbers are skipped. All others need a source.
- **Quotes:** words in quotation marks must be in the passage cited for them. The notebook does not show this.
- **3.4 Verdict:** one problem is enough for the whole answer to fail.

### The example, checked by hand

The answer in the notebook:

> Apple's Services net sales were $109,158 million in fiscal 2025 [P3]. They increased because of higher net sales from advertising, the App Store and cloud services [P1].

| In the answer | What the check does | Result |
| --- | --- | --- |
| `[P3]` and `[P1]` | Looks for both in the list of citations, and among `P1` to `P5` | Real |
| `$109,158 million` | Reads the table in `P3`. It is in millions, and has `109,158` | Supported |
| `2025` | It is a year | Skipped |
| "because of higher net sales from advertising ..." | It has no figure, so only its citation is checked | **Not compared with `P1`** |

The last row is why section 3.5 shows the passages: a person still has to read them.

### A calculation

The model writes each calculation as a line, such as this one from the saved answer in section 3.7:

```text
24,631 / 90,757 = 27.2% [P5]
```

1. Are `24,631` and `90,757` in `P5`? Yes.
2. Is the result right? No: it is 27.1394%, so it rounds to 27.1%.
3. The last digit is only one off, so the program corrects it, here and in the answer. If it were further off, the model would be told: "it is 27.1%, not 27.4%. Correct it there and in the answer."

### When an answer fails

```mermaid
stateDiagram-v2
    state "Model gives an answer" as first
    state "Model corrects it" as second
    state "Answer is returned" as shown
    state "AssistantError: a message,<br/>and no answer" as blocked

    [*] --> first
    first --> shown: passes, or only has small slips,<br/>which are repaired
    first --> second: fails, and gets the<br/>list of problems
    second --> shown: passes, or is repaired
    second --> blocked: fails again
    shown --> [*]
    blocked --> [*]
```

**Small slips are repaired by the program:** a calculated result whose last digit is one off, a missing "(calculated)", and a calculation that leaves out a passage which the answer cites elsewhere. The [grounding README](../grounding/README.md#small-slips-are-repaired) has the rules. The repaired answer goes through the whole check again.

There is only one correction by the model, because each one costs a full request. Its earlier reasoning is not sent with it, to save room. The rejected answer is in the log line `answer_failed_check`, and in section 2.3 of the notebook, but the analyst never gets it.

### What it proves, and what it does not

| It proves | It does not prove |
| --- | --- |
| The passage exists, and the model was shown it | That it is the best passage |
| The number is in that passage | That it is from the right row or year |
| The arithmetic is right | That the right figures were used |
| The words in quotation marks are in that passage | That a claim in other words is true. [This went wrong live](../../../docs/plans/grounding.md#round-3-the-fixes-and-the-check-of-quotes), three times |

**It can also be too strict.** Two cases that refused correct answers were fixed on 2026-12-24:

- "(calculated)" may now come later in the sentence, if a calculation gives exactly that figure.
- An expense that its table has in brackets, such as `(34,550)` for R&D, may be used as 34,550. A real loss may not.

The [grounding README](../grounding/README.md) has all the rules with examples, and [what is still refused](../grounding/README.md#what-it-still-wrongly-refuses).

## Stage 4: Show and save

While the agent works, the chat shows its steps, such as "Searching the 10-Ks of AAPL for fiscal 2025". Their texts are in [`progress.py`](progress.py), and never contain anything that the model wrote.

`run_turn` in [`orchestrator.py`](../chat/orchestrator.py) does it for each question in the chat, in this order: check, then save, then show. So nobody sees an answer that failed, or one that disappears when the page is reloaded. If there is no answer, the chat shows the message of the `AssistantError`. The [chat plan](../../../docs/plans/chat.md) has the details.

## Reading the log

These lines appear below the cells in 2.2 and stage 5, and when you run [`ask.py`](../../evals/ask.py):

| Line | Stage | Meaning |
| --- | --- | --- |
| `question_asked` | | The question, as the user wrote it |
| `finished` | | Total seconds. Only from `ask` |
| `asking_groq`, `groq_replied` | 2 | One request, and its tokens |
| `waiting_for_groq` | 2 | The limit per minute is reached. It goes on by itself |
| `search_filings`, `read_surrounding_chunks` | 1 | What the model looked up |
| `passages_shown` | 1 to 2 | `new`: passages it got. `left_out`: no room for these, and the model is told not to say that their filings lack something. `removed`: taken out to make room |
| `answer_passed_check` | 3 | `answered=False` means that it said the filings do not answer it, or declined |
| `answer_repaired` | 3 | The program repaired small slips. `changes` lists them, and `answer` is what the model wrote |
| `request_made_smaller` | 2 | Groq refused a request, by `over_by` tokens. The passages in `removed` were taken out, and it is sent again |
| `request_too_large` | 2 | Groq refused a request, and it could not be made smaller. `groq_says` has the size that it counted |
| `answer_failed_check` | 3 | The rejected answer, and its problems |
| `made_room` | 3 | Passages taken out so that the correction fits |

## Where to change something

| To change | Edit |
| --- | --- |
| How the agent behaves and writes | [`instructions.md`](instructions.md). The descriptions in [`outputs.py`](outputs.py) and of the tools in [`agent.py`](agent.py) are part of the prompt too |
| How many passages it gets | `PASSAGES_PER_SEARCH` and `PASSAGES_PER_FILING` in [`agent.py`](agent.py) |
| The limits | [`groq_limits.py`](groq_limits.py) |
| How the search works | [Retrieval README](../retrieval/README.md) |
| What counts as supported | [Grounding README](../grounding/README.md). Its rules are settled decisions, so get approval first |

**The instructions have almost no room left.** They count in every request, and the largest correction in the tests is just under Groq's 8,000 tokens. If `test_a_long_answer_can_be_corrected_within_the_limit` fails after a change, shorten another rule. Do not loosen the test.

**The model follows an example better than a rule.** Told that a summary is about revenue and profit, it still searched for "summary". Given the words to search for, it found the right tables ([details](../../../docs/plans/grounding.md#two-questions-about-nvidia-from-the-chat)).

Then run `uv run pytest -m "not integration"` from `backend/`. The tests use a stand-in model, and never call Groq.
