import json
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.schemas import MessageRequest, MessageResponse
from app.services import chat_service

router = APIRouter(prefix="/conversations/{conversation_id}/messages", tags=["chat"])


async def get_graph(request: Request) -> CompiledStateGraph:
    return request.app.state.graph


@router.get("", response_model=list[MessageResponse])
async def get_messages(
    conversation_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    graph: CompiledStateGraph = Depends(get_graph),
) -> list[dict[str, str]]:
    messages = await chat_service.get_messages(session, graph, conversation_id)
    if messages is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return messages


@router.post("")
async def send_message(
    conversation_id: uuid.UUID,
    message: MessageRequest,
    session: AsyncSession = Depends(get_session),
    graph: CompiledStateGraph = Depends(get_graph),
) -> StreamingResponse:
    # This runs before the stream starts, while a 404 is still possible.
    found = await chat_service.prepare_conversation(
        session, graph, conversation_id, message.content
    )
    if not found:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # "yield" sends each event as soon as it is ready. Collecting them in a list
    # first would show the whole reply only at the end.
    async def event_stream() -> AsyncIterator[str]:
        async for event in chat_service.stream_reply(graph, conversation_id, message.content):
            # A blank line ends a server-sent event. JSON escapes the line breaks
            # inside the reply, so they cannot end an event too early.
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
