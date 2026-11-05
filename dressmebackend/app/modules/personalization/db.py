"""Schéma SQLite de P2 (users, wardrobe, feedback, purchases, budgets, cache de vecteurs).

Principes :
- SQLite = source de vérité applicative (document, section Stockage MVP) ;
- les EMBEDDINGS des vêtements ne sont PAS ici : ils viennent de P1 (.npy / ItemRepresentation).
  P2 ne stocke que l'usage (ports) ; c'est ce qui permet de remplacer la fausse garde-robe
  par celle de P1 sans changer les fonctions de P2 (merge A) ;
- feedback_item et feedback_outfit sont deux tables séparées (règle du document) ;
- le taste vector est un CACHE recalculable (user_vectors), invalidé si model_version change.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import settings

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id         TEXT PRIMARY KEY,
    quiz_json       TEXT,                 -- QuizAnswers sérialisé
    prior_vector    TEXT,                 -- JSON : prior du quiz (p)
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS wardrobe_items (
    user_id   TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    item_id   TEXT NOT NULL,
    wears     INTEGER NOT NULL DEFAULT 0 CHECK (wears >= 0),
    added_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, item_id)
);

CREATE TABLE IF NOT EXISTS feedback_item (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    item_id     TEXT NOT NULL,
    liked       INTEGER NOT NULL CHECK (liked IN (0, 1)),
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback_outfit (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    item_ids    TEXT NOT NULL,            -- JSON : liste d'item_id
    liked       INTEGER NOT NULL CHECK (liked IN (0, 1)),
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outfit_wears (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    item_ids    TEXT NOT NULL,            -- JSON : les pièces portées ensemble ce jour-là
    worn_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS purchases (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    title         TEXT NOT NULL,
    price_tnd     REAL NOT NULL CHECK (price_tnd > 0),
    item_id       TEXT,
    confirmed     INTEGER NOT NULL DEFAULT 0 CHECK (confirmed IN (0, 1)),
    purchased_on  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS budgets (
    user_id              TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    month                TEXT NOT NULL,    -- "YYYY-MM"
    monthly_budget_tnd   REAL NOT NULL CHECK (monthly_budget_tnd >= 0),
    PRIMARY KEY (user_id, month)
);

-- Cache du taste vector : recalculable à tout moment, invalidé par model_version.
CREATE TABLE IF NOT EXISTS user_vectors (
    user_id        TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    model_version  TEXT NOT NULL,
    wardrobe_size  INTEGER NOT NULL,
    prior_weight   REAL NOT NULL,
    taste_vector   TEXT NOT NULL,          -- JSON
    updated_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_wardrobe_user ON wardrobe_items(user_id);
CREATE INDEX IF NOT EXISTS idx_fb_item_user ON feedback_item(user_id);
CREATE INDEX IF NOT EXISTS idx_fb_outfit_user ON feedback_outfit(user_id);
CREATE INDEX IF NOT EXISTS idx_purchases_user ON purchases(user_id, purchased_on);
"""

EXPECTED_TABLES = {
    "users", "wardrobe_items", "feedback_item", "feedback_outfit",
    "purchases", "budgets", "user_vectors", "outfit_wears",
}


def connect(path: str | None = None) -> sqlite3.Connection:
    """Ouvre une connexion (":memory:" pour les tests). Clés étrangères activées."""
    target = path or settings.db_path
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Crée les tables si elles n'existent pas (idempotent)."""
    conn.executescript(SCHEMA)
    conn.commit()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """BEGIN / COMMIT, ROLLBACK si une exception survient."""
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
