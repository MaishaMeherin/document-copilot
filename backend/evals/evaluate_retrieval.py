"""Score the search against the questions in retrieval_questions.json, and list the misses.

There are two ways to count a result. By page, it only has to be on an expected page, which is
what the target uses. By passage, which is stricter, it must also contain the evidence.

It only reads the database, calls no LLM, and usually takes about 30 seconds, or longer on a
slow connection. Run from backend/ with:
    uv run evals/evaluate_retrieval.py

Add --rerank to also score hybrid search with a local reranker, which reads each question
together with each of its 50 candidates. That takes about a minute more. The app does not use it,
because it finds less evidence for the brief's questions: see docs/plans/retrieval.md.
"""

import argparse
import asyncio
import re
from collections.abc import Sequence
from dataclasses import dataclass
from math import log2
from pathlib import Path
from statistics import mean, median
from time import perf_counter
from typing import NamedTuple
from uuid import UUID

from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from pydantic import BaseModel
from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.database.engine import create_search_engine
from app.database.models import DocumentChunk, SourceDocument
from app.retrieval.embeddings import embed_question, load_model
from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.passages import SearchFilters, SourcePassage
from app.retrieval.queries import load_passages, search_by_keywords, search_by_meaning

QUESTIONS_FILE = Path(__file__).with_name("retrieval_questions.json")

KEYWORD, SEMANTIC, HYBRID, RERANKED = "keyword", "semantic", "hybrid", "reranked"
METHODS = (KEYWORD, SEMANTIC, HYBRID)
WITH_FILTERS, WITHOUT_FILTERS = "with filters", "without filters"
SETTINGS = (WITH_FILTERS, WITHOUT_FILTERS)

# Only the first 10 results count. The rest show how far down a missed page is.
CUTOFF = 10
DEPTH = 50

# Hybrid search with filters must find the right page for this many of the 15 lookups.
TARGET = 14

# How many searches run at once. Few, because the database is small and also serves the app.
CONNECTIONS = 3

RERANKER = "Xenova/ms-marco-MiniLM-L-6-v2"
# Passages read at once. One was as fast as 16 or 64 in a test, and used the least memory.
RERANK_BATCH_SIZE = 1


class Result(NamedTuple):
    """A chunk that a search found, and the page it is on."""

    chunk_id: UUID
    ticker: str
    fiscal_year: int
    page: int | None

    def __str__(self) -> str:
        return f"{self.ticker} {self.fiscal_year} p. {self.page}"


class Evidence(BaseModel):
    """Something the answer needs. Any one of its pages is enough."""

    ticker: str
    fiscal_year: int
    pages: list[int]
    # Words from the filing that show the evidence. Any one of them is enough.
    phrases: list[str]
    needs: str | None = None
    # The saved chunks on those pages with one of the phrases. Not in the file: they are looked
    # up for each run, because saving a filing again changes its chunk IDs.
    chunk_ids: set[UUID] = set()

    def __str__(self) -> str:
        pages = " or ".join(str(page) for page in self.pages)
        place = f"{self.ticker} {self.fiscal_year} p. {pages}"
        return f"{self.needs}: {place}" if self.needs else place


class Question(BaseModel):
    question: str
    answer: str | None = None
    expected: list[Evidence]


class Questions(BaseModel):
    lookups: list[Question]
    brief: list[Question]


# For each method, one ranked list of results per question, best first.
Rankings = dict[str, list[list[Result]]]


@dataclass(frozen=True)
class Evaluation:
    """What each method found, for the lookups followed by the brief's questions."""

    questions: Questions
    rankings: dict[str, Rankings]  # by setting: with or without filters
    rerank_seconds: float | None = None  # per search, without loading the passages

    @property
    def methods(self) -> tuple[str, ...]:
        return tuple(self.rankings[WITH_FILTERS])

    def get_lookups(self, setting: str, method: str) -> list[tuple[Question, list[Result]]]:
        count = len(self.questions.lookups)
        found = self.rankings[setting][method][:count]
        return list(zip(self.questions.lookups, found, strict=True))

    def get_brief(self, setting: str, method: str) -> list[tuple[Question, list[Result]]]:
        count = len(self.questions.lookups)
        found = self.rankings[setting][method][count:]
        return list(zip(self.questions.brief, found, strict=True))


