# Project Context

## Current status

- Phase 3 (long-term memory) is complete. Last milestone: Milestone 3.
- Works now: a chat page with streamed replies, follow-up questions, and old chats that can be reopened or deleted.
- The assistant saves lasting facts about the user and uses them in every chat. The user can change a fact or ask to forget it.
- Tested with the real OpenAI model (`gpt-5.4-mini`).

## How to run

```bash
cp .env.example .env          # first time only, then set OPENAI_API_KEY in .env
docker compose up --build     # database, migrations, then the app on port 8000
docker compose restart app    # needed after changing .env
docker compose down           # stop and keep the data
docker compose down -v        # stop and delete the data
```

Chat page: http://localhost:8000. Interactive API docs: http://localhost:8000/docs

After changing `app/models.py`, with the containers running:

```bash
docker compose exec app alembic revision --autogenerate -m "describe the change"
docker compose exec app alembic upgrade head
docker compose exec app alembic check
```

## Settings

| Name in `.env` | Purpose |
|---|---|
| `DATABASE_URL` | Plain Postgres URL |
| `OPENAI_API_KEY` | OpenAI key |
| `CHAT_MODEL` | Model for replies and for choosing facts |
| `USER_ID` | The one fixed user. Saved facts belong to this ID |

A real environment variable wins over `.env`. This starts a second app on port 8001 with its own facts:
`docker compose run --rm -d -e USER_ID=test -p 8001:8000 app`. Conversations have no user, so both apps show the same chats.

## Files

| File | What it does |
|---|---|
| `app/main.py` | Creates the app, opens the checkpointer and the store and compiles the graph at startup, registers routers and the frontend |
| `app/config.py` | `Settings` class, reads `.env` and builds the SQLAlchemy URL |
| `app/database.py` | Async engine, `SessionLocal` and the `get_session` dependency |
| `app/models.py` | SQLAlchemy tables |
| `app/schemas.py` | Pydantic request and response models |
| `app/api/conversations.py` | Conversation routes, turns "not found" into a 404 |
| `app/api/chat.py` | Message routes, the `get_graph` dependency, formats events as server-sent events |
| `app/services/conversation_service.py` | Conversation logic, also deletes the chat's messages |
| `app/services/chat_service.py` | Reads old messages, sets the title, runs the graph and yields reply events |
| `app/repositories/conversation_repository.py` | Conversation queries |
| `app/ai/graph.py` | The models, the state, the three nodes and the graph's edges |
| `app/ai/prompts.py` | System prompt and memory prompt |
| `frontend/index.html`, `style.css` | The chat page |
| `frontend/app.js` | Chat list, sending messages, reading the stream |
| `alembic.ini` | Alembic paths and log output |
| `alembic/env.py` | Connects Alembic to `Settings` and the models, skips LangGraph's tables |
| `alembic/script.py.mako` | Alembic's template for new migration files |
| `alembic/versions/` | Migrations |
| `docker-compose.yml` | `db` and `app` services |
| `Dockerfile` | Python image with the requirements installed |
| `requirements.txt` | Pinned libraries |

## Database

| Table | Columns |
|---|---|
| `conversations` | `id` (UUID, primary key), `title` (text), `created_at` (timestamp with time zone, defaults to now) |

Alembic also keeps its own `alembic_version` table.

**Messages are stored by the LangGraph checkpointer**, in `checkpoints`, `checkpoint_blobs` and `checkpoint_writes` (plus `checkpoint_migrations`). LangGraph creates these at startup with `setup()`. The `thread_id` in them is the conversation `id`.

**Facts are stored by the LangGraph store**, in `store` (plus `store_migrations`), also created by `setup()`. One row is one fact: `prefix` is `memories.<USER_ID>`, `key` is for example `preferred_language`, and `value` is `{"value": "Python"}`.

| | Short-term memory | Long-term memory |
|---|---|---|
| Holds | All messages of one chat | Facts about the user |
| Kept by | Checkpointer (`AsyncPostgresSaver`) | Store (`AsyncPostgresStore`) |
| Found by | Conversation `id` | `("memories", USER_ID)` |
| Used in | That chat only | Every chat |
| Deleted when | The chat is deleted | The user asks to forget the fact |

## API

| Endpoint | Result |
|---|---|
| `POST /conversations` | 201 and the new conversation, titled "New chat" |
| `GET /conversations` | 200 and all conversations, newest first |
| `DELETE /conversations/{id}` | 204, also deletes the messages |
| `GET /conversations/{id}/messages` | 200 and a list of `role` (`user` or `assistant`) and `content` |
| `POST /conversations/{id}/messages` | Takes `{"content": "..."}`, streams the reply. 422 if the message is empty or only spaces |

An unknown conversation returns 404, and an ID that is not a UUID returns 422. A conversation is `id`, `title` and `created_at`.

The reply is a stream of server-sent events:

```
data: {"type": "token", "text": "..."}       many times
data: {"type": "done"}                       last, on success
data: {"type": "error", "message": "..."}    last, on failure
```

## Graph

```
START → load_memory → chat → save_memory → END
```

- State: `messages` (the full message history) and `facts` (a dict of key and value).
- `load_memory`: reads the user's facts from the store into `facts`.
- `chat`: adds the system prompt with the facts, calls the model with the full history and saves the reply.
- `save_memory`: sends the latest user message and the facts to the model, which returns facts to save and keys to delete. An error here is only logged.

## Decisions

- **Plain database URL in `.env`:** `config.py` builds the SQLAlchemy one, because the LangGraph checkpointer needs the plain one.
- **`expire_on_commit=False`:** otherwise reading an object after a commit fails with an async session.
- **Sync Alembic:** psycopg 3 uses the same URL for sync and async, so migrations need no async code.
- **No Alembic offline mode:** migrations always run against the real database, so `env.py` leaves out that branch.
- **Delete is one query:** the affected row count tells the service whether the conversation existed, so no lookup is needed first.
- **Database port not published:** only the app needs it. Use `docker compose exec db psql -U postgres -d assistant` to look inside.
- **API only on `127.0.0.1`:** there is no login, so other machines on the network cannot reach it.
- **Container runs as user 1000:** files it creates in the mounted folder belong to the normal Linux user, not root.
- **Health check uses `-h localhost`:** Postgres runs a temporary socket-only server on first start, which must not count as ready.
- **Graph compiled in the lifespan:** the checkpointer and the store need open database connections, which exist only while the app runs.
- **404 check and title before streaming:** once the stream starts, the status code cannot change.
- **First message found by an empty graph state:** comparing the title with "New chat" would fail for a chat really called that.
- **Service yields plain dicts, the route makes them SSE:** the service then knows nothing about HTTP.
- **"New chat" button saves nothing:** the page creates the conversation when the first message is sent, so empty chats do not pile up.
- **All facts go into the prompt:** one user has few facts, so no search is needed to pick the right ones.
- **`save_memory` runs after `chat`:** the user sees the reply first, and a failed save cannot break it.
- **Separate model object without streaming for `save_memory`:** streamed structured output prints a warning with the user's facts to the log.

## Known issues

- The Send button and the chat list stay disabled for a moment after the reply ends, because `done` is sent when `save_memory` has finished.
- Each chat's checkpoints keep a copy of the facts loaded at that time. A forgotten fact is no longer used, but the copy stays in the database until that chat is deleted.
- `save_memory` sees only the latest user message, so "forget that" may not be understood.
- The checkpointer and the store each use one database connection. If only the database restarts, messages return 500 until `docker compose restart app`.
- If a reply fails, the user's message stays in the history without an answer, and the model sees it next time.
