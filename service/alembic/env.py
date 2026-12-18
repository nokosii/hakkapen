"""V2 migrations; reads only HAKKAGPT_V2_DATABASE_URL, never settings files or .env."""

import os

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.engine import make_url

url = make_url(os.environ["HAKKAGPT_V2_DATABASE_URL"])
if url.get_backend_name() != "postgresql" or not url.database:
    raise ValueError("HAKKAGPT_V2_DATABASE_URL must name a PostgreSQL database")
# Async runtime URLs and plain libpq URLs both migrate through psycopg.
url = url.set(drivername="postgresql+psycopg")
options = {"version_table": "hakkagpt_v2_alembic_version"}

if context.is_offline_mode():
    context.configure(url=url, literal_binds=True, **options)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, **options)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
