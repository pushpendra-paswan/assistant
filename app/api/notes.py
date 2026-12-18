from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.database import get_session
from app.models import Note, User
from app.schemas import NoteResponse
from app.services import note_service

# Every route here needs a valid token.
router = APIRouter(prefix="/notes", tags=["notes"], dependencies=[Depends(get_current_user)])


@router.get("", response_model=list[NoteResponse])
async def list_notes(
    session: AsyncSession = Depends(get_session), user: User = Depends(get_current_user)
) -> list[Note]:
    return await note_service.list_notes(session, user.id)
