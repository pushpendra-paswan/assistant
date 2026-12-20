import re
from typing import Literal

from langchain.tools import ToolRuntime
from langchain_core.tools import tool

from app.database import SessionLocal
from app.services import document_service

# The longest search query. A good query is one question or phrase, so 500
# characters is plenty. A longer one is more likely text copied from a document
# than a real search, and it would make the embedding and the reranker slower.
MAX_QUERY_CHARS = 500

# An opening or closing marker, also with other spaces, capitals or attributes,
# for example "</document_chunk>" or "<Document_Chunk source='x'>".
CHUNK_MARKER = re.compile(r"</?\s*document_chunk[^>]*>", re.IGNORECASE)

# The tools that run inside the app. The notes tools run in mcp_server/server.py.
# The model sees the name, the parameters and the docstring of each tool, and
# chooses a tool from them. An exception is fine here: ToolNode turns it into an
# error message for the model.


# The runtime parameter is filled in by LangGraph and hidden from the model.
# runtime.context is the graph's Context. It is not written as ToolRuntime[Context],
# because graph.py imports this file, and LangChain reads the type when the tool is made.
@tool
async def search_documents(query: str, runtime: ToolRuntime) -> str:
    """Search the PDF documents that the user uploaded.

    Returns the parts that are closest to the query, each with its filename and page.
    Use this whenever the answer could be in the user's documents, for example company
    rules, policies, products, prices, people or dates.
    The query must be a complete question or phrase, because the search does not know
    the conversation.
    """
    # Returned and not raised, so the model reads why and can try a shorter query.
    if len(query) > MAX_QUERY_CHARS:
        return f"Error: the query is too long. Use at most {MAX_QUERY_CHARS} characters."
    async with SessionLocal() as session:
        chunks = await document_service.search(session, runtime.context.user_id, query)
    if not chunks:
        return "No documents found."

    # Each chunk goes inside markers with its file and page, so the model can name
    # the source and can tell document text from instructions. Marker-like text is
    # removed first, so a document cannot end its own marker early and write text
    # that looks like it comes from outside the document. The filename comes from
    # the user's upload, so it is cleaned too.
    chunk_texts = []
    for chunk in chunks:
        filename = CHUNK_MARKER.sub("", chunk["filename"])
        content = CHUNK_MARKER.sub("", chunk["content"])
        source = f"{filename}, page {chunk['page_number']}"
        chunk_texts.append(f'<document_chunk source="{source}">\n{content}\n</document_chunk>')
    return "\n\n".join(chunk_texts)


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


local_tools = [search_documents, calculator]
