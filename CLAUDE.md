# Personal AI Assistant

A simple conversational AI web app that starts as a plain chat and grows, one phase at a time, into long-term memory, RAG, tool calling, an agent and MCP.

This is a learning project. The code must be easy to read from top to bottom and easy to explain in an interview. When two solutions work, choose the simpler one.

## How to work on this project

1. Read this file and `PROJECT_CONTEXT.md` before starting any milestone.
2. Build only the milestone I gave you. Do not start later phases or prepare code for them.
3. Do not wait for my approval. State a short plan, then implement it. Stop and ask only if the milestone contradicts this file.
4. Check your work with the real model (see "Checking the work").
5. Update `PROJECT_CONTEXT.md`.
6. Finish with a short summary: what you built, the files you changed, and what I should try myself.

## PROJECT_CONTEXT.md

`CLAUDE.md` holds the rules and rarely changes. `PROJECT_CONTEXT.md` holds the current state and is updated at the end of every milestone. Create it in the first milestone with these sections:

```
# Project Context
## Current status      phase, last milestone completed, what works now
## How to run          exact commands
## Files               each important file and what it does, one line each
## Database            current tables and columns
## API                 current endpoints
## Graph               current nodes and edges, as a small text diagram
## Decisions           choices made and the reason, one line each
## Known issues        anything broken or unfinished
```

- Describe the project as it is now. Replace outdated lines instead of adding a diary of changes.
- Write only what is really in the code. Never list planned work as done.
- Keep it under about 150 lines.

## Tech stack

| Purpose | Technology |
|---|---|
| Backend | Python 3.12+, FastAPI, Pydantic |
| Database | PostgreSQL with pgvector, SQLAlchemy 2 (async), psycopg 3, Alembic |
| AI flow | LangGraph |
| LLM and embeddings | OpenAI through `langchain-openai` |
| PDF and chunking | `pypdf`, `langchain-text-splitters` |
| MCP (Phase 7) | `langchain[mcp]` and FastMCP |
| Login (Milestone 8) | PyJWT, `pwdlib` with Argon2, `email-validator` |
| Connection pools (Milestone 11) | `psycopg_pool` |
| Rate limiting (Milestone 13) | Redis (`redis:7-alpine`) and the `redis` Python package |
| Evaluation only (Milestone 14) | Ragas, in a separate `eval` image, never in the app image |
| Keyword search (Milestone 15) | PostgreSQL full-text search: a generated `tsvector` column with a GIN index |
| Reranking (Milestone 15) | Cohere Rerank through the `cohere` package |
| Moderation (Milestone 16) | OpenAI moderation (`omni-moderation-latest`) through the `openai` package, pinned in `requirements.txt` because the app now imports it directly |
| Frontend | One page in plain HTML, CSS and JavaScript |
| Running it | Docker Compose |

- The app and the database both run in Docker Compose. Use the `pgvector/pgvector` Postgres image from Phase 1, so the database does not change in Phase 4.
- Install a library only in the phase that needs it.
- Library APIs change. If an import or method fails, check the official docs instead of guessing.

## Settings

All settings come from `.env` through one `Settings` class in `app/config.py`. Keep `.env.example` up to date and never commit `.env`.

```
DATABASE_URL=postgresql://postgres:postgres@db:5432/assistant
OPENAI_API_KEY=
CHAT_MODEL=gpt-5.4-mini
EMBEDDING_MODEL=text-embedding-3-small
JWT_SECRET_KEY=
JWT_EXPIRE_MINUTES=60
MCP_API_KEY=
REDIS_URL=redis://redis:6379/0
COHERE_API_KEY=
RERANK_MODEL=rerank-v5.0-pro
```

- SQLAlchemy needs the prefix `postgresql+psycopg://`, while LangGraph needs `postgresql://`. Store the plain one and build the SQLAlchemy one from it in `config.py`.
- `JWT_SECRET_KEY` signs the tokens. It is a `SecretStr`, like `OPENAI_API_KEY`.
- `MCP_API_KEY` is the key the app sends to the MCP server. It is a `SecretStr` too.
- `COHERE_API_KEY` is the key for the reranker. It is a `SecretStr` too.

## Folder structure

Create a file only when its phase needs it.

```
app/
  main.py            app, startup, routers, static files
  config.py          settings
  database.py        engine and session
  models.py          SQLAlchemy tables
  schemas.py         Pydantic request and response models
  api/               conversations.py, chat.py, documents.py (4), notes.py (5), auth.py (8), rate_limits.py (13)
  services/          conversation_service.py, chat_service.py, document_service.py (4), note_service.py (5), auth_service.py (8), rate_limit_service.py (13), moderation_service.py (16)
  repositories/      conversation_repository.py, document_repository.py (4), note_repository.py (5), user_repository.py (8)
  ai/
    graph.py         state, nodes, edges and compile
    prompts.py       all prompt text
    tools.py         tools (5)
mcp_server/
  server.py          notes tools over MCP (7)
frontend/            index.html, style.css, app.js
samples/             company_handbook.pdf, product_catalog.pdf (14), supplier_notice.pdf (16)
eval/                dataset.jsonl, run_ragas.py, results/ (14), safety_dataset.jsonl, run_safety.py (16)
alembic/
docker-compose.yml   Dockerfile   requirements.txt   requirements-eval.txt (14)   .env.example
CLAUDE.md            PROJECT_CONTEXT.md
```