@dataclass(frozen=True)
class LookupScore:
    setting: str
    method: str
    pages: int  # lookups with the right page in the top 10
    hit: float
    ndcg: float
    passages: int  # lookups with a passage that contains the evidence in the top 10


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the search against the 25 questions.")
    parser.add_argument("--rerank", action="store_true", help="also score the local reranker")
    options = parser.parse_args()
    started = perf_counter()
    print("Running the searches, which usually takes about 30 seconds...", flush=True)
    evaluation = asyncio.run(evaluate(options.rerank))
    print_report(evaluation)
    print(f"\nTook {perf_counter() - started:.0f} seconds")


def load_questions() -> Questions:
    return Questions.model_validate_json(QUESTIONS_FILE.read_text(encoding="utf-8"))


async def evaluate(rerank: bool = False) -> Evaluation:
    questions = load_questions()
    everything = [*questions.lookups, *questions.brief]
    count = len(everything)
    searches = [(question.question, build_filters(question)) for question in everything]
    searches += [(question.question, SearchFilters()) for question in everything]

    engine = create_search_engine().execution_options(postgresql_readonly=True)
    rankings, _ = await asyncio.gather(
        search_all(engine, load_model(), searches),
        find_evidence_chunks(engine, [e for question in everything for e in question.expected]),
    )
    seconds = None
    if rerank:
        asked = [question for question, _ in searches]
        rankings[RERANKED], seconds = await rerank_all(
            engine, TextCrossEncoder(RERANKER), asked, rankings[HYBRID]
        )
    await engine.dispose()
    return Evaluation(
        questions,
        {
            WITH_FILTERS: {method: lists[:count] for method, lists in rankings.items()},
            WITHOUT_FILTERS: {method: lists[count:] for method, lists in rankings.items()},
        },
        seconds,
    )


def build_filters(question: Question) -> SearchFilters:
    """Limit the search to the companies and years that the question is about."""
    return SearchFilters(
        tickers=sorted({evidence.ticker for evidence in question.expected}),
        fiscal_years=sorted({evidence.fiscal_year for evidence in question.expected}),
    )


async def search_all(
    engine: AsyncEngine, model: TextEmbedding, searches: Sequence[tuple[str, SearchFilters]]
) -> Rankings:
    """Return what each method finds for each search, best first.

    Hybrid combines the two lists in the same way as DocumentRetriever.search, instead of
    calling it, which would run both searches again and download every passage. A live test
    checks that the results are the same.
    """
    waiting = iter(enumerate(searches))
    found: dict[int, dict[str, list[Result]]] = {}

    async def work() -> None:
        # Keep one connection for many searches, because opening one takes about 3 seconds.
        async with engine.connect() as connection:
            for number, (question, filters) in waiting:
                embedding = await asyncio.to_thread(embed_question, model, question)
                [semantic] = await search_by_meaning(connection, embedding, [filters])
                keyword = await search_by_keywords(connection, question, filters)
                hybrid = reciprocal_rank_fusion([semantic, keyword])
                results = await load_results(connection, hybrid)
                found[number] = {
                    KEYWORD: [results[chunk_id] for chunk_id in keyword],
                    SEMANTIC: [results[chunk_id] for chunk_id in semantic],
                    HYBRID: [results[chunk_id] for chunk_id in hybrid[:DEPTH]],
                }

    await asyncio.gather(*(work() for _ in range(CONNECTIONS)))
    return {method: [found[n][method] for n in range(len(searches))] for method in METHODS}


async def rerank_all(
    engine: AsyncEngine,
    reranker: TextCrossEncoder,
    questions: Sequence[str],
    rankings: Sequence[list[Result]],
) -> tuple[list[list[Result]], float]:
    """Sort each question's results again, by reading them. Also return the median seconds.

    Loading the passages takes longer than reading them, so the next ones load meanwhile. The
    seconds leave that out.
    """
    waiting = iter(enumerate(zip(questions, rankings, strict=True)))
    texts: dict[UUID, str] = {}
    reranked: dict[int, list[Result]] = {}
    seconds = []
    # The reranker uses several cores, so two at once would slow each other down.
    one_at_a_time = asyncio.Lock()

    async def work() -> None:
        async with engine.connect() as connection:
            for number, (question, ranking) in waiting:
                missing = [r.chunk_id for r in ranking if r.chunk_id not in texts]
                for passage in await load_passages(connection, missing):
                    texts[passage.chunk_id] = add_context(passage)
                found = [texts[result.chunk_id] for result in ranking]
                async with one_at_a_time:
                    started = perf_counter()
                    scores = await asyncio.to_thread(score_passages, reranker, question, found)
                    seconds.append(perf_counter() - started)
                pairs = zip(scores, ranking, strict=True)
                best_first = sorted(pairs, key=lambda pair: pair[0], reverse=True)
                reranked[number] = [result for _, result in best_first]

    await asyncio.gather(*(work() for _ in range(CONNECTIONS)))
    return [reranked[number] for number in range(len(rankings))], median(seconds)


