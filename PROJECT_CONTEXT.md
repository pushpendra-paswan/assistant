# Project Context

## Current status

- Phase 4 (RAG) is complete. Last milestone: Milestone 4.
- Works now: a chat page with streamed replies, follow-up questions, and old chats that can be reopened or deleted.
- The assistant saves lasting facts about the user and uses them in every chat. The user can change a fact or ask to forget it.
- The user can upload PDFs and ask about them in any chat. Answers name the file and page.
- Tested with the real OpenAI models (`gpt-5.4-mini` and `text-embedding-3-small`).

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
| `EMBEDDING_MODEL` | Model that turns chunks and questions into vectors |
| `USER_ID` | The one fixed user. Saved facts belong to this ID |

A real environment variable wins over `.env`. This starts a second app on port 8001 with its own facts:
`docker compose run --rm -d -e USER_ID=test -p 8001:8000 app`. Conversations and documents have no user, so both apps show the same ones.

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
| `app/api/documents.py` | Document routes, turns an unusable file into a 400 and an OpenAI failure into a 502 |
| `app/services/conversation_service.py` | Conversation logic, also deletes the chat's messages |
| `app/services/chat_service.py` | Reads old messages, sets the title, runs the graph and yields reply events |
| `app/services/document_service.py` | Reads, splits, embeds and saves a PDF, and searches the chunks |
| `app/repositories/conversation_repository.py` | Conversation queries |
| `app/repositories/document_repository.py` | Document queries and the vector search |
| `app/ai/graph.py` | The models, the state, the four nodes and the graph's edges |
| `app/ai/prompts.py` | System prompt and memory prompt |
| `frontend/index.html`, `style.css` | The chat page |
| `frontend/app.js` | Chat list, document list and upload, sending messages, reading the stream |
| `samples/company_handbook.pdf` | 3 pages about an invented company, for trying the document search |
| `alembic/env.py` | Connects Alembic to `Settings` and the models, skips LangGraph's tables |
| `alembic/versions/` | Migrations, made from the template `alembic/script.py.mako` |
| `docker-compose.yml`, `Dockerfile`, `requirements.txt` | `db` and `app` services, the app image and its pinned libraries |

## Database

| Table | Columns |
|---|---|
| `conversations` | `id` (UUID, primary key), `title` (text), `created_at` (timestamp with time zone, defaults to now) |
| `documents` | `id` (UUID, primary key), `filename` (text), `created_at` (timestamp with time zone, defaults to now) |
| `document_chunks` | `id` (UUID, primary key), `document_id` (deleted with its document), `page_number`, `content` (text), `embedding` (`vector(1536)`) |

The migration turns on the `vector` extension. Alembic also keeps its own `alembic_version` table.

**Messages are stored by the LangGraph checkpointer**, in `checkpoints`, `checkpoint_blobs` and `checkpoint_writes` (plus `checkpoint_migrations`). LangGraph creates these at startup with `setup()`. The `thread_id` in them is the conversation `id`.

**Facts are stored by the LangGraph store**, in `store` (plus `store_migrations`), also created by `setup()`. One row is one fact: `prefix` is `memories.<USER_ID>`, `key` is for example `preferred_language`, and `value` is `{"value": "Python"}`.

Short-term memory (the checkpointer) belongs to one chat and is deleted with it. Long-term memory (the store) is used in every chat, until the user asks to forget a fact.

## API

| Endpoint | Result |
|---|---|
| `POST /conversations` | 201 and the new conversation, titled "New chat" |
| `GET /conversations` | 200 and all conversations, newest first |
| `DELETE /conversations/{id}` | 204, also deletes the messages |
| `GET /conversations/{id}/messages` | 200 and a list of `role` (`user` or `assistant`) and `content` |
| `POST /conversations/{id}/messages` | Takes `{"content": "..."}`, streams the reply. 422 if the message is empty or only spaces |
| `POST /documents` | Takes one PDF in the form field `file`. 201 and the new document |
| `GET /documents` | 200 and all documents, newest first |
| `DELETE /documents/{id}` | 204, also deletes the chunks |

