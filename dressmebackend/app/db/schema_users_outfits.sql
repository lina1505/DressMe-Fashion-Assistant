-- DressMe MVP: comptes + looks sauvegardés. Exécuter APRÈS schema_p1.sql.
-- Migration additive : aucune donnée Wardrobe existante supprimée.

CREATE TABLE IF NOT EXISTS users (
    user_id uuid PRIMARY KEY,
    display_name varchar(100) NOT NULL,
    email varchar(254) NOT NULL,
    password_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS users_email_lower_unique ON users (lower(email));

-- Une ligne n'existe que si le visiteur clique sur "Save the Look".
CREATE TABLE IF NOT EXISTS outfits (
    outfit_id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    name varchar(120) NOT NULL,
    source varchar(16) NOT NULL CHECK (source IN ('vto', 'dressme')),
    -- Image PNG privée copiée depuis le dernier rendu VTO lors de la sauvegarde.
    image_key text NOT NULL UNIQUE,
    vto_render_id uuid NOT NULL,
    is_favorite boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, vto_render_id)
);
CREATE INDEX IF NOT EXISTS outfits_user_created ON outfits(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS outfits_user_favorite ON outfits(user_id, is_favorite);

-- Relation N:N entre outfits et vêtements existants. Si une pièce est supprimée,
-- l'historique conserve son UUID d'origine, son slot et sa catégorie au moment du Save.
CREATE TABLE IF NOT EXISTS outfit_items (
    outfit_item_id uuid PRIMARY KEY,
    outfit_id uuid NOT NULL REFERENCES outfits(outfit_id) ON DELETE CASCADE,
    item_id uuid REFERENCES wardrobe_items(item_id) ON DELETE SET NULL,
    original_item_id uuid NOT NULL,
    slot varchar(32) NOT NULL CHECK (slot IN (
      'upper','lower','onepiece','shoes','bag','hat','glasses',
      'necklace','earrings','bracelet','ring','watch','scarf','belt'
    )),
    category_snapshot text NOT NULL,
    UNIQUE (outfit_id, slot),
    UNIQUE (outfit_id, original_item_id)
);
CREATE INDEX IF NOT EXISTS outfit_items_item ON outfit_items(item_id);

-- Chaque déclaration de port est une nouvelle ligne ; compteur calculé à la lecture.
CREATE TABLE IF NOT EXISTS outfit_wear_events (
    wear_id uuid PRIMARY KEY,
    outfit_id uuid NOT NULL REFERENCES outfits(outfit_id) ON DELETE CASCADE,
    worn_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS wear_events_outfit_date ON outfit_wear_events(outfit_id, worn_at DESC);
