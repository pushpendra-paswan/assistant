import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Note
from app.repositories import note_repository


async def create_note(
    session: AsyncSession, user_id: uuid.UUID, title: str, content: str
) -> Note:
    note = await note_repository.add(
        session, Note(title=title, content=content, user_id=user_id)
    )
    await session.commit()
    return note


async def list_notes(
    session: AsyncSession, user_id: uuid.UUID, limit: int | None = None
) -> list[Note]:
    """Return the user's newest notes first. Without a limit, return all of them."""
    return await note_repository.list_newest_first(session, user_id, limit)
