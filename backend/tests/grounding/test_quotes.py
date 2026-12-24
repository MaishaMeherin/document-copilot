import json
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest

from app.assistant.outputs import Citation, GroundedAnswer
from app.grounding.validator import find_cited_ids, find_problems
from app.retrieval.passages import SourcePassage

ANSWERS = Path(__file__).parents[2] / "evals" / "answers"

# From Microsoft's 10-K for fiscal 2025, page 40, and Alphabet's, page 28.
MARGIN = """\
•Gross margin increased $8.2 billion or 14% driven by growth in Azure. Gross margin percentage \
decreased driven by the impact of scaling our AI infrastructure, offset in part by efficiency \
gains in Azure.

•Operating expenses increased $1.5 billion or 7% driven by investments in cloud and AI \
engineering."""
AFFECTS = """\
We may monetize differently than our historical consumer and enterprise offerings which could \
affect revenue growth rates and margin trends. We face competition, which may affect our \
company's revenues."""


def make_passage(text: str) -> SourcePassage:
    return SourcePassage(
        chunk_id=UUID(int=1),
        ticker="MSFT",
        company="Microsoft Corporation",
        form="10-K",
        fiscal_year=2025,
        filing_date=date(2025, 7, 30),
        page=40,
        section="Item 7. > Intelligent Cloud",
        text=text,
        source_url="https://www.sec.gov/msft.htm",
    )


PASSAGES = {"P1": make_passage(MARGIN), "P2": make_passage(AFFECTS)}


def check(text: str) -> list[str]:
    answer = GroundedAnswer(answer=text, citations=[])
    answer.citations = [Citation(passage_id=each) for each in find_cited_ids(answer)]
    return find_problems(answer, PASSAGES)


@pytest.mark.parametrize(
    "text",
    [
        'It fell because of "the impact of scaling our AI infrastructure" [P1].',
        # Other quotation marks, capitals, spaces, dashes and punctuation do not matter.
        "It fell because of “The impact of  scaling our AI\u202finfrastructure,” it says [P1].",
        "It fell because of 'the impact of scaling our AI infrastructure' [P1].",
        "Competition ‘may affect our company’s revenues’ [P2].",
        "Competition 'may affect our company's revenues' [P2].",
        # Words may be left out, if the answer shows it.
        'AI "could affect ... margin trends" [P2].',
        'AI "could affect … margin trends [...] which may affect" revenues [P2].',
        '[P1] says "scaling [its] AI infrastructure".',
        # It may be in any of the passages cited for it.
        'It fell because of "scaling our AI infrastructure" [P2][P1].',
        # A full stop inside the quote does not end the sentence that has the citation.
        '"Driven by growth in Azure. Gross margin percentage decreased" is the reason [P1].',
        'It says: "offset in part by efficiency gains in Azure." [P1] It grew "7%" [P1].',
        'It says: "offset in part by efficiency gains in Azure [P1]."',
        "| Company | Reason |\n| - | - |\n| Microsoft | “scaling our AI infrastructure” [P1] |",
        # The model also sees the headings above a passage.
        'The part "Intelligent Cloud" has the reason [P1].',
        # Not quotes.
        "It sells 5\" and 7\" screens, and its rivals' and customers' plans differ [P1].",
        "The company's margin fell, and its rivals' didn't [P1].",
    ],
)
def test_accepts_the_words_of_the_cited_passage(text: str) -> None:
    assert check(text) == []


@pytest.mark.parametrize(
    ("text", "quote", "cited"),
    [
        ('Scaling AI "reduced operating margins" [P1].', "reduced operating margins", "P1"),
        (
            "Scaling AI “reduced operating margins” [P1][P2].",
            "reduced operating margins",
            "P1 or P2",
        ),
        ("Scaling AI 'reduced operating margins' [P1].", "reduced operating margins", "P1"),
        # Right words, wrong passage.
        ('AI "could affect revenue growth rates" [P1].', "could affect revenue growth rates", "P1"),
        # Another word in between must be shown.
        ('AI "could affect margin trends" [P2].', "could affect margin trends", "P2"),
        # Both parts are there, but the other way round.
        ("AI “may affect … margin trends” [P2].", "may affect … margin trends", "P2"),
        # Only whole words count.
        ('It fell because of "scaling our AI infra" [P1].', "scaling our AI infra", "P1"),
        ('It is "growth in Azure" [P1] and "growth in AWS" [P1].', "growth in AWS", "P1"),
        ('It fell because of "caling our AI" [P1].', "caling our AI", "P1"),
        ("| Reason |\n| - |\n| “lower prices” [P1] |", "lower prices", "P1"),
        # A quote or an apostrophe inside the quote does not end it.
        ('It fell because of “scaling "our" AI badly” [P1].', 'scaling "our" AI badly', "P1"),
        ("It 'may hurt our company's revenues' [P2].", "may hurt our company's revenues", "P2"),
        # The model sometimes writes the brackets of a citation like this.
        ("It is “growth in AWS” 【P1】.", "growth in AWS", "P1"),
    ],
)
def test_refuses_other_words(text: str, quote: str, cited: str) -> None:
    (problem,) = check(text)
    assert problem.startswith(f'"{quote}" is not in {cited}, which you cite for it.')
    assert "without quotation marks" in problem


def test_a_quote_needs_a_citation() -> None:
    (problem,) = check('Margins fell [P1]. It was "the impact of scaling our AI infrastructure".')
    assert problem.startswith('"the impact of scaling our AI infrastructure" has no citation.')


def test_the_citation_of_the_next_sentence_is_not_for_the_quote() -> None:
    (problem,) = check('It was "growth in Azure." Margins fell [P1].')
    assert problem.startswith('"growth in Azure." has no citation.')


def test_a_quote_from_an_unknown_passage_is_reported_once() -> None:
    (problem,) = check('Scaling AI "reduced operating margins" [P9].')
    assert problem.startswith("You do not see P9")


@pytest.mark.parametrize(
    ("name", "refused"),
    [
        ("question_10", []),
        (
            "round_2_question_10",
            [
                "reduced operating margins",
                "may affect … margin trends",
                "cannot estimate the impact of generative AI models on our reported revenue or "
                "forecasted demand",
            ],
        ),
    ],
)
def test_the_real_answers_to_question_10(name: str, refused: list[str]) -> None:
    """The first has one quote, which is exact. All three of the second are not."""
    saved = json.loads((ANSWERS / f"{name}.json").read_text(encoding="utf-8"))
    answer = GroundedAnswer.model_validate(saved["answer"])
    passages = {each: SourcePassage(**passage) for each, passage in saved["passages"].items()}
    problems = find_problems(answer, passages)
    assert [problem.split('"')[1] for problem in problems] == refused
