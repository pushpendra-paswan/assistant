import logging
import uuid
from collections.abc import AsyncIterator

from langchain_core.messages import HumanMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import conversation_repository

logger = logging.getLogger(__name__)


async def get_messages(
    session: AsyncSession, graph: CompiledStateGraph, conversation_id: uuid.UUID
) -> list[dict[str, str]] | None:
    """Return None if the conversation does not exist."""
    if await conversation_repository.get_by_id(session, conversation_id) is None:
        return None
    state = await graph.aget_state({"configurable": {"thread_id": str(conversation_id)}})
    # Turn each LangChain message into a plain dict for the page. Tool results, and
    # AI messages that only call a tool, are not part of the visible chat.
    messages = []
    for message in state.values.get("messages", []):
        if message.type == "human":
            role = "user"
        elif message.type == "ai" and message.text:
            role = "assistant"
        else:
            continue
        messages.append({"role": role, "content": message.text})
    return messages


async def prepare_conversation(
    session: AsyncSession, graph: CompiledStateGraph, conversation_id: uuid.UUID, content: str
) -> bool:
    """Set the title on the first message. Return False if the conversation does not exist."""
    conversation = await conversation_repository.get_by_id(session, conversation_id)
    if conversation is None:
        return False
    state = await graph.aget_state({"configurable": {"thread_id": str(conversation_id)}})
    if not state.values.get("messages"):
        conversation.title = content[:50]
    # Commit even when nothing changed. The session stays open until the reply
    # ends, and this gives its database connection back before the slow part.
    await session.commit()
    return True


async def stream_reply(
    graph: CompiledStateGraph, conversation_id: uuid.UUID, content: str
) -> AsyncIterator[dict[str, str]]:
    """Yield the reply as "token" events, then one "done" or "error" event."""
    try:
        async for chunk, metadata in graph.astream(
            {"messages": [HumanMessage(content)]},
            {"configurable": {"thread_id": str(conversation_id)}},
            stream_mode="messages",
        ):
            if metadata["langgraph_node"] == "chat" and chunk.text:
                yield {"type": "token", "text": chunk.text}
        yield {"type": "done"}
    except Exception:
        # The response has already started, so the status code cannot change.
        # The details go to the log and the browser gets a simple message.
        logger.exception("Reply failed in conversation %s", conversation_id)
        yield {"type": "error", "message": "The assistant could not reply. Please try again."}
