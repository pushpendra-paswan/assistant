from typing import Literal

from langchain_core.tools import tool

from app.database import SessionLocal
from app.services import document_service, note_service

# The model sees the name, the parameters and the docstring of each tool, and
# chooses a tool from them. An exception is fine here: ToolNode turns it into an
# error message for the model.


@tool
async def search_documents(query: str) -> str:
    """Search the PDF documents that the user uploaded.

    Returns the parts that are closest to the query, each with its filename and page.
    Use this whenever the answer could be in the user's documents, for example company
    rules, policies, products, prices, people or dates.
    The query must be a complete question or phrase, because the search does not know
    the conversation.
    """
    async with SessionLocal() as session:
        chunks = await document_service.search(session, query)
    if not chunks:
        return "No documents found."

    # Write the file and page above each chunk, so the model can name its source.
    chunk_texts = []
    for chunk in chunks:
        source = f"[{chunk['filename']}, page {chunk['page_number']}]"
        chunk_texts.append(f"{source}\n{chunk['content']}")
    return "\n\n".join(chunk_texts)


@tool
async def add_note(title: str, content: str) -> str:
    """Save a note for the user.

    Use this only when the user asks to save, write down or note something.
    The content must make sense on its own, without the conversation.
    """
    async with SessionLocal() as session:
        note = await note_service.create_note(session, title, content)
    return f"Saved the note: {note.title}"


@tool
async def list_notes() -> str:
    """Return the user's 20 newest saved notes, newest first.

    Use this when the user asks which notes they have, or about something they noted.
    """
    async with SessionLocal() as session:
        notes = await note_service.list_notes(session, limit=20)
    if not notes:
        return "No notes found."

    note_texts = []
    for note in notes:
        note_texts.append(f"{note.title}\n{note.content}")
    return "\n\n".join(note_texts)


@tool
async def calculator(
    a: float, b: float, operation: Literal["add", "subtract", "multiply", "divide"]
) -> float:
    """Calculate with two numbers: a + b, a - b, a * b or a / b.

    Use this for all arithmetic. For a longer calculation, use it once for each step.
    For a percentage, divide it by 100 first: 18% of 50 is 0.18 * 50.
    """
    if operation == "add":
        return a + b
    if operation == "subtract":
        return a - b
    if operation == "multiply":
        return a * b
    return a / b


tools = [search_documents, add_note, list_notes, calculator]
