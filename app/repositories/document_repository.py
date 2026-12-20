import uuid

from sqlalchemy import delete, func, select, text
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
    session: AsyncSession, user_id: uuid.UUID, embedding: list[float], limit: int
) -> list[dict]:
    """Return the user's closest chunks, each with id, filename, page_number and content."""
    # The HNSW index reads only about 40 close chunks (ef_search), and the user filter
    # runs on those afterwards. With many users, few or none of them may be this
    # user's. Iterative scan keeps reading the index until enough rows pass the filter.
    # SET LOCAL lasts until the end of this transaction, so only searches use it.
    await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))

    distance = DocumentChunk.embedding.cosine_distance(embedding).label("distance")
    closest = (
        select(
            DocumentChunk.id,
            Document.filename,
            DocumentChunk.page_number,
            DocumentChunk.content,
            distance,
        )
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(Document.user_id == user_id)
        .order_by(distance)
        .limit(limit)
        .cte("closest")
        # MATERIALIZED makes PostgreSQL run this part on its own, so the ORDER BY
        # below cannot be merged into it.
        .prefix_with("MATERIALIZED")
    )
    # relaxed_order can return the rows slightly out of order, so sort them again.
    result = await session.execute(
        select(
            closest.c.id, closest.c.filename, closest.c.page_number, closest.c.content
        ).order_by(closest.c.distance)
    )
    # Turn each database row into a plain dict.
    chunks = []
    for row in result.mappings():
        chunks.append(dict(row))
    return chunks


async def find_keyword_chunks(
    session: AsyncSession, user_id: uuid.UUID, query: str, limit: int
) -> list[dict]:
    """Return the user's chunks that contain the query's words, best match first.

    Each has id, filename, page_number and content, like find_closest_chunks.
    """
    # websearch_to_tsquery reads text as a search box does: every word must be in
    # the chunk, "quoted words" must be next to each other, and -word excludes a word.
    # It never fails on odd input, so the model's query can be passed as it is.
    words = func.websearch_to_tsquery("english", query)
    result = await session.execute(
        select(DocumentChunk.id, Document.filename, DocumentChunk.page_number, DocumentChunk.content)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(Document.user_id == user_id, DocumentChunk.search_vector.op("@@")(words))
        # ts_rank_cd scores a chunk higher when the words occur often and close together.
        .order_by(func.ts_rank_cd(DocumentChunk.search_vector, words).desc())
        .limit(limit)
    )
    # Turn each database row into a plain dict.
    chunks = []
    for row in result.mappings():
        chunks.append(dict(row))
    return chunks
