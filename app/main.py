import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore

from app.ai.graph import builder
from app.api import chat, conversations, documents, notes
from app.config import settings

# Print our own INFO logs, such as the tool calls. Libraries still print only
# warnings and errors.
logging.basicConfig()
logging.getLogger("app").setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # The app runs inside the "async with", so the checkpointer and the store
    # keep their database connections open until shutdown.
    async with (
        AsyncPostgresSaver.from_conn_string(settings.database_url) as checkpointer,
        AsyncPostgresStore.from_conn_string(settings.database_url) as store,
    ):
        await checkpointer.setup()
        await store.setup()
        app.state.graph = builder.compile(checkpointer=checkpointer, store=store)
        yield


app = FastAPI(title="Personal AI Assistant", lifespan=lifespan)
app.include_router(conversations.router)
app.include_router(chat.router)
app.include_router(documents.router)
app.include_router(notes.router)
# Last, because "/" matches every path that no router has handled.
app.mount("/", StaticFiles(directory="frontend", html=True))
