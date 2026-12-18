import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation


async def add(session: AsyncSession, conversation: Conversation) -> Conversation:
    session.add(conversation)
    await session.flush()
    return conversation


async def get_by_id(session: AsyncSession, conversation_id: uuid.UUID) -> Conversation | None:
    return await session.get(Conversation, conversation_id)


async def list_newest_first(session: AsyncSession, user_id: uuid.UUID) -> list[Conversation]:
    result = await session.scalars(
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.created_at.desc())
    )
    return list(result)


async def delete_by_id(session: AsyncSession, conversation_id: uuid.UUID) -> bool:
    result = await session.execute(delete(Conversation).where(Conversation.id == conversation_id))
    return result.rowcount > 0
