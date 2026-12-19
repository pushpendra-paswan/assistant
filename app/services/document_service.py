import uuid
from io import BytesIO

from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Document, DocumentChunk
from app.repositories import document_repository

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB

# Embedding a 10 MB PDF is a few requests that each take about a second, so 30 s
# per request means OpenAI is stuck, not slow.
EMBEDDING_TIMEOUT_SECONDS = 30
# Embedding saves nothing, so it is safe to repeat after a rate limit, a 5xx
# error or a dropped connection. The OpenAI library waits between attempts.
EMBEDDING_MAX_RETRIES = 2

splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=150)
embeddings = OpenAIEmbeddings(
    model=settings.embedding_model,
    api_key=settings.openai_api_key,
    timeout=EMBEDDING_TIMEOUT_SECONDS,
    max_retries=EMBEDDING_MAX_RETRIES,
)


class InvalidFileError(Exception):
    """The file cannot be used. The message is written for the user."""


async def create_document(
    session: AsyncSession, user_id: uuid.UUID, filename: str, data: bytes
) -> Document:
    if len(data) > MAX_FILE_SIZE:
        raise InvalidFileError("The file is larger than 10 MB.")
    # A PDF may have a few other bytes before its header.
    if b"%PDF-" not in data[:1024]:
        raise InvalidFileError("The file is not a PDF.")

    try:
        pages = []                           # start with an empty list
        reader = PdfReader(BytesIO(data))    # open the PDF
        for page in reader.pages:            # go to each page, one by one
            text = page.extract_text()       # copy the text from this page
            pages.append(text)               # add it to the list
    except Exception as error:
        # A damaged file can make pypdf fail in many ways, not only with its own errors.
        raise InvalidFileError(
            "The PDF could not be read. It may be damaged or password-protected."
        ) from error

    # Splitting page by page gives every chunk exactly one page number.
    chunks = []
    for page_number, text in enumerate(pages, start=1):
        # PostgreSQL cannot store NUL characters or the broken characters (half
        # of a surrogate pair) that some PDFs contain.
        text = text.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")
        for content in splitter.split_text(text):
            chunks.append(DocumentChunk(page_number=page_number, content=content))
    if not chunks:
        raise InvalidFileError("The PDF has no readable text. Scanned pages are not supported.")

    # OpenAI needs only the text of each chunk.
    contents = []
    for chunk in chunks:
        contents.append(chunk.content)

    # Nothing is saved before this call, so an OpenAI failure leaves nothing behind.
    vectors = await embeddings.aembed_documents(contents)
    for chunk, vector in zip(chunks, vectors, strict=True):
        chunk.embedding = vector

    document = await document_repository.add(
        session, Document(filename=filename, user_id=user_id, chunks=chunks)
    )
    await session.commit()
    return document


async def list_documents(session: AsyncSession, user_id: uuid.UUID) -> list[Document]:
    return await document_repository.list_newest_first(session, user_id)


async def delete_document(
    session: AsyncSession, document_id: uuid.UUID, user_id: uuid.UUID
) -> bool:
    """Return False if the user has no such document."""
    deleted = await document_repository.delete_by_id(session, document_id, user_id)
    await session.commit()
    return deleted


async def search(session: AsyncSession, user_id: uuid.UUID, question: str) -> list[dict]:
    """Return the user's closest chunks, each with filename, page_number and content."""
    embedding = await embeddings.aembed_query(question)
    return await document_repository.find_closest_chunks(session, user_id, embedding)
