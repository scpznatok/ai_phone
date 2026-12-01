from alembic import context
from sqlalchemy import URL, create_engine

from app.config import Settings

settings = Settings()
settings.data.mkdir(parents=True, exist_ok=True)
engine = create_engine(URL.create("sqlite", database=str(settings.data / "game.sqlite3")))
with engine.connect() as connection:
    context.configure(connection=connection, transactional_ddl=True)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
