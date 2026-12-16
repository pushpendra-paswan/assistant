import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints


class ConversationResponse(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime


class MessageRequest(BaseModel):
    # Spaces are stripped first, so a message of only spaces counts as empty.
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class MessageResponse(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ApprovalRequest(BaseModel):
    approved: bool


class ApprovalNote(BaseModel):
    title: str
    content: str


class ApprovalResponse(BaseModel):
    notes: list[ApprovalNote]


class ChatResponse(BaseModel):
    messages: list[MessageResponse]
    approval: ApprovalResponse | None  # None when nothing is waiting


class DocumentResponse(BaseModel):
    id: uuid.UUID
    filename: str
    created_at: datetime


class NoteResponse(BaseModel):
    id: uuid.UUID
    title: str
    content: str
    created_at: datetime
