import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from openai import OpenAIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.database import get_session
from app.models import Document, User
from app.schemas import DocumentResponse
from app.services import document_service

logger = logging.getLogger(__name__)

# Every route here needs a valid token.
router = APIRouter(
    prefix="/documents", tags=["documents"], dependencies=[Depends(get_current_user)]
)


@router.post("", response_model=DocumentResponse, status_code=201)
async def upload_document(
    file: UploadFile,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Document:
    # One byte over the limit is enough for the service to see that a file is too large.
    data = await file.read(document_service.MAX_FILE_SIZE + 1)
    try:
        return await document_service.create_document(session, user.id, file.filename, data)
    except document_service.InvalidFileError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except OpenAIError:
        logger.exception("Embedding %s failed", file.filename)
        raise HTTPException(
            status_code=502, detail="OpenAI could not process the document. Please try again."
        )


@router.get("", response_model=list[DocumentResponse])
async def list_documents(
    session: AsyncSession = Depends(get_session), user: User = Depends(get_current_user)
) -> list[Document]:
    return await document_service.list_documents(session, user.id)


@router.delete("/{document_id}", status_code=204)
async def delete_document(
    document_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> None:
    deleted = await document_service.delete_document(session, document_id, user.id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found")
