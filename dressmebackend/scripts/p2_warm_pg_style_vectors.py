"""Populate the seven FashionSigLIP style reference vectors in PostgreSQL once.

From dressmebackend: python -m scripts.p2_warm_pg_style_vectors
Requires Docker PostgreSQL, P1 FashionSigLIP text tower and migration.
"""
from app.db.database import get_connection
from app.modules.personalization.style_vectors_pg import load_style_vectors


def main():
    with get_connection() as conn:
        vectors,revision,status=load_style_vectors(conn,None)
        if len(vectors)!=7:
            raise SystemExit(f'FAILED: reference vectors {status}; check model/P1 revision')
        print(f'OK: {len(vectors)} FashionSigLIP text vectors in PostgreSQL, revision={revision}, source={status}')

if __name__=='__main__':
    main()
