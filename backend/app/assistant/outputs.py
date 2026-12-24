"""What the model returns. It reads the descriptions here, so they are part of the prompt."""

from pydantic import BaseModel, Field


class Citation(BaseModel):
    passage_id: str = Field(description='The ID of a passage that a tool returned, such as "P3"')


class GroundedAnswer(BaseModel):
    """The answer to the analyst's question."""

    # First, so that the model works them out before it writes the answer.
    calculations: list[str] = Field(
        default=[],
        description="One for each figure that you calculated, with the figures exactly as the "
        'passages have them, and their IDs: "24,631 / 90,757 = 27.1% [P5]"',
    )
    answer: str = Field(
        description="The answer, with a passage ID such as [P3] after each claim, and (calculated) "
        "after each figure that you calculated"
    )
    citations: list[Citation] = Field(
        description="One for each passage ID in the answer. Empty if the filings do not answer it"
    )
    # True unless the model says otherwise, so an answer without citations fails by default.
    answered: bool = Field(
        default=True,
        description="False if the filings do not answer the question, or if you must decline it",
    )