def score_passages(reranker: TextCrossEncoder, question: str, texts: Sequence[str]) -> list[float]:
    """Score how well each passage answers the question. Only the order of scores matters."""
    return list(reranker.rerank(question, texts, batch_size=RERANK_BATCH_SIZE))


def add_context(passage: SourcePassage) -> str:
    """Put the company, year and headings in front, as in the text that was embedded.

    The passage itself often names neither, and the question usually does.
    """
    headings = passage.section.split(" > ") if passage.section else []
    context = f"{passage.company} | Fiscal year {passage.fiscal_year} | 10-K"
    return "\n".join([context, *headings, passage.text])


async def load_results(
    connection: AsyncConnection, chunk_ids: Sequence[UUID]
) -> dict[UUID, Result]:
    query = (
        select(
            DocumentChunk.id, SourceDocument.ticker, SourceDocument.fiscal_year, DocumentChunk.page
        )
        .join(SourceDocument, SourceDocument.id == DocumentChunk.document_id)
        .where(DocumentChunk.id.in_(chunk_ids))
    )
    return {row.id: Result(*row) for row in await connection.execute(query)}


async def find_evidence_chunks(engine: AsyncEngine, expected: Sequence[Evidence]) -> None:
    """Fill in the chunks that contain each piece of evidence."""
    place = (SourceDocument.ticker, SourceDocument.fiscal_year, DocumentChunk.page)
    pages = {(e.ticker, e.fiscal_year, page) for e in expected for page in e.pages}
    query = (
        select(DocumentChunk.id, *place, DocumentChunk.content)
        .join(SourceDocument, SourceDocument.id == DocumentChunk.document_id)
        .where(tuple_(*place).in_(pages))
    )
    async with engine.connect() as connection:
        chunks = [(Result(*row), text) for *row, text in await connection.execute(query)]
    for evidence in expected:
        evidence.chunk_ids = {
            result.chunk_id
            for result, text in chunks
            if is_on_page(evidence, result) and find_phrase(evidence.phrases, text)
        }
        # Otherwise it would count as a miss for every search.
        if not evidence.chunk_ids:
            raise ValueError(f"No saved chunk contains the evidence: {evidence}")


def find_phrase(phrases: Sequence[str], text: str) -> re.Match[str] | None:
    """Return where the first of the phrases is in the text, whatever the case and spacing."""
    patterns = (r"\s+".join(map(re.escape, phrase.split())) for phrase in phrases)
    return re.search("|".join(patterns), text, re.IGNORECASE)


def is_on_page(evidence: Evidence, result: Result) -> bool:
    return (
        result.ticker == evidence.ticker
        and result.fiscal_year == evidence.fiscal_year
        and result.page in evidence.pages
    )


def find_page(evidence: Evidence, ranking: Sequence[Result]) -> int | None:
    """Return the position of the first result on one of the evidence's pages, from 1."""
    return next((n for n, r in enumerate(ranking, start=1) if is_on_page(evidence, r)), None)


def find_passage(evidence: Evidence, ranking: Sequence[Result]) -> int | None:
    """Return the position of the first result that contains the evidence, from 1."""
    return next((n for n, r in enumerate(ranking, 1) if r.chunk_id in evidence.chunk_ids), None)


def score_ndcg(evidence: Evidence, ranking: Sequence[Result]) -> float:
    """Score 1 for the right page in first place, less for each place below, and 0 for a miss.

    One page is enough to answer, so further right pages add nothing. The best possible score
    is then 1, and NDCG needs no division by it.
    """
    position = find_page(evidence, ranking[:CUTOFF])
    return 1 / log2(position + 1) if position else 0.0


def count_pages(question: Question, ranking: Sequence[Result]) -> int:
    """Count the pieces of evidence with a page in the top 10."""
    return sum(find_page(e, ranking[:CUTOFF]) is not None for e in question.expected)


def count_passages(question: Question, ranking: Sequence[Result]) -> int:
    """Count the pieces of evidence with a passage that contains them in the top 10."""
    return sum(find_passage(e, ranking[:CUTOFF]) is not None for e in question.expected)


