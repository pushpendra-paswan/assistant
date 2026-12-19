import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastmcp import Client
from langchain.mcp import MCPAdapter
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.ai.graph import build_graph
from app.api import auth, chat, conversations, documents, notes
from app.config import settings

# Print our own INFO logs, such as the tool calls. Libraries still print only
# warnings and errors.
logging.basicConfig()
logging.getLogger("app").setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # A string in "auth" is sent as "Authorization: Bearer <key>" with every
    # request, also by the tools loaded here when they are called later.
    client = Client(settings.mcp_url, auth=settings.mcp_api_key.get_secret_value())
    async with MCPAdapter(client) as adapter:
        mcp_tools = await adapter.list_tools()
    # The connection is closed here on purpose. Each tool call opens its own, so
    # the tools work again after the MCP server restarts.

    # One pool for the checkpointer and the store. Each request borrows a
    # connection and gives it back, so many requests can run at the same time.
    # The app runs inside the "async with", and the pool closes at shutdown.
    async with AsyncConnectionPool(
        settings.database_url,
        # Keep one connection ready, and open more only when requests need them.
        min_size=1,
        # The most this pool opens. See the connection budget in PROJECT_CONTEXT.md.
        max_size=10,
        # The "async with" opens the pool. Opening it in the constructor is deprecated.
        open=False,
        # Test each connection before handing it out. After a database restart
        # the old connections are broken, and without this they would fail.
        check=AsyncConnectionPool.check_connection,
        kwargs={
            # LangGraph needs these three. setup() creates indexes that cannot
            # run inside a transaction, so every statement commits by itself.
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            # Shown in pg_stat_activity, so the connections can be counted.
            "application_name": "assistant-langgraph",
        },
    ) as pool:
        checkpointer = AsyncPostgresSaver(pool)
        store = AsyncPostgresStore(pool)
        await checkpointer.setup()
        await store.setup()
        app.state.graph = build_graph(mcp_tools, checkpointer, store)
        yield


app = FastAPI(title="Personal AI Assistant", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(conversations.router)
app.include_router(chat.router)
app.include_router(documents.router)
app.include_router(notes.router)
# Last, because "/" matches every path that no router has handled.
app.mount("/", StaticFiles(directory="frontend", html=True))
