import logging
import uuid
from io import BytesIO

import cohere
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Document, DocumentChunk
from app.repositories import document_repository

logger = logging.getLogger(__name__)

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB

# Embedding a 10 MB PDF is a few requests that each take about a second, so 30 s
# per request means OpenAI is stuck, not slow.
EMBEDDING_TIMEOUT_SECONDS = 30
# Embedding saves nothing, so it is safe to repeat after a rate limit, a 5xx
# error or a dropped connection. The OpenAI library waits between attempts.
EMBEDDING_MAX_RETRIES = 2

# How many chunks each search, by meaning and by keyword, returns before fusion.
# More gives the right chunk more chances to be found by at least one of them,
# and 20 is still a small, fast query.
CANDIDATES_PER_SEARCH = 20
# Reciprocal Rank Fusion adds 1 / (RRF_K + rank) for each list a chunk is in.
# 60 is the value from the paper that introduced it. A large k keeps the first
# few ranks close, so a chunk found by both searches beats one ranked first by one.
RRF_K = 60
# How many chunks the model gets, the same as before hybrid search.
FINAL_CHUNKS = 5

# Reranking 20 short chunks normally takes well under a second, so 10 s means
# Cohere is stuck, and the search goes on without it.
RERANK_TIMEOUT_SECONDS = 10
# Reranking only reads, so it is safe to repeat after a rate limit or a 5xx error.
# The SDK waits between attempts and follows Retry-After.
RERANK_MAX_RETRIES = 2

splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=150)
embeddings = OpenAIEmbeddings(
    model=settings.embedding_model,
    api_key=settings.openai_api_key,
    timeout=EMBEDDING_TIMEOUT_SECONDS,
    max_retries=EMBEDDING_MAX_RETRIES,
)

# A model that reads the question and each chunk together, and scores how well
# the chunk answers it. That orders the candidates better than the distance
# between two embeddings, which were made separately.
reranker = cohere.AsyncClientV2(
    api_key=settings.cohere_api_key.get_secret_value(),
    timeout=RERANK_TIMEOUT_SECONDS,
    max_retries=RERANK_MAX_RETRIES,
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
    """Return the user's best chunks, each with id, filename, page_number and content."""
    embedding = await embeddings.aembed_query(question)
    # Search by meaning finds chunks that say the same in other words. Search by
    # keyword finds exact words, such as a product code, that embeddings can miss.
    vector_chunks = await document_repository.find_closest_chunks(
        session, user_id, embedding, CANDIDATES_PER_SEARCH
    )
    keyword_chunks = await document_repository.find_keyword_chunks(
        session, user_id, question, CANDIDATES_PER_SEARCH
    )

    # Reciprocal Rank Fusion: each list gives a chunk 1 / (RRF_K + rank), and a chunk
    # in both lists gets both. It uses only the ranks, because a distance and a
    # keyword rank cannot be compared. Example with RRF_K = 60: a chunk that is 1st
    # by meaning and 3rd by keyword gets 1/61 + 1/63 = 0.0323, and a chunk that is
    # only 1st by meaning gets 1/61 = 0.0164.
    scores = {}
    chunks_by_id = {}
    for chunk_list in [vector_chunks, keyword_chunks]:
        for rank, chunk in enumerate(chunk_list, start=1):
            chunk_id = chunk["id"]
            if chunk_id not in scores:
                scores[chunk_id] = 0.0
                chunks_by_id[chunk_id] = chunk
            scores[chunk_id] += 1 / (RRF_K + rank)

    # Highest score first. Each chunk is in the dict once, so there are no
    # duplicates. On a tie, the order of the vector search stays.
    best_ids = sorted(scores, key=scores.get, reverse=True)
    fused_chunks = []
    for chunk_id in best_ids[:CANDIDATES_PER_SEARCH]:
        fused_chunks.append(chunks_by_id[chunk_id])
    if not fused_chunks:
        return []

    # The reranker needs only the text of each candidate.
    contents = []
    for chunk in fused_chunks:
        contents.append(chunk["content"])
    try:
        response = await reranker.rerank(
            model=settings.rerank_model, query=question, documents=contents, top_n=FINAL_CHUNKS
        )
    except Exception as error:
        # The SDK raises its own ApiError for an error answer (such as a wrong key)
        # and httpx's errors for a timeout or no connection. The fused order is
        # still a good answer, so the search goes on with it instead of failing.
        logger.warning("Rerank failed, using the hybrid order: %r", error)
        return fused_chunks[:FINAL_CHUNKS]

    # The results come best first, and each index points into fused_chunks.
    reranked_chunks = []
    for result in response.results:
        reranked_chunks.append(fused_chunks[result.index])
    return reranked_chunks
