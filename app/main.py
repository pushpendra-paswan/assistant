import asyncio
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
from app.database import CONNECT_TIMEOUT_SECONDS, POOL_TIMEOUT_SECONDS, STATEMENT_TIMEOUT_MS
from app.services import rate_limit_service

# Print our own INFO logs, such as the tool calls. Libraries still print only
# warnings and errors.
logging.basicConfig()
logging.getLogger("app").setLevel(logging.INFO)
# The OpenAI library logs each retry at INFO, for example "Retrying request to
# /chat/completions in 0.4 seconds".
logging.getLogger("openai._base_client").setLevel(logging.INFO)

logger = logging.getLogger(__name__)

# A notes tool reads or writes a few rows, which takes milliseconds. After 10 s
# the MCP server is stuck, and the model gets an error message instead. Tool calls
# are not retried, because add_note writes data and could save a note twice.
MCP_TIMEOUT_SECONDS = 10
# When both start at once, the MCP server may not be ready yet. Listing the tools
# only reads, so it is safe to try again: 10 attempts 2 s apart wait about 20 s.
MCP_STARTUP_ATTEMPTS = 10
MCP_STARTUP_WAIT_SECONDS = 2


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # A string in "auth" is sent as "Authorization: Bearer <key>" with every
    # request, also by the tools loaded here when they are called later.
    client = Client(
        settings.mcp_url,
        auth=settings.mcp_api_key.get_secret_value(),
        timeout=MCP_TIMEOUT_SECONDS,
    )
    for attempt in range(1, MCP_STARTUP_ATTEMPTS + 1):
        try:
            async with MCPAdapter(client) as adapter:
                mcp_tools = await adapter.list_tools()
            break
        except Exception as error:
            # The app must not start without its tools, so the last failure stops it.
            if attempt == MCP_STARTUP_ATTEMPTS:
                raise
            logger.warning(
                "MCP server not ready (attempt %s of %s): %s. Trying again in %s s",
                attempt,
                MCP_STARTUP_ATTEMPTS,
                error,
                MCP_STARTUP_WAIT_SECONDS,
            )
            await asyncio.sleep(MCP_STARTUP_WAIT_SECONDS)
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
        # The same limits as the SQLAlchemy pool in app/database.py, for the same reasons.
        timeout=POOL_TIMEOUT_SECONDS,
        kwargs={
            # LangGraph needs these three. setup() creates indexes that cannot
            # run inside a transaction, so every statement commits by itself.
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            # Shown in pg_stat_activity, so the connections can be counted.
            "application_name": "assistant-langgraph",
            "connect_timeout": CONNECT_TIMEOUT_SECONDS,
            "options": f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
        },
    ) as pool:
        checkpointer = AsyncPostgresSaver(pool)
        store = AsyncPostgresStore(pool)
        await checkpointer.setup()
        await store.setup()
        app.state.graph = build_graph(mcp_tools, checkpointer, store)
        yield
    # The Redis client opens its connections by itself when first used, so only
    # the closing is done here.
    await rate_limit_service.client.aclose()


app = FastAPI(title="Personal AI Assistant", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(conversations.router)
app.include_router(chat.router)
app.include_router(documents.router)
app.include_router(notes.router)
# Last, because "/" matches every path that no router has handled.
app.mount("/", StaticFiles(directory="frontend", html=True))
