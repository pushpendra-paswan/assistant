# Project Context

## Current status

- Phase 1 (backend foundation) is complete. Last milestone: Milestone 1.
- Works now: create, list and delete conversations, stored in PostgreSQL.
- There is no AI and no frontend yet.

## How to run

```bash
cp .env.example .env          # first time only
docker compose up --build     # database, migrations, then the API on port 8000
docker compose down           # stop and keep the data
docker compose down -v        # stop and delete the data
```

Interactive API docs: http://localhost:8000/docs

After changing `app/models.py`, with the containers running:

```bash
docker compose exec app alembic revision --autogenerate -m "describe the change"
docker compose exec app alembic upgrade head
docker compose exec app alembic check
```

## Files

| File | What it does |
|---|---|
| `app/main.py` | Creates the FastAPI app and registers the router |
| `app/config.py` | `Settings` class, reads `.env` and builds the SQLAlchemy URL |
| `app/database.py` | Async engine, `SessionLocal` and the `get_session` dependency |
| `app/models.py` | SQLAlchemy tables |
| `app/schemas.py` | Pydantic response models |
| `app/api/conversations.py` | Conversation routes, turns "not found" into a 404 |
| `app/services/conversation_service.py` | Conversation logic, commits transactions |
| `app/repositories/conversation_repository.py` | Conversation queries |
| `alembic.ini` | Alembic paths and log output |
| `alembic/env.py` | Connects Alembic to `Settings` and the models |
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

## API

| Endpoint | Result |
|---|---|
| `POST /conversations` | 201 and the new conversation, titled "New chat" |
| `GET /conversations` | 200 and all conversations, newest first |
| `DELETE /conversations/{id}` | 204, 404 if it does not exist, 422 if the ID is not a UUID |

A conversation is `id`, `title` and `created_at`.

## Graph

Not built yet.

## Decisions

- **Plain database URL in `.env`:** `config.py` builds the SQLAlchemy one, because LangGraph will need the plain one.
- **`expire_on_commit=False`:** otherwise reading an object after a commit fails with an async session.
- **Sync Alembic:** psycopg 3 uses the same URL for sync and async, so migrations need no async code.
- **No Alembic offline mode:** migrations always run against the real database, so `env.py` leaves out that branch.
- **Delete is one query:** the affected row count tells the service whether the conversation existed, so no lookup is needed first.
- **Database port not published:** only the app needs it. Use `docker compose exec db psql -U postgres -d assistant` to look inside.
- **API only on `127.0.0.1`:** there is no login, so other machines on the network cannot reach it.
- **Container runs as user 1000:** files it creates in the mounted folder belong to the normal Linux user, not root.
- **Health check uses `-h localhost`:** Postgres runs a temporary socket-only server on first start, which must not count as ready.

## Known issues

- None.
