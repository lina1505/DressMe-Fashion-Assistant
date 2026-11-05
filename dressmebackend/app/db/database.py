"""PostgreSQL connection; vector adapter installed per connection."""
from __future__ import annotations
from contextlib import contextmanager
from app.core.p1_config import DATABASE_URL


@contextmanager
def get_connection():
    import psycopg
    from pgvector.psycopg import register_vector
    with psycopg.connect(DATABASE_URL, connect_timeout=10) as conn:
        register_vector(conn)
        yield conn


def initialize_schema() -> None:
    from pathlib import Path
    from psycopg import connect
    sql = (Path(__file__).resolve().parent / 'schema_p1.sql').read_text(encoding='utf8')
    with connect(DATABASE_URL, connect_timeout=10) as conn:
        conn.execute(sql)
        extra = (Path(__file__).resolve().parent / 'schema_users_outfits.sql').read_text(encoding='utf8')
        conn.execute(extra)
        personalize = (Path(__file__).resolve().parent / 'schema_personalization.sql').read_text(encoding='utf8')
        conn.execute(personalize)
