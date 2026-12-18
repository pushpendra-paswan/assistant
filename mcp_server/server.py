import uuid

from fastmcp import FastMCP

from app.database import SessionLocal
from app.services import note_service

mcp = FastMCP("notes")

# The assistant's model sees the name, the parameters and the docstring of each
# tool, exactly as if the tool were defined inside the app. The one exception is
# user_id: the app removes it from what the model sees and fills it in itself.
# This server trusts that value, so only the app may reach it.


@mcp.tool
async def add_note(title: str, content: str, user_id: str) -> str:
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