def score_lookups(evaluation: Evaluation) -> list[LookupScore]:
    scores = []
    for setting in SETTINGS:
        for method in evaluation.methods:
            # Each lookup needs one piece of evidence.
            lookups = evaluation.get_lookups(setting, method)
            pages = sum(count_pages(*lookup) for lookup in lookups)
            ndcg = mean(score_ndcg(question.expected[0], found) for question, found in lookups)
            passages = sum(count_passages(*lookup) for lookup in lookups)
            scores.append(LookupScore(setting, method, pages, pages / len(lookups), ndcg, passages))
    return scores


def print_report(evaluation: Evaluation) -> None:
    print_lookup_scores(evaluation)
    print_brief_scores(evaluation)
    print_lookup_misses(evaluation)
    print_brief_misses(evaluation)


def print_lookup_scores(evaluation: Evaluation) -> None:
    count = len(evaluation.questions.lookups)
    print(f"\n=== {count} lookups: found in the top {CUTOFF} ===")
    print(f"{'':28}{'Page':>8}{'Hit@10':>9}{'NDCG@10':>9}{'Passage':>9}")
    for score in score_lookups(evaluation):
        print(
            f"{f'{score.method}, {score.setting}':28}{f'{score.pages}/{count}':>8}"
            f"{score.hit:>9.2f}{score.ndcg:>9.2f}{f'{score.passages}/{count}':>9}"
        )
        if (score.method, score.setting) == (HYBRID, WITH_FILTERS):
            target = score
    verdict = "reached" if target.pages >= TARGET else "MISSED"
    print(f"Target, for hybrid with filters: {TARGET}/{count} pages, {verdict} with {target.pages}")
    if evaluation.rerank_seconds:
        print(f"Reranking {DEPTH} passages takes {evaluation.rerank_seconds:.2f} s per search")


def print_brief_scores(evaluation: Evaluation) -> None:
    print(f"\n=== The brief's questions: evidence found in the top {CUTOFF} (no target yet) ===")
    methods = evaluation.methods
    width = 10 * len(methods)
    print(f"{'':36}{'With filters':^{width}}{'Without filters':^{width}}")
    print(f"{'By page':36}" + "".join(f"{method:>10}" for method in methods) * len(SETTINGS))
    columns = [evaluation.get_brief(setting, method) for setting in SETTINGS for method in methods]
    for number, row in enumerate(zip(*columns, strict=True), start=1):
        question = row[0][0]
        cells = "".join(f"{f'{count_pages(*r)}/{len(question.expected)}':>10}" for r in row)
        print(f"{number:>2}. {question.question[:30]:32}{cells}")
    total = sum(len(question.expected) for question in evaluation.questions.brief)
    for name, count in {"All, by page": count_pages, "All, by passage": count_passages}.items():
        sums = [sum(count(*result) for result in column) for column in columns]
        print(f"{name:36}" + "".join(f"{f'{found}/{total}':>10}" for found in sums))
        print(f"{'':36}" + "".join(f"{found / total:>10.0%}" for found in sums))


def print_lookup_misses(evaluation: Evaluation) -> None:
    print(f"\n=== Lookups without the evidence in the top {CUTOFF} ===")
    for setting in SETTINGS:
        for method in evaluation.methods:
            misses = [
                (question, ranking)
                for question, ranking in evaluation.get_lookups(setting, method)
                if not count_passages(question, ranking)
            ]
            print(f"{method}, {setting}: {len(misses) or 'none'}")
            for question, ranking in misses:
                evidence = question.expected[0]
                print(f"  - {question.question}")
                print(f"      expected {evidence}")
                print(f"      page {describe(find_page(evidence, ranking))}")
                print(f"      passage {describe(find_passage(evidence, ranking))}")
                print(f"      first results: {', '.join(map(str, ranking[:3])) or 'none'}")


def print_brief_misses(evaluation: Evaluation) -> None:
    print("\n=== The brief's evidence missed by hybrid, with filters ===")
    results = evaluation.get_brief(WITH_FILTERS, HYBRID)
    for number, (question, ranking) in enumerate(results, start=1):
        best = ranking[:CUTOFF]
        misses = [e for e in question.expected if not find_passage(e, best)]
        print(f"{number}. {len(misses) or 'none'}")
        for evidence in misses:
            note = " (page found, not the passage)" if find_page(evidence, best) else ""
            print(f"  - {evidence}{note}")


def describe(position: int | None) -> str:
    return f"at position {position}" if position else f"not in the top {DEPTH}"


if __name__ == "__main__":
    main()
