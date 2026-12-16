import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document, DocumentChunk


async def add(session: AsyncSession, document: Document) -> Document:
    session.add(document)
    await session.flush()
    return document


async def list_newest_first(session: AsyncSession) -> list[Document]:
    result = await session.scalars(select(Document).order_by(Document.created_at.desc()))
    return list(result)


async def delete_by_id(session: AsyncSession, document_id: uuid.UUID) -> bool:
    # The database deletes the chunks too, because of ondelete="CASCADE".
    result = await session.execute(delete(Document).where(Document.id == document_id))
    return result.rowcount > 0


async def find_closest_chunks(session: AsyncSession, embedding: list[float]) -> list[dict]:
    """Return the 5 closest chunks, each with filename, page_number and content."""
    result = await session.execute(
        select(Document.filename, DocumentChunk.page_number, DocumentChunk.content)
        .join(Document, Document.id == DocumentChunk.document_id)
        .order_by(DocumentChunk.embedding.cosine_distance(embedding))
        .limit(5)
    )
    # Turn each database row into a plain dict.
    chunks = []
    for row in result.mappings():
        chunks.append(dict(row))
    return chunks
