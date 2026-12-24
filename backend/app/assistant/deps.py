from collections.abc import Callable
from dataclasses import dataclass, field

from app.retrieval.passages import SourcePassage
from app.retrieval.retriever import DocumentRetriever


@dataclass
class DocumentAgentDeps:
    """What the agent's tools work with. Make a new one for each question."""

    retriever: DocumentRetriever
    # Called with a text for the user at each step, such as "Reading your question".
    report: Callable[[str], None] = lambda text: None
    # Every passage shown to the model, by the short ID that it cites, such as "P3".
    passages: dict[str, SourcePassage] = field(default_factory=dict)
    # The IDs of those that it still sees, oldest first. The others were removed to make room.
    visible: list[str] = field(default_factory=list)
    # What the model asked to keep with its last tool call.
    keep: list[str] = field(default_factory=list)
    # What an answer that failed the grounding check cites. Its correction needs these.
    cited: list[str] = field(default_factory=list)
    # The passages taken out of the current request, one list for each time that Groq refused it as
    # too large.
    dropped: list[list[str]] = field(default_factory=list)
    # Whether an answer already failed the grounding check. The model may correct it only once.
    has_failed_check: bool = False
