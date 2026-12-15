from logging.config import fileConfig

from sqlalchemy import create_engine

from alembic import context
from app.config import settings
from app.models import Base

fileConfig(context.config.config_file_name)

# psycopg 3 works in sync and async mode with the same URL, so migrations can
# use a normal sync engine.
engine = create_engine(settings.sqlalchemy_url)


def include_name(name: str | None, type_: str, parent_names: dict) -> bool:
    # LangGraph creates and migrates these tables itself. Without this,
    # autogenerate would see that they are not in our models and drop them.
    if type_ == "table":
        return not name.startswith(("checkpoint", "store")) and name != "vector_migrations"
    return True


with engine.connect() as connection:
    context.configure(
        connection=connection, target_metadata=Base.metadata, include_name=include_name
    )
    with context.begin_transaction():
        context.run_migrations()