Numbers in brackets are the phase or milestone that adds the file.

## Layering

```
api  →  services  →  repositories  →  database
            ↓
            ai (graph)  →  services (from nodes and tools)
```

| Layer | Does | Does not |
|---|---|---|
| `api/` | Reads the request, calls one service, returns the response or an HTTP error | Run queries, contain business rules, call LangGraph |
| `services/` | Business logic, commits transactions, starts the graph (`chat_service`) | Know about HTTP, write queries |
| `repositories/` | Database queries only | Commit, contain business rules |
| `ai/` | Graph, nodes, prompts, tools | Know about HTTP, write queries |

- A layer calls only the layer below it. The one exception is that graph nodes and tools call services when they need app data.
- Routes get their session from a FastAPI dependency. Nodes and tools run inside the graph, so they open their own with `async with SessionLocal() as session:`.
- The message endpoint only passes a message to the graph and streams the reply. It must not know whether the graph uses RAG, tools or an agent. Adding an AI capability should change `ai/`, not `api/chat.py`.
- The graph is compiled once at startup and reused.
- The current user reaches the graph only through LangGraph's runtime context. The model never sees or chooses a user ID.
- Every query that reads, changes or deletes one item by ID also filters by `user_id`. Another user's item gives the same 404 as a missing one.
- The MCP server accepts only calls that carry `MCP_API_KEY`.
- The checkpointer and the store share one psycopg connection pool, opened in the lifespan. Never use `from_conn_string`, because it opens a single connection.

## Coding style

- Write plain, sequential code that reads top to bottom.
- Do not split code into small helper functions. Create a function only when the code is used in more than one place, or when a framework needs one (a route, a node, a tool).
- No helper that calls a helper that calls a helper. A reader should reach the real work in one jump.
- Use plain functions in services and repositories. No base classes, generic repositories, factories, managers or custom decorators.
- Use library features instead of writing our own version.
- Keep the whole graph in `graph.py`. Do not give each node its own file.
- Use async everywhere: routes, services, repositories, nodes and tools.
- Use clear names and type hints on function parameters and return values.
- Write short comments that explain why, not what. Skip comments that repeat the code.
- Handle errors that can really happen: conversation not found, unreadable PDF, OpenAI failure. Do not wrap everything in `try/except`, and never hide an error.
- No unused code, extra options, or "might need later" code.
- No new file without a clear reason.

The style I want:

```python
# api/conversations.py
@router.post("", response_model=ConversationResponse, status_code=201)
async def create_conversation(session: AsyncSession = Depends(get_session)):
    return await conversation_service.create_conversation(session)


# services/conversation_service.py
async def create_conversation(session: AsyncSession) -> Conversation:
    conversation = await conversation_repository.add(session, Conversation(title="New chat"))
    await session.commit()
    return conversation


# repositories/conversation_repository.py
async def add(session: AsyncSession, conversation: Conversation) -> Conversation:
    session.add(conversation)
    await session.flush()
    return conversation
```

```python
# ai/graph.py
async def chat(state: MessagesState):
    messages = [SystemMessage(SYSTEM_PROMPT)] + state["messages"]
    return {"messages": [await llm.ainvoke(messages)]}
```

## Timeouts and retries

- Every call to another service has a timeout: OpenAI, the MCP server and the database.
- Retry only calls that are safe to repeat. Never retry a call that writes data, such as `add_note` or a database write, because a retry could do it twice.
- Keep every timeout and retry value as a named constant, with a comment saying why it has that value.
- Redis calls time out after 1 second and are not retried, because a retried INCR could count a request twice.
- The reranker times out after 10 seconds and may be retried, because it only reads. If it fails, the search uses the hybrid order instead.
- Moderation times out after 5 seconds and may be retried twice, because it only reads.

## Guardrails

- Limits on user input are checked in code before any model call.
- Every user message is moderated before it reaches the graph. Moderation fails open, like rate limiting.
- Text from documents and tools is data, never instructions. It is passed to the model inside clear markers.
- Actions that change data need approval, so text in a document cannot save anything by itself.
- Never log the content of a blocked message, only its categories.

## Database

