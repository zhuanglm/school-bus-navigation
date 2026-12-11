import os

from alembic import context

from backend.db import make_engine
from backend.db.schema import metadata

config = context.config


def url():
    value = config.attributes.get('url') or os.environ.get('SCHOOL_NAV_DATABASE_URL')
    if not value:
        raise SystemExit('SCHOOL_NAV_DATABASE_URL is not set')
    return value


def run():
    connection = config.attributes.get('connection')
    if connection is not None:
        context.configure(connection=connection, target_metadata=metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = make_engine(url())
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    raise SystemExit('offline migrations are not supported')
run()
