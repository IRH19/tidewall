from alembic import context
from sqlalchemy import create_engine

# An empty address makes the driver read the standard PG* environment variables.
with create_engine("postgresql+psycopg://").connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