An upload returns 400 if the file is not a PDF, is damaged or password-protected, has no readable text or is over 10 MB, and 502 if OpenAI fails. Nothing is saved then. A document is `id`, `filename` and `created_at`.

An unknown conversation or document returns 404, and an ID that is not a UUID returns 422. A conversation is `id`, `title` and `created_at`.

The reply is a stream of server-sent events:

```
data: {"type": "token", "text": "..."}       many times
data: {"type": "done"}                       last, on success
data: {"type": "error", "message": "..."}    last, on failure
```

## Graph

```
START → load_memory → retrieve → chat → save_memory → END
```

- State: `messages` (the full message history), `facts` (a dict of key and value) and `chunks` (a list of `filename`, `page_number` and `content`).
- `load_memory`: reads the user's facts from the store into `facts`.
- `retrieve`: searches the documents with the latest user message and replaces `chunks`.
- `chat`: adds the system prompt with the facts and the chunks, calls the model with the full history and saves the reply.
- `save_memory`: sends the latest user message and the facts to the model, which returns facts to save and keys to delete. An error here is only logged.

**Upload**, inside the request: read each page with `pypdf` → split each page into chunks of up to 1000 characters with an overlap of 150 → embed all chunks → save the document and its chunks in one transaction.

**Search**: embed the question → get the 5 chunks with the smallest cosine distance, from all documents.

## Decisions

- **Plain database URL in `.env`:** `config.py` builds the SQLAlchemy one, because the LangGraph checkpointer needs the plain one.
- **`expire_on_commit=False`:** otherwise reading an object after a commit fails with an async session.
- **Sync Alembic:** psycopg 3 uses the same URL for sync and async, so migrations need no async code.
- **Database port not published:** only the app needs it. Use `docker compose exec db psql -U postgres -d assistant` to look inside.
- **API only on `127.0.0.1`:** there is no login, so other machines on the network cannot reach it.
- **Health check uses `-h localhost`:** Postgres runs a temporary socket-only server on first start, which must not count as ready.
- **Graph compiled in the lifespan:** the checkpointer and the store need open database connections, which exist only while the app runs.
- **404 check and title before streaming:** once the stream starts, the status code cannot change.
- **Service yields plain dicts, the route makes them SSE:** the service then knows nothing about HTTP.
- **"New chat" button saves nothing:** the page creates the conversation when the first message is sent, so empty chats do not pile up.
- **All facts go into the prompt:** one user has few facts, so no search is needed to pick the right ones.
- **`save_memory` runs after `chat`:** the user sees the reply first, and a failed save cannot break it.
- **Separate model object without streaming for `save_memory`:** streamed structured output prints a warning with the user's facts to the log.
- **No vector index:** exact search is fast enough for a small project and always finds the closest chunks.
- **No distance limit in the search:** there are always 5 chunks if enough exist, and the prompt tells the model to ignore the ones that do not help.
- **Embedding before saving:** an OpenAI failure leaves nothing in the database.
- **Any `pypdf` failure means "could not be read":** damaged files fail in many different ways, not only with `pypdf`'s own errors.

## Known issues

- The Send button and the chat list stay disabled for a moment after the reply ends, because `done` is sent when `save_memory` has finished.
- Each chat's checkpoints keep a copy of the facts loaded at that time. A forgotten fact is no longer used, but the copy stays in the database until that chat is deleted.
- `save_memory` sees only the latest user message, so "forget that" may not be understood.
- The checkpointer and the store each use one database connection. If only the database restarts, messages return 500 until `docker compose restart app`.
- If a reply fails, the user's message stays in the history without an answer, and the model sees it next time.
- A follow-up such as "What about exchanges?" may find the wrong chunks, because only the latest message is searched. Milestone 5 improves this.
- Deleting a document does not change old chats. Earlier answers stay in their history, and their checkpoints keep a copy of the chunks until the chat is deleted.
- Reading a large PDF blocks the server, so other requests wait until it is done.
- A PDF with AES encryption is rejected even if it opens without a password, because `pypdf` needs the extra `cryptography` library for it.
- Changing `EMBEDDING_MODEL` makes the saved vectors useless. Delete and upload the documents again.
