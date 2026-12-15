from logging.config import fileConfig

from sqlalchemy import create_engine

from alembic import context
from app.config import settings
from app.models import Base

fileConfig(context.config.config_file_name)

# psycopg 3 works in sync and async mode with the same URL, so migrations can
# use a normal sync engine.
engine = create_engine(settings.sqlalchemy_url)

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
