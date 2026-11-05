"""Run after docker compose -f infra/compose.p1.yml up -d."""
from app.db.database import initialize_schema

if __name__ == '__main__':
    initialize_schema()
    print('P1 pgvector schema created/checked')
