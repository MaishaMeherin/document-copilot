import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.chat import router as chat_router
from app.api.errors import add_error_handlers
from app.config import settings
from app.database.engine import create_search_engine
from app.database.supabase import create_admin_client
from app.retrieval.embeddings import load_model
from app.retrieval.retriever import DocumentRetriever


def configure_logging() -> None:
    # Readable logs in a terminal, one JSON object per line when deployed.
    renderers = (
        [structlog.dev.ConsoleRenderer()]
        if sys.stdout.isatty()
        else [structlog.processors.format_exc_info, structlog.processors.JSONRenderer()]
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            *renderers,
        ]
    )


configure_logging()
log = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    log.info("startup", groq_model=settings.groq_model, embedding_model=settings.embedding_model)
    app.state.supabase = await create_admin_client()
    started = time.perf_counter()
    model = load_model()
    log.info("embedding_model_loaded", seconds=round(time.perf_counter() - started, 1))
    engine = create_search_engine()
    app.state.engine = engine
    app.state.retriever = DocumentRetriever(engine, model)
    yield
    await engine.dispose()
    log.info("shutdown")


app = FastAPI(title="Document Copilot", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)

add_error_handlers(app)
app.include_router(chat_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
