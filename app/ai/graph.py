import logging

from langchain_core.messages import RemoveMessage, SystemMessage, filter_messages
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.runtime import Runtime
from pydantic import BaseModel

from app.ai.prompts import MEMORY_PROMPT, SYSTEM_PROMPT
from app.ai.tools import tools
from app.config import settings

logger = logging.getLogger(__name__)

# Tool rounds allowed for one user message. One round is one reply of the model
# that calls tools, so this stops a model that never finishes.
MAX_TOOL_ROUNDS = 8

llm = ChatOpenAI(model=settings.chat_model, api_key=settings.openai_api_key)
llm_with_tools = llm.bind_tools(tools)
# "none" means that the model cannot call a tool and has to answer with text.
llm_must_answer = llm.bind_tools(tools, tool_choice="none")

# Where the user's facts are kept in the store, like a folder path.
MEMORY_NAMESPACE = ("memories", settings.user_id)


class State(MessagesState):
    facts: dict[str, str]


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

    # If the browser disconnected while a tool was running, the history has a
    # tool call without a result just before the new message. OpenAI rejects such
    # a history, so remove that tool call.
    messages = state["messages"]
    if len(messages) > 1 and messages[-2].type == "ai" and messages[-2].tool_calls:
        return {"facts": facts, "messages": [RemoveMessage(messages[-2].id)]}
    return {"facts": facts}


async def chat(state: State) -> dict:
    # Count the tool rounds since the latest user message, from the end backwards.
    tool_rounds = 0
    for message in reversed(state["messages"]):
        if message.type == "human":
            break
        if message.type == "ai" and message.tool_calls:
            tool_rounds += 1

    # The system prompt is added here and not returned, so it is never saved.
    system_message = SystemMessage(SYSTEM_PROMPT.format(facts=state["facts"]))
    messages = [system_message] + state["messages"]
    if tool_rounds < MAX_TOOL_ROUNDS:
        reply = await llm_with_tools.ainvoke(messages)
    else:
        reply = await llm_must_answer.ainvoke(messages)

    for tool_call in reply.tool_calls:
        logger.info("Tool call: %s %s", tool_call["name"], tool_call["args"])
    return {"messages": [reply]}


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
builder.add_node("chat", chat)
# With handle_tool_errors, a failed tool returns an error message to the model
# instead of stopping the graph.
builder.add_node("tools", ToolNode(tools, handle_tool_errors=True))
builder.add_node("save_memory", save_memory)
builder.add_edge(START, "load_memory")
builder.add_edge("load_memory", "chat")
# tools_condition returns "tools" if the reply has tool calls, otherwise END.
# Our graph still has to save the memory then, so END is replaced.
builder.add_conditional_edges("chat", tools_condition, {"tools": "tools", END: "save_memory"})
builder.add_edge("tools", "chat")
builder.add_edge("save_memory", END)
