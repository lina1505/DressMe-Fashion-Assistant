"""Run once after `python -m scripts.init_p1_db`. Idempotent PostgreSQL migration."""
from pathlib import Path
from app.db.database import get_connection


def main():
    sql = (Path(__file__).resolve().parents[1] / "app/db/schema_m3.sql").read_text(encoding="utf8")
    with get_connection() as conn:
        conn.execute(sql)
    print("M3 PostgreSQL pair cache created/checked (no SQLite)")


if __name__ == "__main__":
    main()
