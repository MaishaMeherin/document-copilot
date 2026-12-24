# Document Copilot backend

FastAPI service. Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). Run every command from `backend/`.

## Set up

```bash
uv sync
cp .env.example .env   # first time only, then fill in every value
```

The app won't start if a variable is missing or blank.

## Run

```bash
uv run uvicorn app.main:app --reload
```

- Health check: http://localhost:8000/health
- API docs: http://localhost:8000/docs

Every `/chat` endpoint needs a Supabase access token as `Authorization: Bearer <token>`. The endpoints are described under Streaming Contract in [architecture.md](../docs/architecture.md#streaming-contract).

**Every question in the chat uses Groq:** 2 to 9 of the 100 requests that it allows a day.

Press `Ctrl+C` to stop. Restart after changing `.env`; code changes reload automatically.

### Run without Groq

```bash
uv run evals/chat_without_groq.py
```

Starts the same app with a stand-in for the model, and can never call Groq. The search, the grounding check and saving are the real ones, so **conversations are saved in the live database**. A word in the question chooses what happens:

| Word | What happens |
| --- | --- |
| none of these | A short answer |
| `table` | A long answer with a table and 15 calculations |
| `long` | The same with seven columns, and with every passage found as a source |
| `cover` | An answer from a page without a number |
| `wait` | Groq's limit per minute is reached, so the agent waits for 20 seconds |
| `correct` | The first answer fails the check, and the second passes |
| `wrong` | Both answers fail the check |
| `nothing` | The filings do not answer the question |
| `crash` | An unexpected failure |

When what the chat sends has changed, record the replies for the frontend's tests again. This only reads the database:

```bash
uv run evals/chat_without_groq.py --record ../frontend/e2e/replies
```

## Test and lint

```bash
uv run pytest -m "not integration"   # fast tests, no network
uv run pytest -m integration         # live tests; creates and deletes temporary Supabase users, and rolls back test filings
uv run pytest -m integration tests/retrieval tests/evals tests/assistant   # only the live searches, which change nothing
uv run ruff check .
uv run ruff format .
```

No test calls Groq, not even the live ones: `tests/conftest.py` blocks it, because Groq allows only 100 requests a day. The agent's tests use a stand-in model instead. To test it with Groq, [ask it a question](#ask-the-agent-a-question).

## Load the filings

```bash
uv run ingest/load_documents.py
```

Saves the Markdown filings in `data/markdown/` to the `source_documents` table of the live database. Run it again after regenerating the Markdown: filings already there are updated, not duplicated. It never deletes a filing.

## Chunk and embed the filings

```bash
uv run ingest/load_chunks.py                                          # dry run, all filings
uv run ingest/load_chunks.py --ticker AAPL --year 2025                # dry run, one filing
uv run ingest/load_chunks.py --ticker AAPL --year 2025 --chunk 91     # one chunk in full
```

Splits the parsed filings in `data/parsed/` into chunks. A dry run changes nothing. Add `--save` to any of these to embed the chunks and write them to the `document_chunks` table of the live database. That replaces the filing's old chunks, or with `--chunk` only that one. The filings must be loaded first.

To read the chunks with their tables, open `notebooks/chunking.ipynb` with the `.venv` kernel. To check a filing after saving it, use `notebooks/saved_chunks.ipynb`, which compares the live rows with the original HTML. It takes about two minutes and changes nothing in the database. To run it without an editor:

```bash
uv run --with nbconvert jupyter nbconvert --to notebook --execute --inplace notebooks/saved_chunks.ipynb
```

The rules and checks are in the [ingestion plan](../docs/plans/ingestion.md).

## Review the evaluation questions

`evals/retrieval_questions.json` holds 25 questions, each with the filings and pages that answer it. The [search is scored](#score-the-search) against them. To read them beside the filing text, with the evidence highlighted, open `notebooks/evaluation_questions.ipynb` with the `.venv` kernel.

After editing the questions or saving the chunks again, run the notebook. It takes less than a minute and changes nothing in the database:

```bash
uv run --with nbconvert jupyter nbconvert --to notebook --execute --inplace notebooks/evaluation_questions.ipynb
```

"Pages without evidence" should be empty for every question in its overview. How the questions were chosen, and what each field means, is in [step 3 of the retrieval plan](../docs/plans/retrieval.md#step-3-evaluation-set-done).

## Score the search

```bash
uv run evals/evaluate_retrieval.py            # keyword, semantic and hybrid
uv run evals/evaluate_retrieval.py --rerank   # also hybrid with a local reranker
```

Prints how often keyword, semantic and hybrid search find the right page in their top 10, and how often a passage that contains the evidence, with and without company and year filters. It also lists the misses. It usually takes about 30 seconds, or 80 with `--rerank`, and longer on a slow connection. The script changes nothing in the database and makes no Groq calls. How it scores is in [step 4 of the retrieval plan](../docs/plans/retrieval.md#step-4-measure-and-tune).

`--rerank` lets a small local model read each question with hybrid's 50 best passages and sort them again. The app does not use it, because it finds less of the evidence for the brief's questions ([results and reasons](../docs/plans/retrieval.md#the-reranker)). The first run downloads the model (80 MB). If that download hangs at 0%, stop it and run the command once with `HF_HUB_DISABLE_XET=1` in front.

To read the scores and misses with the passages beside them, open `notebooks/search_scores.ipynb` with the `.venv` kernel, or run it without an editor. It includes the reranker and takes about a minute and a half:

```bash
uv run --with nbconvert jupyter nbconvert --to notebook --execute --inplace notebooks/search_scores.ipynb
```

## Ask the agent a question

```bash
uv run evals/ask.py "How much did Apple spend on R&D in fiscal 2025?"
```

Prints each step as it happens, then the tokens per Groq request, the answer, its citations with the page, the start of the passage and the SEC link, and its calculations. It changes nothing in the database. The chat uses the agent too, through the same `answer_question`.

Add `--save answer.json` to keep the result, with all the passages that the model was shown. The file is also written when there is no answer.

In a notebook, the same steps appear below the cell:

```python
from evals.ask import ask

await ask("How much did Apple spend on R&D in fiscal 2025?")
```

To follow one question through the search, the agent and the grounding check, one step per cell, open `notebooks/research_pipeline.ipynb` with the `.venv` kernel. The [assistant README](app/assistant/README.md) explains the same steps with diagrams. Running all cells asks Groq two questions, and stops at section 2.2 if the answer to the first is refused. [Some correct answers](app/grounding/README.md#what-it-still-wrongly-refuses) are still sent back for a correction, which costs another request.

To read the answers to the brief's 10 questions, with their passages and a verdict for each, open `notebooks/brief_questions.ipynb`. It reads the saved results in `evals/answers/`, where files that start with `round_2_` or `round_3_` are from the times that question 10 was asked again, and uses neither Groq nor the database.

- **This calls Groq.** A question takes 2 to 9 requests of the 100 a day.
- **`question_asked`**: the question. The chat logs it too, so a failed one can be traced, although it is not saved.
- **`asking_groq` and `groq_replied`**: one request, and the tokens it took. A long gap between them is Groq working on its reply.
- **`search_filings` and `passages_shown`**: what the model searched for, and the passages it got, by ID.
- **`answer_passed_check`**: every figure and citation in the answer passed.
- **`waiting_for_groq`**: the 8,000 tokens for this minute are used up. The agent waits as long as Groq asks, at most a minute at a time, and then goes on by itself. A question about several companies or years can take several minutes.
- **"Groq's daily limit was reached"**: it does not wait for that one. The message says when to try again.
- **"The model gave no usable answer"**: it ran out of requests, or Groq rejected its answers. Ask again, or about fewer companies or years.
- **"Groq rejected this response"**, in the token list: the model called a tool wrongly. The line shows what it wrote. It usually gets another try.
- **`answer_failed_check`**: the answer had a figure, quote or citation that its passages do not support, or a wrong calculation. The line lists the problems. The model may correct it once.
- **`answer_repaired`**: the program put [small slips](app/grounding/README.md#small-slips-are-repaired) right, and lists each change.
- **`made_room`**: passages that the answer does not cite were removed, so that the correction fits.
- **`request_made_smaller`**: Groq refused a request as too large, by `over_by` tokens. The passages in `removed` were taken out, and the request is sent again, at most twice.
- **"This question needs more text than Groq accepts at once"**: a request was over 8,000 tokens by Groq's count, and could not be made small enough. The count is in the line `request_too_large`. It is [larger than our own estimate](../docs/plans/grounding.md#the-size-that-groq-counts), so this can happen with questions that need several searches. After an `answer_failed_check` line, it was the request to correct the answer. The line also has your Groq organisation's ID, so take that out before sharing it.
- **"The model's answer did not pass the check against the filings, even after a correction"**: the second try failed too, so there is no answer. That does not mean that the filings lack it, or that the question was too broad. The `answer_failed_check` lines show both tries.

Every figure in an answer is in the passage cited for it, or is the result of a calculation that was repeated. The [check](app/grounding/README.md) does not prove that a figure is from the right year or segment, and **claims without figures are not checked at all**. Three answers with [wrong claims](../docs/plans/grounding.md#round-3-the-fixes-and-the-check-of-quotes) have passed, so compare it with the filing before relying on it. To change how the agent behaves, edit `app/assistant/instructions.md`. The field descriptions in `outputs.py` and the tools' docstrings in `agent.py` are part of the prompt too. How it works is in [architecture.md](../docs/architecture.md#backend-llm-layer).

## Change the database

`DATABASE_URL` points at the live Supabase project, so `upgrade head` changes the real database.

1. Edit or add a model in `app/database/models/`. Import a new model in its `__init__.py`, or Alembic won't see it.
2. Generate a migration: `uv run alembic revision --autogenerate -m "<change>"`
3. Review the file in `alembic/versions/`. For a new table, also enable RLS and revoke the default grants, as in `0002_restrict_access.py`.
4. Preview the SQL without running it: `uv run alembic upgrade head --sql`
5. Apply it: `uv run alembic upgrade head`
6. Run the live tests, which check that the anon key can't read any table.

`uv run alembic current` shows the applied version, and `uv run alembic check` shows whether the models and database differ.

## Manage dependencies

```bash
uv add <package>
uv add --dev <package>
uv remove <package>
```

Commit `pyproject.toml` and `uv.lock` together. Read the dependency policy in [CLAUDE.md](../CLAUDE.md) before adding a runtime package.

## Add a setting

Add it to `app/config.py`, `.env.example` and your `.env`. A variable in `.env` that `config.py` doesn't define stops the app from starting. Also add it to `ENV` in `tests/test_config.py`.
