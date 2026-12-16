# Project Context

## Current status

- Phase 5 (tool calling) is complete. Last milestone: Milestone 5.
- Works now: a chat page with streamed replies, follow-up questions, and old chats that can be reopened or deleted.
- The assistant saves lasting facts about the user and uses them in every chat. The user can change a fact or ask to forget it.
- The user can upload PDFs and ask about them in any chat. Answers name the file and page.
- The assistant decides by itself when to search the documents, save or list notes, or calculate. The sidebar shows the notes.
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
`docker compose run --rm -d -e USER_ID=test -p 8001:8000 app`. Conversations, documents and notes have no user, so both apps show the same ones.

## Files

| File | What it does |
|---|---|
| `app/main.py` | Creates the app, opens the checkpointer and the store and compiles the graph at startup, turns on INFO logs for `app`, registers routers and the frontend |
| `app/config.py` | `Settings` class, reads `.env` and builds the SQLAlchemy URL |
| `app/database.py` | Async engine, `SessionLocal` and the `get_session` dependency |
| `app/models.py` | SQLAlchemy tables |
| `app/schemas.py` | Pydantic request and response models |
| `app/api/conversations.py` | Conversation routes, turns "not found" into a 404 |
| `app/api/chat.py` | Message routes, the `get_graph` dependency, formats events as server-sent events |
| `app/api/documents.py` | Document routes, turns an unusable file into a 400 and an OpenAI failure into a 502 |
| `app/api/notes.py` | The route that lists notes |
| `app/services/conversation_service.py` | Conversation logic, also deletes the chat's messages |
| `app/services/chat_service.py` | Reads the visible messages of an old chat, sets the title, runs the graph and yields reply events |
| `app/services/document_service.py` | Reads, splits, embeds and saves a PDF, and searches the chunks |
| `app/services/note_service.py` | Saves and lists notes |
| `app/repositories/conversation_repository.py` | Conversation queries |
| `app/repositories/document_repository.py` | Document queries and the vector search |
| `app/repositories/note_repository.py` | Note queries |
| `app/ai/graph.py` | The models, the state, the four nodes and the graph's edges |
| `app/ai/tools.py` | The four tools that the model can call |
| `app/ai/prompts.py` | System prompt and memory prompt |
| `frontend/index.html`, `style.css` | The chat page |
| `frontend/app.js` | Chat list, document list and upload, note list, sending messages, reading the stream |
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
| `notes` | `id` (UUID, primary key), `title` (text), `content` (text), `created_at` (timestamp with time zone, defaults to now) |

The documents migration turns on the `vector` extension. Alembic also keeps its own `alembic_version` table.

**Messages are stored by the LangGraph checkpointer**, in `checkpoints`, `checkpoint_blobs` and `checkpoint_writes` (plus `checkpoint_migrations`). LangGraph creates these at startup with `setup()`. The `thread_id` in them is the conversation `id`.

**Facts are stored by the LangGraph store**, in `store` (plus `store_migrations`), also created by `setup()`. One row is one fact: `prefix` is `memories.<USER_ID>`, `key` is for example `preferred_language`, and `value` is `{"value": "Python"}`.

Short-term memory (the checkpointer) belongs to one chat and is deleted with it. Long-term memory (the store) is used in every chat, until the user asks to forget a fact.

## API

| Endpoint | Result |
|---|---|
| `POST /conversations` | 201 and the new conversation, titled "New chat" |
| `GET /conversations` | 200 and all conversations, newest first |
| `DELETE /conversations/{id}` | 204, also deletes the messages |
| `GET /conversations/{id}/messages` | 200 and a list of `role` (`user` or `assistant`) and `content`, without tool calls and tool results |
| `POST /conversations/{id}/messages` | Takes `{"content": "..."}`, streams the reply. 422 if the message is empty or only spaces |
| `POST /documents` | Takes one PDF in the form field `file`. 201 and the new document |
| `GET /documents` | 200 and all documents, newest first |
| `DELETE /documents/{id}` | 204, also deletes the chunks |
| `GET /notes` | 200 and all notes, newest first, each with `id`, `title`, `content` and `created_at` |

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
START → load_memory → chat → save_memory → END
                      ↓  ↑
                      tools
```

- State: `messages` (the full message history, with tool calls and tool results) and `facts` (a dict of key and value).
- `load_memory`: reads the user's facts from the store into `facts`. It also removes a tool call that has no result just before the new message, which is left when the browser disconnects while a tool runs.
- `chat`: adds the system prompt with the facts, calls the model with the full history and logs each tool call. After 8 tool rounds for one user message it uses `tool_choice="none"`, so the model must answer.
- After `chat`: to `tools` if the reply has tool calls, otherwise to `save_memory`.
- `tools`: a `ToolNode` that runs the tool calls and goes back to `chat`. A failed tool returns an error message to the model.
- `save_memory`: sends the latest user message and the facts to the model, which returns facts to save and keys to delete. An error here is only logged.

| Tool | What it does |
|---|---|
| `search_documents(query)` | Returns the closest chunks as text, each with its filename and page |
| `add_note(title, content)` | Saves a note |
| `list_notes()` | Returns the 20 newest notes |
| `calculator(a, b, operation)` | `add`, `subtract`, `multiply` or `divide` |

See which tools the model chose: `docker compose logs app | grep "Tool call"`. This prints the inputs too, also the text of a new note.

**Upload**, inside the request: read each page with `pypdf` → split each page into chunks of up to 1000 characters with an overlap of 150 → embed all chunks → save the document and its chunks in one transaction.

**Search**: embed the query → get the 5 chunks with the smallest cosine distance, from all documents.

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
- **Search is a tool, not a fixed step:** the model writes its own query, so follow-up questions work, and a question such as "What is Docker?" needs no search.
- **A new search for each document question:** the prompt asks for it even if an earlier result has the answer, because the documents may have changed.
- **Only `app` logs INFO:** the tool calls are easy to find, without a line for every OpenAI request.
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
- Tool results stay in the chat history and are sent to the model again with every message, so long chats use more tokens.
- If the browser disconnects while `add_note` runs, the note may still be saved, but the chat does not know it. Asking again then saves it twice.
- A failed tool is reported only to the model, not in the log.
- Notes cannot be edited or deleted in the app.
- Deleting a document does not change old chats. Earlier answers and search results stay in their history until the chat is deleted.
- Reading a large PDF blocks the server, so other requests wait until it is done.
- A PDF with AES encryption is rejected even if it opens without a password, because `pypdf` needs the extra `cryptography` library for it.
- Changing `EMBEDDING_MODEL` makes the saved vectors useless. Delete and upload the documents again.
