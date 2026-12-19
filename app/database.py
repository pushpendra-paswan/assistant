from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

engine = create_async_engine(
    settings.sqlalchemy_url,
    # Test each connection before using it. After a database restart the old
    # connections are broken, and without this the next request would fail.
    pool_pre_ping=True,
    # The defaults, written out so the connection budget is visible: 5 kept
    # open, and up to 10 more while many requests run at once.
    pool_size=5,
    max_overflow=10,
    # Shown in pg_stat_activity, so the connections can be counted.
    connect_args={"application_name": "assistant"},
)

# By default a commit expires loaded objects, and reading them again triggers a
# hidden query. An async session cannot do that, so the read would fail.
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
