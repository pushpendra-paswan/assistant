import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation
from app.repositories import conversation_repository


async def create_conversation(session: AsyncSession) -> Conversation:
    conversation = await conversation_repository.add(session, Conversation(title="New chat"))
    await session.commit()
    return conversation


async def list_conversations(session: AsyncSession) -> list[Conversation]:
    return await conversation_repository.list_newest_first(session)


async def delete_conversation(session: AsyncSession, conversation_id: uuid.UUID) -> bool:
    """Return False if the conversation does not exist."""
    deleted = await conversation_repository.delete_by_id(session, conversation_id)
    await session.commit()
    return deleted
