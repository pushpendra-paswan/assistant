import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field, StringConstraints

# The longest chat message. About 600 words is far more than a normal question,
# and a limit stops one message from filling the model's context and the bill.
MAX_MESSAGE_CHARS = 4000


class ConversationResponse(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime


class MessageRequest(BaseModel):
    # Spaces are stripped first, so a message of only spaces counts as empty.
    content: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_CHARS)
    ]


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


class RegisterRequest(BaseModel):
    email: EmailStr
    # The upper limit stops someone from sending a huge text to the slow hash.
    password: str = Field(min_length=8, max_length=128)


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str
