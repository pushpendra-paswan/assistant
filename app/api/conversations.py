import uuid

from fastapi import APIRouter, Depends, HTTPException
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.api.chat import get_graph
from app.database import get_session
from app.models import Conversation, User
from app.schemas import ConversationResponse
from app.services import conversation_service

# Every route here needs a valid token.
router = APIRouter(
    prefix="/conversations", tags=["conversations"], dependencies=[Depends(get_current_user)]
)


@router.post("", response_model=ConversationResponse, status_code=201)
async def create_conversation(
    session: AsyncSession = Depends(get_session), user: User = Depends(get_current_user)
) -> Conversation:
    return await conversation_service.create_conversation(session, user.id)


@router.get("", response_model=list[ConversationResponse])
async def list_conversations(
    session: AsyncSession = Depends(get_session), user: User = Depends(get_current_user)
) -> list[Conversation]:
    return await conversation_service.list_conversations(session, user.id)


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    graph: CompiledStateGraph = Depends(get_graph),
    user: User = Depends(get_current_user),
) -> None:
    deleted = await conversation_service.delete_conversation(
        session, graph, conversation_id, user.id
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation not found")
