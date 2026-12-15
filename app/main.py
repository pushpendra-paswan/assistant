from fastapi import FastAPI

from app.api import conversations

app = FastAPI(title="Personal AI Assistant")
app.include_router(conversations.router)
