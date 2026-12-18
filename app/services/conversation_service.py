import uuid

from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation
from app.repositories import conversation_repository


async def create_conversation(session: AsyncSession, user_id: uuid.UUID) -> Conversation:
    conversation = await conversation_repository.add(
        session, Conversation(title="New chat", user_id=user_id)
    )
    await session.commit()
    return conversation


async def list_conversations(session: AsyncSession, user_id: uuid.UUID) -> list[Conversation]:
    return await conversation_repository.list_newest_first(session, user_id)


async def delete_conversation(
    session: AsyncSession,
    graph: CompiledStateGraph,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
) -> bool:
    """Return False if the user has no such conversation."""
    deleted = await conversation_repository.delete_by_id(session, conversation_id, user_id)
    await session.commit()
    if deleted:
        # The messages are in the checkpointer, not in our own tables. Only the
        # owner gets this far, so nobody else can delete them.
        await graph.checkpointer.adelete_thread(str(conversation_id))
    return deleted
