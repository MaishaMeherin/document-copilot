from collections.abc import AsyncIterator

import structlog
from fastapi.responses import StreamingResponse
from pydantic_ai.ui.vercel_ai.response_types import BaseChunk, DoneChunk, ErrorChunk

from app.assistant.agent import AssistantError

log = structlog.get_logger()

AI_SDK_VERSION = 6

HEADERS = {
    "x-vercel-ai-ui-message-stream": "v1",
    "Cache-Control": "no-cache",
    # Stops proxies from holding the stream back until it is complete.
    "X-Accel-Buffering": "no",
}


async def encode_events(chunks: AsyncIterator[BaseChunk]) -> AsyncIterator[str]:
    try:
        async for chunk in chunks:
            yield encode(chunk)
    # The 200 status has already been sent, so the stream is the only way to report an error.
    except AssistantError as error:
        # Its cause, such as Groq's own message, is only for the log.
        log.warning("no_answer", message=str(error), exc_info=error.__cause__)
        yield encode(ErrorChunk(error_text=str(error)))
    except Exception:
        log.exception("chat_stream_failed")
        yield encode(ErrorChunk(error_text="Something went wrong. Please try again."))
    yield encode(DoneChunk())


def encode(chunk: BaseChunk) -> str:
    return f"data: {chunk.encode(AI_SDK_VERSION)}\n\n"


def stream_response(chunks: AsyncIterator[BaseChunk]) -> StreamingResponse:
    return StreamingResponse(encode_events(chunks), media_type="text/event-stream", headers=HEADERS)
