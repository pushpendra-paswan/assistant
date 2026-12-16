from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Note
from app.repositories import note_repository


async def create_note(session: AsyncSession, title: str, content: str) -> Note:
    note = await note_repository.add(session, Note(title=title, content=content))
    await session.commit()
    return note


async def list_notes(session: AsyncSession, limit: int | None = None) -> list[Note]:
    """Return the newest notes first. Without a limit, return all of them."""
    return await note_repository.list_newest_first(session, limit)
