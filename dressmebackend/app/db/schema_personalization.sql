-- DressMe personalization v1. Idempotent and additive. Run AFTER schema_users_outfits.sql.
-- Uses EXISTING users, wardrobe_items, outfits, outfit_items, outfit_wear_events.
-- Never recreates outfits or wear history. No SQLite and no per-item likes.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS user_style_quizzes (
  user_id uuid PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
  quiz_version text NOT NULL,
  answers jsonb NOT NULL CHECK (jsonb_typeof(answers)='object'),
  revision integer NOT NULL DEFAULT 1 CHECK(revision>=1),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS user_style_quiz_revisions (
  revision_id uuid PRIMARY KEY,
  user_id uuid NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  revision integer NOT NULL,
  quiz_version text NOT NULL,
  answers jsonb NOT NULL CHECK (jsonb_typeof(answers)='object'),
  submitted_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(user_id, revision)
);
CREATE INDEX IF NOT EXISTS quiz_revisions_by_user ON user_style_quiz_revisions(user_id, submitted_at DESC);

CREATE TABLE IF NOT EXISTS user_monthly_budgets (
  user_id uuid NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  month date NOT NULL CHECK (EXTRACT(day FROM month)=1),
  amount_tnd numeric(12,3) NOT NULL CHECK (amount_tnd>=0),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(user_id, month)
);

CREATE TABLE IF NOT EXISTS user_purchases (
  purchase_id uuid PRIMARY KEY,
  user_id uuid NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  title varchar(160) NOT NULL CHECK (length(trim(title))>0),
  price_tnd numeric(12,3) NOT NULL CHECK(price_tnd>0),
  wardrobe_item_id uuid REFERENCES wardrobe_items(item_id) ON DELETE SET NULL,
  purchased_on date NOT NULL DEFAULT current_date,
  confirmed boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS purchases_user_date ON user_purchases(user_id, purchased_on DESC);
CREATE INDEX IF NOT EXISTS purchases_user_confirmed ON user_purchases(user_id, confirmed, purchased_on);

-- One table for the seven text-tower style vectors. Stored in PostgreSQL pgvector,
-- not generated JSON files. Model revisions must match item_embeddings.
CREATE TABLE IF NOT EXISTS style_reference_vectors (
  model_id text NOT NULL,
  model_revision text NOT NULL,
  style_key text NOT NULL,
  embedding vector(768) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(model_id, model_revision, style_key)
);

-- Date of the MOST RECENT favorite toggle. Does not duplicate the boolean.
ALTER TABLE outfits ADD COLUMN IF NOT EXISTS favorited_at timestamptz;
UPDATE outfits SET favorited_at=created_at WHERE is_favorite=true AND favorited_at IS NULL;
CREATE INDEX IF NOT EXISTS outfits_user_favorited_at ON outfits(user_id, favorited_at DESC) WHERE is_favorite;

-- P2 integration v2: preserve manual budget edits when a user retakes the quiz.
-- Existing rows are conservatively considered manually edited; no data is overwritten.
ALTER TABLE user_monthly_budgets
    ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'edited'
    CHECK (source IN ('quiz','edited'));
