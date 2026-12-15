from langchain_core.messages import SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, MessagesState, StateGraph

from app.ai.prompts import SYSTEM_PROMPT
from app.config import settings

llm = ChatOpenAI(model=settings.chat_model, api_key=settings.openai_api_key)


async def chat(state: MessagesState) -> dict:
    # The system prompt is added here and not returned, so it is never saved.
    messages = [SystemMessage(SYSTEM_PROMPT)] + state["messages"]
    return {"messages": [await llm.ainvoke(messages)]}


# main.py compiles this at startup, because the checkpointer needs a database
# connection that does not exist yet when this file is imported.
builder = StateGraph(MessagesState)
builder.add_node("chat", chat)
builder.add_edge(START, "chat")
builder.add_edge("chat", END)