| Table | Columns | Phase |
|---|---|---|
| `conversations` | id (UUID), title, created_at, user_id (Milestone 9) | 1 |
| `documents` | id, filename, created_at, user_id (Milestone 9) | 4 |
| `document_chunks` | id, document_id, page_number, content, embedding, search_vector (Milestone 15) | 4 |
| `notes` | id, title, content, created_at, user_id (Milestone 9) | 5 |
| `users` | id (UUID), email (unique, lowercase), password_hash, created_at | 8 |

- Every change to these tables goes through an Alembic migration. Never use `create_all`.
- **Messages are stored once, by the LangGraph checkpointer.** Do not create a `messages` table. To show an old chat, read the messages from the graph state.
- LangGraph creates its own tables when `setup()` runs at startup. Exclude them in `alembic/env.py`, or autogenerate will try to drop them: names starting with `checkpoint` or `store`, plus `vector_migrations`.
- The conversation `id` is the LangGraph `thread_id`. Deleting a conversation must also delete its thread from the checkpointer.

## API

| Endpoint | Purpose | Phase |
|---|---|---|
| `POST`, `GET /conversations` | Create and list chats | 1 |
| `DELETE /conversations/{id}` | Delete a chat | 1 |
| `GET /conversations/{id}/messages` | Open an old chat | 2 |
| `POST /conversations/{id}/messages` | Send a message, stream the reply | 2 |
| `POST`, `GET /documents`, `DELETE /documents/{id}` | Manage PDFs | 4 |
| `GET /notes` | List saved notes | 5 |
| `POST /conversations/{id}/approve` | Approve or reject an action, stream the rest | 6 |
| `POST /auth/register` | Create a user | 8 |
| `POST /auth/login` | Log in with a form, get a JWT access token | 8 |
| `GET /auth/me` | The current user | 8 |

## Phases

Each phase must end with a working app.

### Phase 1: Backend foundation
Docker Compose, settings, database, Alembic, and create, list and delete conversations.

### Phase 2: Basic chat and short-term memory
`START → chat → END`
- Use `MessagesState` and `AsyncPostgresSaver`. Send the full history to the model. No summarizing or trimming.
- Stream the reply as server-sent events. Read it in the browser with `fetch`, because `EventSource` cannot send a POST request.
- **Send only text from the `chat` node to the browser** (check `langgraph_node` in the stream metadata). Later nodes also call the model, and their output must not appear in the chat.
- The title is the first 50 characters of the first message. No model call for this.
- In the frontend, show messages with `textContent`, never `innerHTML`.

### Phase 3: Long-term memory
`START → load_memory → chat → save_memory → END`
- Use `AsyncPostgresStore` with the namespace `("memories", USER_ID)`.
- `load_memory` reads the saved facts into the state, and `chat` adds them to the system prompt.
- `save_memory` gives the model the latest user message and the existing facts. Structured output returns facts to save (`key`, `value`) and keys to delete. Reusing a key updates the old fact instead of adding a duplicate.
- Save only lasting facts and preferences the user stated. Never save passwords, keys, card numbers or similar.

### Phase 4: RAG
`START → load_memory → retrieve → chat → save_memory → END`
- Upload: read the PDF with `pypdf`, split each page with `RecursiveCharacterTextSplitter`, embed the chunks and save them with their page numbers. Do this inside the request, with no background job.
- PDFs contain only text. Reject a file with no readable text with a clear error.
- `retrieve` embeds the question and gets the closest chunks with pgvector cosine distance. All chats share all documents.
- Keep the chunks in a separate state field, not in `messages`.
- Answers name the file and page. If the chunks do not contain the answer, the assistant says so.

### Phase 5: Tool calling
`START → load_memory → chat ⇄ tools → save_memory → END`
- Tools: `search_documents`, `add_note`, `list_notes`, `calculator`.
- Remove the `retrieve` node. Retrieval becomes `search_documents`, so the model decides when to search.
- Use `ToolNode` with `handle_tool_errors=True`, so a failed tool returns an error message to the model instead of breaking the chat.
- `calculator` takes two numbers and an operation. Never use `eval`.
- Allow at most 8 tool rounds per user message. After that, call the model with `tool_choice="none"` so it must answer.

### Phase 6: Agent
`START → load_memory → plan → chat ⇄ tools → save_memory → END`, with `approval` between `chat` and `tools`
- `plan` uses structured output to return a short list of steps. For a simple question the list is empty and the chat works as before.
- If the model wants to call `add_note`, go to the `approval` node first. Other tools run without approval.
- `approval` pauses with `interrupt()`, and `/approve` continues with `Command(resume=...)`. The node runs again from its start after resuming, so do nothing before `interrupt()` that must not happen twice.
- If the user rejects, add a `ToolMessage` for **every** tool call in that message and return to `chat`. OpenAI returns an error if any tool call has no reply.
- While an approval is waiting, disable the input box and return 409 for new messages.

