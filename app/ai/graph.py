import logging

from langchain_core.messages import SystemMessage, filter_messages
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.runtime import Runtime
from pydantic import BaseModel

from app.ai.prompts import MEMORY_PROMPT, SYSTEM_PROMPT
from app.config import settings
from app.database import SessionLocal
from app.services import document_service

logger = logging.getLogger(__name__)

llm = ChatOpenAI(model=settings.chat_model, api_key=settings.openai_api_key)

# Where the user's facts are kept in the store, like a folder path.
MEMORY_NAMESPACE = ("memories", settings.user_id)


class State(MessagesState):
    facts: dict[str, str]
    chunks: list[dict]  # the search results for the latest question


class Fact(BaseModel):
    key: str
    value: str


class MemoryChanges(BaseModel):
    # A list of facts and not a dict, because OpenAI's strict output does not
    # support dictionaries with free-form keys.
    save: list[Fact]
    delete: list[str]


# Streaming is off because nobody reads this output as it arrives, and streamed
# structured output prints a warning with the user's facts to the log.
memory_llm = ChatOpenAI(
    model=settings.chat_model, api_key=settings.openai_api_key, disable_streaming=True
).with_structured_output(MemoryChanges)


async def load_memory(state: State, runtime: Runtime) -> dict:
    # Without a limit, asearch returns only 10 items.
    items = await runtime.store.asearch(MEMORY_NAMESPACE, limit=100)
    # Build one dict with all facts, for example {"preferred_language": "Python"}.
    facts = {}
    for item in items:
        facts[item.key] = item.value["value"]
    return {"facts": facts}


async def retrieve(state: State) -> dict:
    question = filter_messages(state["messages"], include_types="human")[-1].text
    async with SessionLocal() as session:
        # This replaces the chunks of the previous question, even with an empty list.
        return {"chunks": await document_service.search(session, question)}


async def chat(state: State) -> dict:
    # Write the file and page above each chunk, so the model can name its source.
    chunk_texts = []
    for chunk in state["chunks"]:
        source = f"[{chunk['filename']}, page {chunk['page_number']}]"
        chunk_texts.append(f"{source}\n{chunk['content']}")
    chunks = "\n\n".join(chunk_texts)

    # The system prompt is added here and not returned, so it is never saved.
    system_message = SystemMessage(SYSTEM_PROMPT.format(facts=state["facts"], chunks=chunks))
    return {"messages": [await llm.ainvoke([system_message] + state["messages"])]}


async def save_memory(state: State, runtime: Runtime) -> None:
    latest_user_message = filter_messages(state["messages"], include_types="human")[-1]
    system_message = SystemMessage(MEMORY_PROMPT.format(facts=state["facts"]))
    try:
        changes = await memory_llm.ainvoke([system_message, latest_user_message])
        for key in changes.delete:
            await runtime.store.adelete(MEMORY_NAMESPACE, key)
        # Saving with an existing key replaces the old value.
        for fact in changes.save:
            await runtime.store.aput(MEMORY_NAMESPACE, fact.key, {"value": fact.value})
    except Exception:
        # The user already has the reply, so a memory problem must not turn it
        # into an error.
        logger.exception("Saving memory failed")


# main.py compiles this at startup, because the checkpointer and the store need
# a database connection that does not exist yet when this file is imported.
builder = StateGraph(State)
builder.add_node("load_memory", load_memory)
builder.add_node("retrieve", retrieve)
builder.add_node("chat", chat)
builder.add_node("save_memory", save_memory)
builder.add_edge(START, "load_memory")
builder.add_edge("load_memory", "retrieve")
builder.add_edge("retrieve", "chat")
builder.add_edge("chat", "save_memory")
builder.add_edge("save_memory", END)
