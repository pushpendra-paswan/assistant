import hmac
import uuid
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.server.auth import AccessToken, TokenVerifier
from pydantic import Field

from app.config import settings
from app.database import SessionLocal
from app.services import note_service

# A title is a short line, so 200 characters is plenty. A note is a short text the
# user wants to keep, and 5,000 characters is about two pages. Longer text is more
# likely a whole document copied by the model, perhaps because a document told it to.
MAX_NOTE_TITLE_CHARS = 200
MAX_NOTE_CONTENT_CHARS = 5000


class ApiKeyVerifier(TokenVerifier):
    """Accept only the bearer token that equals MCP_API_KEY, which only the app has."""

    async def verify_token(self, token: str) -> AccessToken | None:
        # compare_digest takes the same time wherever the first wrong character
        # is, so the key cannot be guessed one character at a time.
        if hmac.compare_digest(token.encode(), settings.mcp_api_key.get_secret_value().encode()):
            return AccessToken(token=token, client_id="app", scopes=[])
        return None


# FastMCP rejects every request without the right key with 401, before a tool runs.
mcp = FastMCP("notes", auth=ApiKeyVerifier())

# The assistant's model sees the name, the parameters and the docstring of each
# tool, exactly as if the tool were defined inside the app. The one exception is
# user_id: the app removes it from what the model sees and fills it in itself.
# This server trusts that value, because only the app has the key.


# FastMCP checks the limits before the tool runs. A note that is too long raises a
# validation error, which the model gets as an error message, and nothing is saved.
# The limits are also in the tool's schema, so the model can see them.
@mcp.tool
async def add_note(
    title: Annotated[str, Field(max_length=MAX_NOTE_TITLE_CHARS)],
    content: Annotated[str, Field(max_length=MAX_NOTE_CONTENT_CHARS)],
    user_id: str,
) -> str:
    """Save a note for the user.

    Use this only when the user asks to save, write down or note something.
    The content must make sense on its own, without the conversation.
    """
    async with SessionLocal() as session:
        note = await note_service.create_note(session, uuid.UUID(user_id), title, content)
    return f"Saved the note: {note.title}"


@mcp.tool
async def list_notes(user_id: str) -> str:
    """Return the user's 20 newest saved notes, newest first.

    Use this when the user asks which notes they have, or about something they noted.
    """
    async with SessionLocal() as session:
        notes = await note_service.list_notes(session, uuid.UUID(user_id), limit=20)
    if not notes:
        return "No notes found."

    note_texts = []
    for note in notes:
        note_texts.append(f"{note.title}\n{note.content}")
    return "\n\n".join(note_texts)


if __name__ == "__main__":
    # 0.0.0.0 lets the other containers connect, not only this one.
    mcp.run(transport="http", host="0.0.0.0", port=9000)