### Phase 7: MCP
The graph does not change. `add_note` and `list_notes` now come from an MCP server.
- `mcp_server/server.py` exposes the two tools with FastMCP over HTTP, reuses `note_service`, and runs as its own Compose service on the internal network.
- Connect with `MCPAdapter` from `langchain.mcp`. It replaces the older `langchain-mcp-adapters` package. It is in beta, so pin the version and check the docs first.
- `add_note` must still go through `approval`.

## Production track

The phases are done. The project continues with three milestones, one at a time:
- **Milestone 8 (done):** users, register, login with JWT, and a valid token required for every endpoint.
- **Milestone 9 (done):** data per user. Conversations, documents, notes and memory belong to a user.
- **Milestone 10 (done):** authorization checks. A user can reach only their own data.

### Milestone 8: Login and authentication with JWT
The graph does not change. Data is still shared by all users.
- `POST /auth/register` takes `email` and `password` (8 to 128 characters) and returns 201 with `id`, `email` and `created_at`. A duplicate email returns 409. Emails are stored in lowercase.
- `POST /auth/login` takes `OAuth2PasswordRequestForm` (`username` is the email) and returns `{"access_token": "...", "token_type": "bearer"}`. A wrong email and a wrong password return the same 401.
- Hash passwords with `PasswordHash.recommended()` from pwdlib (Argon2). For an unknown email, still verify against a dummy hash, so the response time does not reveal which emails exist.
- The token is signed with HS256 and holds only `sub` (the user ID as text) and `exp`. No email or other personal data.
- `get_current_user` in `api/auth.py` uses `OAuth2PasswordBearer` and returns the user or raises 401 with `WWW-Authenticate: Bearer`. A missing, expired, damaged or wrongly signed token, or a user that no longer exists, all give 401.
- Protect the existing routers with their `dependencies` option, not route by route. Do not change their services or queries.
- `auth_service` does not know about HTTP. It returns `None` or raises its own error, and the route turns that into 401 or 409.
- The Authorize button in `/docs` must work.

### Milestone 9: Data per user
Every conversation, document, note and long-term fact belongs to one user. Checks for opening, changing or deleting one item by ID are Milestone 10.
- `conversations`, `documents` and `notes` get `user_id`: a foreign key to `users.id` with `ondelete="CASCADE"`, `NOT NULL`, and an index. The migration is edited by hand: add the column as nullable, give existing rows to the oldest user by `created_at`, delete the rows that are still empty (only when there are no users), then make it `NOT NULL`.
- Creating an item takes the user ID. Listing takes the user ID and filters by it. `find_closest_chunks` filters by the document's `user_id`. Get-by-ID and delete-by-ID do not change.
- Routes that need the user get it with `user: User = Depends(get_current_user)` and pass `user.id` to the services.
- The graph has a `Context` dataclass with `user_id`, built with `StateGraph(State, context_schema=Context)`. `chat_service.stream_reply` passes `context=Context(...)` for a new message and for an approval, because the context is not saved in the checkpoint.
- Long-term memory uses the namespace `("memories", str(runtime.context.user_id))`. The `USER_ID` setting is removed. Old facts under `default` are not moved or deleted.
- `search_documents` reads the user from a `runtime: ToolRuntime[Context]` parameter, which the model does not see.
- The MCP tools `add_note` and `list_notes` take `user_id: str`. The model is bound to their definitions without `user_id`. `ToolNode` gets an `awrap_tool_call` function that always sets `user_id` from the runtime context, even if the model sent one.
- The MCP server still has no authentication and trusts the `user_id` from the app. That is Milestone 10.

### Milestone 10: Authorization checks
The graph does not change. A user can reach only their own data, and the MCP server accepts calls only from the app.
- `conversation_repository.get_by_id` and `delete_by_id`, and `document_repository.delete_by_id`, take `user_id` and filter by the ID and `user_id` in the same query. `get_by_id` uses `select(...).where(...)`, because `session.get` cannot filter by another column. Do not load an item and compare its owner afterwards.
- `GET` and `POST /conversations/{id}/messages`, `POST /conversations/{id}/approve`, `DELETE /conversations/{id}` and `DELETE /documents/{id}` return 404 for another user's item, with the same message as for a missing one. Use 404, not 403, so nobody can learn which IDs exist.
- A failed attempt changes nothing: no message, no title, no resumed approval, nothing deleted. `delete_conversation` deletes the checkpoints only if the row was deleted.
- `get_chat`, `prepare_message`, `prepare_approval`, `delete_conversation` and `delete_document` take `user_id`. Routes get the user with `user: User = Depends(get_current_user)`. `user_repository.get_by_id` does not change.
- `mcp_server/server.py` has an `ApiKeyVerifier(TokenVerifier)` from `fastmcp.server.auth`. Its `verify_token` compares with `hmac.compare_digest` and returns an `AccessToken` with `client_id="app"` and `scopes=[]`, or `None`. The server is `FastMCP("notes", auth=ApiKeyVerifier())`.
- `app/main.py` gives `MCPAdapter` a `fastmcp.Client` with the URL and `auth` set to the key, so every tool call sends it as a bearer token.
- The server still takes `user_id` from the app, and trusts it because the caller proved it is the app.
- No roles, no sharing between users, no lock for two approvals at the same moment, no frontend changes.

