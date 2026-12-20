import asyncio
import logging
import uuid
from collections.abc import AsyncIterator

from langchain_core.messages import HumanMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.graph import Context
from app.repositories import conversation_repository
from app.services import moderation_service

logger = logging.getLogger(__name__)

# The longest a whole reply may take, with all its model and tool calls. A normal
# model call takes a few seconds and a tool call less than one, so even the 8 tool
# rounds the graph allows fit well inside 3 minutes. Each single call has its own,
# shorter timeout too.
REPLY_TIMEOUT_SECONDS = 180


class ApprovalError(Exception):
    """An approval is waiting, or none is. The message is written for the user."""


class ModerationError(Exception):
    """The message breaks the content rules and is not sent to the graph."""


async def get_chat(
    session: AsyncSession,
    graph: CompiledStateGraph,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
) -> dict | None:
    """Return the messages and the waiting approval, or None if the user has no such chat."""
    if await conversation_repository.get_by_id(session, conversation_id, user_id) is None:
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

    # This is the value that the approval node gave to interrupt().
    approval = None
    if state.interrupts:
        approval = state.interrupts[0].value
    return {"messages": messages, "approval": approval}


async def prepare_message(
    session: AsyncSession,
    graph: CompiledStateGraph,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    content: str,
) -> dict | None:
    """Return the graph input for a new message, or None if the user has no such conversation."""
    conversation = await conversation_repository.get_by_id(session, conversation_id, user_id)
    if conversation is None:
        return None
    state = await graph.aget_state({"configurable": {"thread_id": str(conversation_id)}})
    if state.interrupts:
        raise ApprovalError("Approve or reject the waiting notes first.")
    # Before the title is set, so a blocked message changes nothing. The message
    # never reaches the graph, so it is not saved in the chat either.
    if await moderation_service.is_flagged(content, f"message from user {user_id}"):
        raise ModerationError()
    if not state.values.get("messages"):
        conversation.title = content[:50]
    # Commit even when nothing changed. The session stays open until the reply
    # ends, and this gives its database connection back before the slow part.
    await session.commit()
    return {"messages": [HumanMessage(content)]}


async def prepare_approval(
    session: AsyncSession,
    graph: CompiledStateGraph,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    approved: bool,
) -> Command | None:
    """Return the graph input for a decision, or None if the user has no such conversation.

    Not moderated, because a decision holds no text from the user.
    """
    if await conversation_repository.get_by_id(session, conversation_id, user_id) is None:
        return None
    state = await graph.aget_state({"configurable": {"thread_id": str(conversation_id)}})
    if not state.interrupts:
        raise ApprovalError("Nothing is waiting for approval in this chat.")
    # Gives the database connection back, as in prepare_message.
    await session.commit()
    return Command(resume=approved)


async def stream_reply(
    graph: CompiledStateGraph,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    graph_input: dict | Command,
) -> AsyncIterator[dict]:
    """Run the graph and yield its events. The last one is always "done" or "error"."""
    # The text the user sees, for the moderation after the reply.
    reply_parts = []
    try:
        # Stops the graph when the whole reply takes too long, wherever it is.
        async with asyncio.timeout(REPLY_TIMEOUT_SECONDS):
            async for mode, data in graph.astream(
                graph_input,
                {"configurable": {"thread_id": str(conversation_id)}},
                # The checkpoint does not save the context, so it is passed on every
                # run, also when an approval resumes the graph.
                context=Context(user_id=user_id),
                stream_mode=["messages", "updates"],
            ):
                if mode == "messages":
                    # A piece of text from a model, and where it comes from.
                    chunk, metadata = data
                    if metadata["langgraph_node"] == "chat" and chunk.text:
                        reply_parts.append(chunk.text)
                        yield {"type": "token", "text": chunk.text}
                # An update is what a node returned, for example {"plan": {"plan": [...]}}.
                elif "plan" in data and data["plan"]["plan"]:
                    yield {"type": "plan", "steps": data["plan"]["plan"]}
                elif "__interrupt__" in data:
                    yield {"type": "approval", "notes": data["__interrupt__"][0].value["notes"]}
        yield {"type": "done"}
        # After "done", so the user does not wait for it. The reply has already
        # been shown, so a flagged reply is only logged for review, not hidden.
        # is_flagged catches OpenAI errors itself, so a moderation outage cannot
        # turn a finished reply into an error.
        reply_text = "".join(reply_parts)
        if reply_text:
            await moderation_service.is_flagged(
                reply_text, f"reply in conversation {conversation_id}"
            )
    # Before "except Exception", which would also catch it.
    except TimeoutError:
        logger.error(
            "Reply took longer than %s s in conversation %s", REPLY_TIMEOUT_SECONDS, conversation_id
        )
        yield {"type": "error", "message": "The reply took too long. Please try again."}
    except Exception:
        # The response has already started, so the status code cannot change.
        # The details go to the log and the browser gets a simple message.
        logger.exception("Reply failed in conversation %s", conversation_id)
        yield {"type": "error", "message": "The assistant could not reply. Please try again."}
