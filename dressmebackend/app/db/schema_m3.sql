-- M3: user-isolated cached Siamese scores (no SQLite, no duplicated wardrobe).
CREATE TABLE IF NOT EXISTS m3_pair_compat_cache (
    user_id uuid NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    item_a uuid NOT NULL REFERENCES wardrobe_items(item_id) ON DELETE CASCADE,
    item_b uuid NOT NULL REFERENCES wardrobe_items(item_id) ON DELETE CASCADE,
    model_version text NOT NULL,
    calibrator_version text NOT NULL,
    vector_hash_a char(64) NOT NULL,
    vector_hash_b char(64) NOT NULL,
    logit double precision NOT NULL,
    probability double precision NOT NULL CHECK (probability BETWEEN 0 AND 1),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id,item_a,item_b,model_version,calibrator_version),
    CONSTRAINT m3_ordered_pair CHECK (item_a < item_b)
);
CREATE INDEX IF NOT EXISTS idx_m3_cache_user_item_b
    ON m3_pair_compat_cache(user_id,item_b);
