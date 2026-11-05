-- DressMe P1 / prototype local: PostgreSQL + pgvector, stockage d'images sur disque prive.
-- Executer sur une base de test uniquement. Pas de DROP ni de modification de tables existantes.
-- Requires: pgvector extension installable in this PostgreSQL instance.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS wardrobe_items (
    item_id uuid PRIMARY KEY,
    user_id uuid NOT NULL,
    schema_version text NOT NULL DEFAULT '1.0' CHECK (schema_version = '1.0'),
    upload_kind text NOT NULL CHECK (upload_kind IN ('clothing', 'accessory')),
    family text NOT NULL CHECK (family IN ('garment','footwear','bag','jewelry','watch','accessory','unknown')),
    category text NOT NULL,
    master_category text,
    subcategory text,
    attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
    prediction_metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    needs_review boolean NOT NULL DEFAULT false,
    review_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    primary_image_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (jsonb_typeof(attributes) = 'object'),
    CHECK (jsonb_typeof(prediction_metadata) = 'object'),
    CHECK (jsonb_typeof(review_reasons) = 'array'),
    CHECK (family <> 'unknown' OR needs_review = true),
    CHECK (family = 'unknown' OR
          (upload_kind = 'clothing' AND family = 'garment') OR
          (upload_kind = 'accessory' AND family <> 'garment'))
);

CREATE INDEX IF NOT EXISTS idx_wardrobe_items_user ON wardrobe_items(user_id);

CREATE TABLE IF NOT EXISTS item_images (
    image_id uuid PRIMARY KEY,
    item_id uuid NOT NULL REFERENCES wardrobe_items(item_id) ON DELETE CASCADE,
    storage_key text NOT NULL UNIQUE,
    role text NOT NULL CHECK (role IN ('original','target_crop')),
    mime_type text NOT NULL CHECK (mime_type IN ('image/jpeg','image/png','image/webp')),
    sha256 char(64) NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    width integer NOT NULL CHECK (width > 0),
    height integer NOT NULL CHECK (height > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (item_id, image_id)
);

CREATE INDEX IF NOT EXISTS idx_item_images_item ON item_images(item_id);

CREATE TABLE IF NOT EXISTS item_embeddings (
    embedding_id uuid PRIMARY KEY,
    item_id uuid NOT NULL REFERENCES wardrobe_items(item_id) ON DELETE CASCADE,
    source_image_id uuid NOT NULL,
    model_id text NOT NULL CHECK (model_id = 'Marqo/marqo-fashionSigLIP'),
    model_revision text NOT NULL CHECK (length(model_revision) > 0),
    embedding vector(768) NOT NULL,
    normalized boolean NOT NULL DEFAULT true CHECK (normalized = true),
    source_scope text NOT NULL CHECK (source_scope IN ('full_image', 'target_crop')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (item_id, source_image_id, model_id, model_revision),
    FOREIGN KEY (item_id, source_image_id) REFERENCES item_images(item_id, image_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_item_embeddings_item ON item_embeddings(item_id);

-- IMPORTANT : pas d'index HNSW au premier stade (petites garde-robes, filtrage par user_id).
-- Requete de recherche par cosinus :
-- SELECT wi.item_id, ie.embedding <=> :query_vector::vector AS cosine_distance
-- FROM wardrobe_items wi
-- JOIN item_embeddings ie ON ie.item_id = wi.item_id
-- WHERE wi.user_id = :authenticated_user_id
--   AND ie.model_id = 'Marqo/marqo-fashionSigLIP'
--   AND ie.model_revision = :current_revision
-- ORDER BY ie.embedding <=> :query_vector::vector
-- LIMIT :k;
-- Authentification + autorisation effectuees cote API; ne pas reutiliser un user_id du formulaire.
-- Ne pas stocker les octets d'images dans PostgreSQL; seul storage_key est enregistre.
