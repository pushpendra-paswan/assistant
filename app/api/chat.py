import json
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.api.rate_limits import check_limits
from app.database import get_session
from app.models import User
from app.schemas import ApprovalRequest, ChatResponse, MessageRequest
from app.services import chat_service, rate_limit_service

# Every route here needs a valid token.
router = APIRouter(
    prefix="/conversations/{conversation_id}",
    tags=["chat"],
    dependencies=[Depends(get_current_user)],
)


async def get_graph(request: Request) -> CompiledStateGraph:
    return request.app.state.graph


# Messages and approvals both call the model, so they share one count per user.
# It runs before the route, so a request over the limit gets 429 before any
# check of the conversation and before the stream starts.
async def limit_chat(user: User = Depends(get_current_user)) -> None:
    await check_limits(
        "chat",
        str(user.id),
        [rate_limit_service.CHAT_PER_MINUTE, rate_limit_service.CHAT_PER_DAY],
    )


async def event_stream(
    graph: CompiledStateGraph,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    graph_input: dict | Command,
) -> AsyncIterator[str]:
    # "yield" sends each event as soon as it is ready. Collecting them in a list
    # first would show the whole reply only at the end.
    async for event in chat_service.stream_reply(graph, conversation_id, user_id, graph_input):
        # A blank line ends a server-sent event. JSON escapes the line breaks
        # inside the reply, so they cannot end an event too early.
        yield f"data: {json.dumps(event)}\n\n"


@router.get("/messages", response_model=ChatResponse)
async def get_messages(
    conversation_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    graph: CompiledStateGraph = Depends(get_graph),
    user: User = Depends(get_current_user),
) -> dict:
    chat = await chat_service.get_chat(session, graph, conversation_id, user.id)
    if chat is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return chat


@router.post("/messages", dependencies=[Depends(limit_chat)])
async def send_message(
    conversation_id: uuid.UUID,
    message: MessageRequest,
    session: AsyncSession = Depends(get_session),
    graph: CompiledStateGraph = Depends(get_graph),
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    # This runs before the stream starts, while a 404, 409 or 400 is still possible.
    try:
        graph_input = await chat_service.prepare_message(
            session, graph, conversation_id, user.id, message.content
        )
    except chat_service.ApprovalError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except chat_service.ModerationError as error:
        raise HTTPException(
            status_code=400,
            detail="This message cannot be sent, because it breaks the content rules.",
        ) from error
    if graph_input is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return StreamingResponse(
        event_stream(graph, conversation_id, user.id, graph_input),
        media_type="text/event-stream",
    )


@router.post("/approve", dependencies=[Depends(limit_chat)])
async def approve(
    conversation_id: uuid.UUID,
    decision: ApprovalRequest,
    session: AsyncSession = Depends(get_session),
    graph: CompiledStateGraph = Depends(get_graph),
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    # Before the stream starts, as in send_message.
    try:
        graph_input = await chat_service.prepare_approval(
            session, graph, conversation_id, user.id, decision.approved
        )
    except chat_service.ApprovalError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if graph_input is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return StreamingResponse(
        event_stream(graph, conversation_id, user.id, graph_input),
        media_type="text/event-stream",
    )
