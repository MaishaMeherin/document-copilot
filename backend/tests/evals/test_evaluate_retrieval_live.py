"""These tests change nothing. The first reads the live database, and expects all 25 filings."""

import asyncio
from uuid import UUID

import pytest
from fastembed.rerank.cross_encoder import TextCrossEncoder

from app.database.engine import create_search_engine
from app.retrieval.embeddings import load_model
from app.retrieval.passages import SearchFilters
from app.retrieval.retriever import DocumentRetriever
from evals.evaluate_retrieval import HYBRID, RERANKER, build_filters, load_questions, search_all

pytestmark = pytest.mark.integration


def test_hybrid_is_scored_on_what_the_app_would_find() -> None:
    questions = load_questions()
    asked = [questions.lookups[0], questions.lookups[-1], questions.brief[2]]
    searches = [(question.question, build_filters(question)) for question in asked]
    searches.append((asked[0].question, SearchFilters()))

    async def run() -> tuple[list[list[UUID]], list[list[UUID]]]:
        engine, model = create_search_engine(), load_model()
        rankings = await search_all(engine, model, searches)
        retriever = DocumentRetriever(engine, model)
        passages = [await retriever.search(*search) for search in searches]
        await engine.dispose()
        return (
            [[result.chunk_id for result in ranking[:10]] for ranking in rankings[HYBRID]],
            [[passage.chunk_id for passage in found] for found in passages],
        )

    scored, returned = asyncio.run(run())
    assert scored == returned


def test_the_reranker_returns_a_score_for_each_passage_in_order() -> None:
    passages = ["The weather was mild.", "R&D expense was $34.6 billion.", "Shares fell."]
    scores = list(TextCrossEncoder(RERANKER).rerank("How much was R&D expense?", passages))
    assert len(scores) == 3
    assert max(scores) == scores[1]
