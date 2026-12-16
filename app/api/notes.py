from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import Note
from app.schemas import NoteResponse
from app.services import note_service

router = APIRouter(prefix="/notes", tags=["notes"])


@router.get("", response_model=list[NoteResponse])
async def list_notes(session: AsyncSession = Depends(get_session)) -> list[Note]:
    return await note_service.list_notes(session)