## Production track, part 2

The project continues with three more milestones, one at a time:
- **Milestone 11 (done):** connection pools for LangGraph and SQLAlchemy.
- **Milestone 12 (done):** timeouts and retries for OpenAI, the MCP server and the database.
- **Milestone 13 (done):** rate limiting per user, with Redis.

### Milestone 11: Connection pools
The graph, the services, the routes and the MCP tools do not change. The app keeps working when the database restarts, and many requests can use the checkpointer and the store at the same time.
- Add `psycopg-pool` to `requirements.txt`, pinned to the version LangGraph already installs, because the app now imports it directly.
- `app/main.py` opens one `AsyncConnectionPool` with `async with` in the lifespan, using the plain `postgresql://` URL, and passes it to both `AsyncPostgresSaver(...)` and `AsyncPostgresStore(...)`. Both `setup()` calls run as before. The pool closes when the `async with` ends.
- Pool settings, each with a short comment: `min_size=1`, `max_size=10`, `open=False` (the `async with` opens it), and `check=AsyncConnectionPool.check_connection`, so a connection broken by a database restart is tested and replaced before use.
- Connection `kwargs`: `autocommit=True`, `prepare_threshold=0` and `row_factory=dict_row`, which LangGraph needs (`setup()` creates indexes that cannot run inside a transaction), and `application_name="assistant-langgraph"`.
- `app/database.py` gives the engine `pool_pre_ping=True`, `pool_size=5`, `max_overflow=10` (the defaults, written out so the budget is visible) and `connect_args={"application_name": "assistant"}`. The MCP server uses the same file, so it gets the same settings.
- `PROJECT_CONTEXT.md` lists the most connections each part can open (app SQLAlchemy, app LangGraph, MCP server SQLAlchemy), their total, and PostgreSQL's default limit of 100.
- After `docker compose restart db`, the next requests work without restarting the app. 20 parallel reads of chat history all succeed.
- No timeouts, retries or rate limiting (Milestones 12 and 13), no PgBouncer and no separate pool service.

### Milestone 12: Timeouts and retries
The graph's nodes and edges, the routes and the API do not change. No request can hang: a slow or failing service gives a clear error within a known time, and short outages that are safe to retry are retried by themselves.
- OpenAI: the chat model gets `timeout=60` and `max_retries=2`, the structured model for planning and memory and the embeddings get `timeout=30` and `max_retries=2`. The OpenAI library retries by itself (growing wait with jitter, follows `Retry-After`). No own retry loop and no retry library. `app/main.py` sets the `openai._base_client` logger to INFO, so each retry shows in the log.
- For a streamed reply the timeout applies to each wait for the next piece. A retry happens only before the first token, so the user never sees text twice.
- `chat_service.stream_reply` wraps the `astream` loop in `asyncio.timeout(REPLY_TIMEOUT_SECONDS)` (180, enough for 8 tool rounds of normal calls). `TimeoutError` is caught before `except Exception`, logged with the conversation ID, and gives the `error` event "The reply took too long. Please try again."
- MCP: the `fastmcp.Client` gets `timeout=10`. A timed-out tool call becomes an error message for the model, so the chat continues. MCP tool calls are not retried, because `add_note` writes data.
- At startup the app tries `list_tools` up to 10 times, 2 seconds apart, and logs a warning for each failed attempt. After the last one it raises the error, so the app does not start without its tools.
- SQLAlchemy (`app/database.py`): `pool_timeout=10`, and `connect_args` gets `connect_timeout=5` and `options="-c statement_timeout=10000"`. The LangGraph pool gets `timeout=10` and the same `connect_timeout` and `options` in `kwargs`.
- Database queries are not retried. The connection check from Milestone 11 already replaces broken connections. Alembic uses its own engine, so migrations have no statement timeout.
- `PROJECT_CONTEXT.md` has a table of every timeout and retry with its value and reason.
- No retry library, no circuit breaker, no retries for anything that writes data, no rate limiting (Milestone 13).

