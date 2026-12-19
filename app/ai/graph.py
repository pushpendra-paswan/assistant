import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import RemoveMessage, SystemMessage, ToolMessage, filter_messages
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.store.base import BaseStore
from langgraph.types import Command, interrupt
from pydantic import BaseModel

from app.ai.prompts import (
    FOLLOW_PLAN_PROMPT,
    MEMORY_PROMPT,
    PLAN_PROMPT,
    REJECTED_MESSAGE,
    SYSTEM_PROMPT,
)
from app.ai.tools import local_tools
from app.config import settings

logger = logging.getLogger(__name__)

# Tool rounds allowed for one user message. One round is one reply of the model
# that calls tools, so this stops a model that never finishes.
MAX_TOOL_ROUNDS = 8

# The longest wait for the next piece of a streamed reply. A normal reply starts
# within a few seconds, so after 60 s the request is stuck, not slow.
CHAT_TIMEOUT_SECONDS = 60
# Plans and memory changes are short answers that arrive in one piece, and 30 s
# is several times what they normally take.
STRUCTURED_TIMEOUT_SECONDS = 30
# A rate limit, a 5xx error or a dropped connection is often gone a few seconds
# later. Asking the model again changes no data, so it is safe to retry. Two
# retries keep the longest wait short. The OpenAI library waits a growing time
# between attempts, with jitter, and follows the Retry-After header.
OPENAI_MAX_RETRIES = 2

# For a streamed reply, a retry can only happen before the first piece arrives,
# so the user never sees text twice.
llm = ChatOpenAI(
    model=settings.chat_model,
    api_key=settings.openai_api_key,
    timeout=CHAT_TIMEOUT_SECONDS,
    max_retries=OPENAI_MAX_RETRIES,
)


@dataclass
class Context:
    """Given to every run of the graph. It is not saved in the checkpoint, and the
    model never sees it, so the model cannot choose another user."""

    user_id: uuid.UUID


class State(MessagesState):
    facts: dict[str, str]
    plan: list[str]  # empty when the request needs no plan


class Plan(BaseModel):
    steps: list[str]


class Fact(BaseModel):
    key: str
    value: str


class MemoryChanges(BaseModel):
    # A list of facts and not a dict, because OpenAI's strict output does not
    # support dictionaries with free-form keys.
    save: list[Fact]
    delete: list[str]


# For structured output. Streaming is off because nobody reads this output as it
# arrives, and streaming it prints a warning with the user's data to the log.
structured_llm = ChatOpenAI(
    model=settings.chat_model,
    api_key=settings.openai_api_key,
    disable_streaming=True,
    timeout=STRUCTURED_TIMEOUT_SECONDS,
    max_retries=OPENAI_MAX_RETRIES,
)
plan_llm = structured_llm.with_structured_output(Plan)
memory_llm = structured_llm.with_structured_output(MemoryChanges)


async def load_memory(state: State, runtime: Runtime[Context]) -> dict:
    # Each user's facts are kept in their own namespace, like a folder path.
    namespace = ("memories", str(runtime.context.user_id))
    # Without a limit, asearch returns only 10 items.
    items = await runtime.store.asearch(namespace, limit=100)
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


def choose_next_node(state: State) -> Literal["approval", "tools", "save_memory"]:
    tool_calls = state["messages"][-1].tool_calls
    if not tool_calls:
        return "save_memory"
    for tool_call in tool_calls:
        if tool_call["name"] == "add_note":
            return "approval"
    return "tools"


async def approval(state: State) -> Command[Literal["tools", "chat"]]:
    tool_calls = state["messages"][-1].tool_calls
    notes = []
    for tool_call in tool_calls:
        if tool_call["name"] == "add_note":
            args = tool_call["args"]
            notes.append({"title": args["title"], "content": args["content"]})

    # The graph stops here until the user decides, and then this node runs again
    # from its first line. So nothing above may save or change anything. The
    # second time, interrupt() does not stop but returns the decision.
    approved = interrupt({"notes": notes})
    if approved:
        return Command(goto="tools")

    # OpenAI returns an error if any tool call has no result, so every call in
    # this message needs one, also a search that was requested next to the note.
    results = []
    for tool_call in tool_calls:
        results.append(ToolMessage(REJECTED_MESSAGE, tool_call_id=tool_call["id"]))
    return Command(goto="chat", update={"messages": results})


async def save_memory(state: State, runtime: Runtime[Context]) -> None:
    namespace = ("memories", str(runtime.context.user_id))
    latest_user_message = filter_messages(state["messages"], include_types="human")[-1]
    system_message = SystemMessage(MEMORY_PROMPT.format(facts=state["facts"]))
    try:
        changes = await memory_llm.ainvoke([system_message, latest_user_message])
        for key in changes.delete:
            await runtime.store.adelete(namespace, key)
        # Saving with an existing key replaces the old value.
        for fact in changes.save:
            await runtime.store.aput(namespace, fact.key, {"value": fact.value})
    except Exception:
        # The user already has the reply, so a memory problem must not turn it
        # into an error.
        logger.exception("Saving memory failed")


