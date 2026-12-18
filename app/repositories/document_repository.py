import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document, DocumentChunk


async def add(session: AsyncSession, document: Document) -> Document:
    session.add(document)
    await session.flush()
    return document


async def list_newest_first(session: AsyncSession, user_id: uuid.UUID) -> list[Document]:
    result = await session.scalars(
        select(Document).where(Document.user_id == user_id).order_by(Document.created_at.desc())
    )
    return list(result)


async def delete_by_id(session: AsyncSession, document_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    # The database deletes the chunks too, because of ondelete="CASCADE".
    result = await session.execute(
        delete(Document).where(Document.id == document_id, Document.user_id == user_id)
    )
    return result.rowcount > 0


async def find_closest_chunks(
    session: AsyncSession, user_id: uuid.UUID, embedding: list[float]
) -> list[dict]:
    """Return the user's 5 closest chunks, each with filename, page_number and content."""
    result = await session.execute(
        select(Document.filename, DocumentChunk.page_number, DocumentChunk.content)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(Document.user_id == user_id)
        .order_by(DocumentChunk.embedding.cosine_distance(embedding))
        .limit(5)
    )
    # Turn each database row into a plain dict.
    chunks = []
    for row in result.mappings():
        chunks.append(dict(row))
    return chunks