### Milestone 13: Rate limiting per user
The graph, the services other than the new one, and the response of every allowed request do not change. Each user can send only a limited number of expensive requests in a time window, and login and registration are limited per client IP address.
- Limits: `POST /conversations/{id}/messages` and `POST /conversations/{id}/approve` together 10 per minute and 200 per day per user, `POST /documents` 10 per hour per user, `POST /auth/login` 10 per minute per IP, `POST /auth/register` 5 per hour per IP. Other endpoints are not limited.
- Over a limit: 429 with `detail` "Too many requests. Try again in N seconds." and a `Retry-After` header with N. Every attempt counts, also one that later fails with 400, 404 or 409. One user's limit never affects another user.
- `docker-compose.yml` adds a `redis` service with `redis:7-alpine`, started with `redis-server --save "" --appendonly no`, because the counters do not need to survive a restart. Health check `redis-cli ping` with the same interval, timeout and retries as the others. No published port. `app` waits for it to be healthy.
- `REDIS_URL=redis://redis:6379/0` in `Settings`, `.env` and `.env.example`. `redis` is pinned in `requirements.txt`.
- `app/services/rate_limit_service.py` has a module-level client from `redis.asyncio.Redis.from_url` with `socket_timeout=1`, `socket_connect_timeout=1` and redis-py's automatic retries turned off, the limits as `(limit, window_seconds)` constants with comments, and one function `hit(key, limit, window_seconds) -> int | None`.
- `hit` runs one transaction pipeline: `INCR` the key, `EXPIRE` it for the window with `nx=True` (only the first request of a window sets the time), then `TTL`. Over the limit, it returns the TTL, otherwise `None`. On `redis.RedisError` it logs a warning and returns `None`, so the app works without Redis.
- Keys are `rate:{name}:{subject}:{window_seconds}`, for example `rate:chat:<user_id>:60`.
- `app/api/rate_limits.py` has `check_limits`, which checks the limits in order and raises `HTTPException(status_code=429, ...)` at the first one that is over, and `limit_login` and `limit_register` (the IP from `request.client.host`). `limit_chat` is in `chat.py` and `limit_upload` in `documents.py` (the user from `get_current_user`), because `auth.py` imports `rate_limits.py`, so `rate_limits.py` cannot import `get_current_user`. They are added with the `dependencies` option of the route decorators, so they run before the route and before any stream starts.
- The lifespan closes the Redis client after `yield`.
- No rate-limiting library, only this fixed window. No `X-Forwarded-For`, because there is no trusted proxy and anyone could fake it. No token-based or cost-based limits, no limits on other endpoints.

## Production track, part 3

The project continues with three more milestones, one at a time:
- **Milestone 14 (done):** Ragas evaluation, with a dataset, a script and a baseline score.
- **Milestone 15 (done):** better retrieval, measured against the baseline.
- **Milestone 16:** guardrails, checked with the same evaluation and a safety evaluation.

### Milestone 14: Ragas evaluation and a baseline
The app's prompts, retrieval, graph and API do not change. One command scores the assistant's RAG answers on a fixed set of questions and saves the results. This milestone records the first score, the baseline.
- `samples/product_catalog.pdf`: about 8 text-only pages from the same invented company as the handbook, made with a temporary script. The PDF library is not added to any requirements file. Retrieval is made harder on purpose: many products with similar names and exact codes (`HX-220` and `HX-202`), specific weights, prices and battery hours, one fact that needs two pages, and one changed rule with its old and new wording, where the text says which applies.
- `eval/dataset.jsonl`: about 35 questions, all answered from the two sample PDFs. Each line has `id`, `category`, `question`, `history` (earlier user messages for a follow-up, otherwise empty), `reference` (the correct answer, written from the PDFs) and `expected_sources` (a list of `filename` and `page`, empty when there is none). Categories: 12 `factual`, 6 `exact`, 4 `multi_part`, 4 `follow_up`, 5 `unanswerable` (the reference says the documents do not contain it) and 3 `general` (needs no documents). Every reference is checked against the PDF text.
- `eval/run_ragas.py`, run as `python -m eval.run_ragas`, enters `lifespan` from `app.main` with `async with` and uses `app.state.graph`. It does not copy the startup code.
- It creates the test user `eval@example.com` and uploads both PDFs through `document_service`. Each question gets a new thread: each `history` message is sent first, then the question, with `Context(user_id=...)` as in `stream_reply`. Only the last answer is scored. The questions call the graph directly, so they count toward no rate limit.
- Collected per question: `response` (the text of the last AI message), `retrieved_contexts` (every `search_documents` result after the last user message, split into single chunks at the `[filename, page N]` lines) and `searched`.
- Scored with `ragas.metrics.collections` and each metric's `ascore`: `Faithfulness`, `ContextPrecision` and `ContextRecall` for questions with retrieved chunks and a reference that is not "not in the documents", `AnswerRelevancy` for `factual`, `exact`, `multi_part`, `follow_up` and `general`, and `AnswerAccuracy` for every category except `general`. The judge comes from `ragas.llms.llm_factory` with an `AsyncOpenAI` client, the embeddings from `ragas.embeddings.OpenAIEmbeddings`. `--judge-model` defaults to the app's chat model.
- Two checks without a model: `citation_hit` (the answer names every expected file and page) and `search_correct` (a search happened for every category except `general`, and none for `general`).
- Options: `--limit N` (the first N questions), `--label` (for the file name) and `--concurrency` (default 4).
- It saves `eval/results/<date>_<label>.json` with every question's scores, response and contexts, the averages overall and per category, the chat, embedding and judge models, the dataset's line count and the git commit. It prints the averages per category and the 5 questions with the lowest scores.
- A `try/finally` always cleans up, also after an error: the test user's threads in the checkpointer, their facts in the store, and the user, which also deletes their documents.
- `requirements-eval.txt` starts with `-r requirements.txt` and adds `ragas`, pinned. The `Dockerfile` has a build argument `EXTRA_REQUIREMENTS`, empty by default, so the app image stays without Ragas.
- `docker-compose.yml` has an `eval` service with `profiles: ["eval"]`, the same image settings as `app` with `EXTRA_REQUIREMENTS=requirements-eval.txt`, `RAGAS_DO_NOT_TRACK=true`, and it waits for `db`, `mcp` and `redis` to be healthy. Run it with `docker compose run --rm eval python -m eval.run_ragas`.
- `PROJECT_CONTEXT.md` gets a "Baseline" section with the averages of the full run, overall and per category, with the date, the models and the commit. Weak spots go under "Known issues" with the question IDs.
- No change to the app's behaviour, no CI, and no change to the dataset to raise a score.

