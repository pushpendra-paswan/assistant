from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

# The longest a request waits for a free connection when all are busy. The pool
# gives one back within milliseconds normally, so 10 s means something is stuck.
POOL_TIMEOUT_SECONDS = 10
# The database runs next to the app, so connecting takes milliseconds. After 5 s
# it is down, and the request should fail instead of waiting.
CONNECT_TIMEOUT_SECONDS = 5
# Our queries take milliseconds, even the vector search. PostgreSQL cancels one
# that runs longer than 10 s, so a stuck query cannot hold a connection. Queries
# are not retried: a write could run twice, and the connection check already
# replaces broken connections.
STATEMENT_TIMEOUT_MS = 10_000

engine = create_async_engine(
    settings.sqlalchemy_url,
    # Test each connection before using it. After a database restart the old
    # connections are broken, and without this the next request would fail.
    pool_pre_ping=True,
    # The defaults, written out so the connection budget is visible: 5 kept
    # open, and up to 10 more while many requests run at once.
    pool_size=5,
    max_overflow=10,
    pool_timeout=POOL_TIMEOUT_SECONDS,
    connect_args={
        # Shown in pg_stat_activity, so the connections can be counted.
        "application_name": "assistant",
        "connect_timeout": CONNECT_TIMEOUT_SECONDS,
        # Sets statement_timeout for every session on this connection.
        "options": f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
    },
)

# By default a commit expires loaded objects, and reading them again triggers a
# hidden query. An async session cannot do that, so the read would fail.
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