def build_graph(
    mcp_tools: list[BaseTool], checkpointer: BaseCheckpointSaver, store: BaseStore
) -> CompiledStateGraph:
    """Build the graph once at startup, when the tools of the MCP server are known.

    Only the nodes that need the tools, plan and chat, are defined in here.
    """
    tools = local_tools + mcp_tools

    # The MCP tools take a user_id, but the model must not see or choose it. So
    # the model gets their definitions without user_id, and add_user_id below
    # fills it in.
    mcp_tool_names = []
    tool_definitions = list(local_tools)
    for mcp_tool in mcp_tools:
        mcp_tool_names.append(mcp_tool.name)
        definition = convert_to_openai_tool(mcp_tool)
        parameters = definition["function"]["parameters"]

        properties = {}
        for name, schema in parameters["properties"].items():
            if name != "user_id":
                properties[name] = schema
        required = []
        for name in parameters.get("required", []):
            if name != "user_id":
                required.append(name)

        # New dicts, so the tool's own schema keeps user_id for ToolNode.
        model_parameters = dict(parameters)
        model_parameters["properties"] = properties
        model_parameters["required"] = required
        definition["function"] = dict(definition["function"])
        definition["function"]["parameters"] = model_parameters
        tool_definitions.append(definition)

    llm_with_tools = llm.bind_tools(tool_definitions)
    # "none" means that the model cannot call a tool and has to answer with text.
    llm_must_answer = llm.bind_tools(tool_definitions, tool_choice="none")

    async def add_user_id(
        request: ToolCallRequest,
        execute: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command]],
    ) -> ToolMessage | Command:
        """Runs around every tool call, and gives each MCP tool the current user."""
        if request.tool_call["name"] in mcp_tool_names:
            # Copies, so the tool call in the chat history does not change.
            args = dict(request.tool_call["args"])
            # Always overwritten, so a user_id from the model is never used.
            args["user_id"] = str(request.runtime.context.user_id)
            tool_call = dict(request.tool_call)
            tool_call["args"] = args
            request = request.override(tool_call=tool_call)
        return await execute(request)

    async def plan(state: State) -> dict:
        tool_names = []
        for tool in tools:
            tool_names.append(tool.name)
        system_message = SystemMessage(PLAN_PROMPT.format(tools=", ".join(tool_names)))

        try:
            result = await plan_llm.ainvoke([system_message] + state["messages"])
            steps = result.steps
        except Exception:
            # The assistant can also answer without a plan.
            logger.exception("Planning failed")
            steps = []

        # One step is not a plan, even if the model returns it.
        if len(steps) == 1:
            steps = []
        # Always return the plan, also an empty one. Otherwise the plan of the
        # previous message would stay in the state.
        return {"plan": steps}

    async def chat(state: State) -> dict:
        # Count the tool rounds since the latest user message, from the end backwards.
        tool_rounds = 0
        for message in reversed(state["messages"]):
            if message.type == "human":
                break
            if message.type == "ai" and message.tool_calls:
                tool_rounds += 1

        # The system prompt is added here and not returned, so it is never saved.
        prompt = SYSTEM_PROMPT.format(facts=state["facts"])
        if state["plan"]:
            # Write one numbered line for each step, for example "1. Search the rules".
            step_lines = []
            for number, step in enumerate(state["plan"], start=1):
                step_lines.append(f"{number}. {step}")
            prompt += FOLLOW_PLAN_PROMPT.format(steps="\n".join(step_lines))
        messages = [SystemMessage(prompt)] + state["messages"]
        if tool_rounds < MAX_TOOL_ROUNDS:
            reply = await llm_with_tools.ainvoke(messages)
        else:
            reply = await llm_must_answer.ainvoke(messages)

        for tool_call in reply.tool_calls:
            logger.info("Tool call: %s %s", tool_call["name"], tool_call["args"])
        return {"messages": [reply]}

    builder = StateGraph(State, context_schema=Context)
    builder.add_node("load_memory", load_memory)
    builder.add_node("plan", plan)
    builder.add_node("chat", chat)
    # No edges from here: the node returns a Command that names the next node.
    builder.add_node("approval", approval)
    # With handle_tool_errors, a failed tool returns an error message to the model
    # instead of stopping the graph. ToolNode gets the MCP tools with user_id, so
    # the arguments from add_user_id are checked against the full definition.
    builder.add_node(
        "tools", ToolNode(tools, handle_tool_errors=True, awrap_tool_call=add_user_id)
    )
    builder.add_node("save_memory", save_memory)
    builder.add_edge(START, "load_memory")
    builder.add_edge("load_memory", "plan")
    builder.add_edge("plan", "chat")
    builder.add_conditional_edges("chat", choose_next_node)
    builder.add_edge("tools", "chat")
    builder.add_edge("save_memory", END)
    return builder.compile(checkpointer=checkpointer, store=store)