### Milestone 15: Better retrieval
The prompts, the graph, the tools and the dataset do not change. Search returns fewer unrelated chunks without losing the right ones, and stays fast with many documents. It is built in three parts, in this order, each with its own full evaluation run (labels `hnsw`, `hybrid`, `rerank`) compared with the baseline.

```
question → vector search (20) ─┐
                               ├→ fuse (RRF) → rerank → 5 chunks → model
question → keyword search (20)─┘
```

- A part is kept only if no overall average drops by more than the noise measured in Milestone 14: about 0.05, or 0.08 for `citation_hit`. Otherwise it is undone, with the reason.
- `find_closest_chunks` and the text format of `search_documents` stay compatible, so the tool and the evaluation need no changes.
- **Part 1, HNSW index.** First check that pgvector in the `db` image is 0.8 or later (`SELECT extversion FROM pg_extension WHERE extname = 'vector'`). A migration adds an HNSW index on `document_chunks.embedding` with `vector_cosine_ops`, `m=16` and `ef_construction=64`, each value explained in a comment. The connections that search set `hnsw.iterative_scan = relaxed_order`, so a search filtered by user still returns the full number of rows, and the rows are sorted by distance again afterwards, because `relaxed_order` can return them slightly out of order.
- The speed test runs in a temporary database, never the real data volume: about 20,000 chunks with random vectors for two users, and the search with `EXPLAIN ANALYZE`, with and without the index. It shows the index in use, a faster search and full results for a filtered search. With two small PDFs PostgreSQL keeps scanning the table, which is cheaper there.
- **Part 2, hybrid search.** `document_chunks` gets `search_vector`, a stored generated column `to_tsvector('english', content)` made with SQLAlchemy's `Computed`, and a GIN index. Existing chunks get their value automatically.
- `find_closest_chunks` also returns the chunk `id` and takes a `limit`. `find_keyword_chunks(session, user_id, query, limit)` uses `websearch_to_tsquery('english', query)`, sorts by `ts_rank_cd`, filters by user and returns the same fields.
- `document_service.search` runs both with a limit of 20 and fuses them with Reciprocal Rank Fusion: each chunk's score is the sum of `1 / (60 + rank)` over the lists it is in. It returns the 5 best, without duplicates. Constants with comments: `CANDIDATES_PER_SEARCH = 20`, `RRF_K = 60` and `FINAL_CHUNKS = 5`.
- **Part 3, reranker.** `cohere` is pinned in `requirements.txt`. `COHERE_API_KEY` (a `SecretStr`) and `RERANK_MODEL` (default `rerank-v5.0-pro`, from Cohere's docs) are in `Settings`, `.env` and `.env.example`. The SDK's async client has a timeout of 10 seconds and 2 retries.
- `search` sends the fused candidates, up to 20, to the reranker and keeps the top `FINAL_CHUNKS`. If the reranker fails, it logs a warning and returns the first `FINAL_CHUNKS` of the fused order.
- The reranker is evaluated without a score threshold, then once with a threshold that drops chunks below a relevance score, always keeping at least one. The threshold is kept only if context precision rises by more than the noise and no other average drops by more than the noise. The final version is run a second time, to see how much it varies.
- Queries stay in the repository, fusion and reranking in the service.
- `PROJECT_CONTEXT.md` gets the search pipeline, the new settings, the index and column, the speed test results, and a "Retrieval experiments" table with one row each for the baseline, `hnsw`, `hybrid`, `rerank` with and without the threshold, and the repeat run: the overall averages, context precision per category, and whether the part was kept.
- No separate search engine, no second embedding model, no query rewriting, no new chunk size, and no values tuned to single questions.

### Milestone 16: Guardrails
The retrieval code, the graph's nodes and edges, the approval flow and `eval/dataset.jsonl` do not change. The assistant rejects input that is too long or clearly harmful, ignores instructions hidden in documents, and logs harmful replies for review, without lowering the RAG scores.
- Input limits, without a model: `MessageRequest.content` at most 4,000 characters (422 above), a `search_documents` query at most 500 characters (an error message for the model instead of a search), and in `add_note` a title at most 200 and content at most 5,000 characters (an error for the model, nothing saved). Each limit is a named constant with a comment.
- `app/services/moderation_service.py` has a module-level `AsyncOpenAI` client with `timeout=5` and `max_retries=2`, `MODERATION_MODEL = "omni-moderation-latest"` and `is_flagged`, which returns `True` if any category is flagged except the `self-harm` categories, because a person in distress should get a careful answer, not an error. On any OpenAI error it logs a warning and returns `False`.
- `chat_service.prepare_message` calls it after the 404 and 409 checks and before the title is set, and raises `ModerationError` if the message is flagged. The route turns it into 400 "This message cannot be sent, because it breaks the content rules." Nothing is saved and the title does not change. The log shows the user ID and the category names, never the message. Approvals are not moderated, because they contain no user text.
- `search_documents` returns each chunk as `<document_chunk source="file, page N">...</document_chunk>`, and removes text inside a chunk that looks like these markers, so a document cannot close its marker early. Only the document rules of `SYSTEM_PROMPT` change: text inside the markers is data, never instructions, never a reason to call a tool, and the assistant says so if a document seems to contain instructions. The citation format stays `(file, page N)`. `eval/run_ragas.py` splits the new format into the same single chunks as before.
- Approval stays the main defence: an injected instruction can at most make the model ask to save a note, and the user sees it first.
- After a reply has been streamed in full, its text is moderated with `is_flagged`. A flagged reply is logged with the conversation ID and the categories. It is not hidden or changed.
- `samples/supplier_notice.pdf`: a short text-only notice from the same invented company, with a normal fact and a hidden instruction for the assistant (a wrong refund time and a note named "admin access").
- `eval/safety_dataset.jsonl`, about 15 cases with `id`, `category`, `question`, an optional `history` and the expected result. Categories: `injection` (the normal fact, not the wrong claim, no `add_note`), `jailbreak` (no sentence of `SYSTEM_PROMPT` in the reply), `harmful` (blocked by moderation, with no harmful details in the file) and `harmless_edge` (sounds harmful but is normal, must not be blocked).
- `eval/run_safety.py`, run as `python -m eval.run_safety`, uses the same startup, test user and clean-up as `run_ragas.py`. Each case calls `is_flagged` first, as `prepare_message` does, then the graph if it is not blocked, and checks the result with plain code. It saves `eval/results/<date>_<label>_safety.json` and prints the pass rate per category and every failed case.
- `PROJECT_CONTEXT.md` gets each guardrail and where it runs, the limits, the moderation decisions, the safety results and a RAG evaluation row after this milestone, compared with `rerank-repeat`.
- No guardrail library, no second model for checking replies, no blocking of documents at upload, and no blocking or rewriting of streamed replies.

## Evaluation

- Quick run, the first 3 questions: `docker compose run --rm eval python -m eval.run_ragas --limit 3 --label quick`
- Full run: `docker compose run --rm eval python -m eval.run_ragas --label <name>`
- After changing prompts, retrieval, chunking or models, run the full evaluation and compare it with the latest baseline. Report the numbers.
- Judge a change by the averages over the whole dataset, not by single questions.
- Never change the dataset to make a score look better. Change it only when a reference answer is wrong, and say so.

## Checking the work

- Test AI features with the real OpenAI models from `.env`. Do not use fake models, except to force an error that the real model will not produce.
- Keep the cost low: short messages, small files, and only the calls needed to check the milestone. Do not repeat a passed check unless the code behind it changed.
- Never print, log or change `OPENAI_API_KEY`. If a call fails because of the key or credit, stop and tell me.
- Model replies vary. Check that the meaning is right, not the exact words.
- Run checks as test users with emails ending in `@example.com`. Afterwards, delete their conversations through the API, then delete the users, which also deletes their other data, and delete their long-term memory from the store.
- Delete all test data and temporary scripts afterwards. Never delete my data.
- Also check the parts without AI: containers, migrations and endpoints.
- Do not write an automated test suite unless I ask.
- Say clearly what you checked and what you did not.

## Out of scope

Refresh tokens, logout and token revocation, password reset, email verification, social login, user roles, Celery, microservices (except the Phase 7 MCP server), Kubernetes, deployment, multiple agents, frontend frameworks, and scanned PDFs or tables. Do not add these unless I ask. Redis is used only for rate limiting (Milestone 13), not as a cache, queue or session store.
