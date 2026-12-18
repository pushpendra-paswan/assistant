import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Note


async def add(session: AsyncSession, note: Note) -> Note:
    session.add(note)
    await session.flush()
    return note


async def list_newest_first(
    session: AsyncSession, user_id: uuid.UUID, limit: int | None
) -> list[Note]:
    # With None, SQLAlchemy adds no limit to the query.
    result = await session.scalars(
        select(Note).where(Note.user_id == user_id).order_by(Note.created_at.desc()).limit(limit)
    )
    return list(result)
