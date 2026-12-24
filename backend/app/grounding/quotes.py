"""Check that the words in quotation marks are in the passage cited for them.

Only the words and their order count. Capitals, spaces and punctuation may differ.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from app.grounding.figures import CITATION, Span, find_citation, normalise, read_spans
from app.retrieval.passages import SourcePassage

# An apostrophe, as in "company's" and "rivals' plans", neither opens nor closes a quote.
QUOTE = re.compile(
    r"""
    “([^”\n|]+)”
    | (?<!\w)["“„«](?=\S)([^"“”„«»\n|]+)["”“»](?!\w)
    | (?<!\w)['‘](?=\S)((?:[^'‘’\n|]|(?<=\w)['’](?=\w))+)['’](?!\w)
    """,
    re.VERBOSE,
)
# Words that the answer left out or put in itself, as in "scaling [its] AI ... infrastructure".
GAP = re.compile(r"\[[^\]]*\]|…|\.\s?\.\s?\.")
# While its citation is looked up, a quote is one of these characters, which have no other meaning.
# A full stop inside a quote would otherwise end the sentence.
FIRST_STAND_IN = 0xE000


@dataclass(frozen=True)
class Quote:
    text: str
    passage_ids: tuple[str, ...]


def check_quotes(answer: str, passages: Mapping[str, SourcePassage]) -> list[str]:
    """Return what is wrong with the quotes in the answer, in words for the model."""
    problems = []
    for quote in find_quotes(answer):
        known = [passage_id for passage_id in quote.passage_ids if passage_id in passages]
        if not quote.passage_ids:
            wrong = "has no citation"
        # A passage that the model does not see is already reported.
        elif not known or any(has_quote(passages[each], quote.text) for each in known):
            continue
        else:
            wrong = f"is not in {' or '.join(known)}, which you cite for it"
        problems.append(
            f'"{quote.text}" {wrong}. Copy the exact words of the passage and cite it, or say it '
            "in your own words, without quotation marks."
        )
    return problems


def find_quotes(answer: str) -> list[Quote]:
    texts: list[str] = []

    def stand_in(match: re.Match[str]) -> str:
        text = next(group for group in match.groups() if group)
        citations = "".join(each.group() for each in CITATION.finditer(text))
        text = CITATION.sub("", text).strip()
        texts.append(text)
        end = text[-1:] if text[-1:] in ".!?" else ""
        return chr(FIRST_STAND_IN + len(texts) - 1) + citations + end

    masked = QUOTE.sub(stand_in, normalise(answer))
    return [
        Quote(texts[ord(match.group()) - FIRST_STAND_IN], find_citation(span, *split(span, match)))
        for span in read_spans(masked)
        for match in re.finditer(r"[\uE000-\uF8FF]", span.text)
    ]


def split(span: Span, match: re.Match[str]) -> tuple[str, str]:
    return span.text[: match.start()], span.text[match.end() :]


def has_quote(passage: SourcePassage, quote: str) -> bool:
    """Whether the passage, or the headings above it, has the parts of the quote in this order."""
    parts = [read_words(part) for part in GAP.split(quote)]
    pattern = ".*".join(re.escape(part) for part in parts if part.strip())
    sources = (passage.text, passage.section or "")
    return any(re.search(pattern, read_words(source)) for source in sources)


def read_words(text: str) -> str:
    """Return only the words, each between spaces, so that a part of a word does not match."""
    return "".join(f" {word} " for word in re.findall(r"\w+", normalise(text).lower()))
