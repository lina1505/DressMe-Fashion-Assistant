"""Outfits volontairement sauvegardés : stockage privé, composition, favoris et ports."""
from __future__ import annotations
import shutil
from pathlib import Path
from uuid import UUID, uuid4

from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from fastapi import HTTPException

from app.core.p1_config import IMAGE_ROOT
from app.db.database import get_connection
from app.db import wardrobe_repository as wardrobe
from app.services import vto_sessions


def _image_path(image_key: str) -> Path:
    root = IMAGE_ROOT.resolve()
    path = (root / image_key).resolve()
    if not path.is_relative_to(root):
        raise HTTPException(500, 'Chemin image invalide')
    return path


def _composition(state: dict, user_id: UUID) -> list[dict]:
    """Reconstituer les items effectivement visibles dans le DERNIER rendu.

    /core recommence de la photo d'origine et efface les accessoires précédents.
    /accessories retient uniquement le préfixe d'étapes réellement appliqué.
    """
    selected: dict[str, UUID] = {}
    core = state.get('core') or {}
    for slot in ('upper', 'lower', 'onepiece'):
        if core.get(slot):
            selected[slot] = UUID(core[slot])
    for step in state.get('steps', []):
        if step.get('stage') == 'accessory':
            selected[step['kind']] = UUID(step['item_id'])

    if not selected:
        raise HTTPException(422, detail='Aucun vêtement ou accessoire dans ce rendu VTO')
    if len(set(selected.values())) != len(selected):
        raise HTTPException(422, detail='Un même article apparaît dans plusieurs slots')

    parts = []
    for slot, item_id in selected.items():
        item = wardrobe.get_item(user_id, item_id)
        if item is None:
            raise HTTPException(422, detail=f'Article {item_id} absent de votre garde-robe')
        parts.append({'item_id': item_id, 'slot': slot, 'category_snapshot': item.category})
    return parts


def _details(conn, user_id: UUID, outfit_id: UUID):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute('''SELECT o.outfit_id,o.user_id,o.name,o.source,o.is_favorite,o.created_at,
                             (SELECT COUNT(*) FROM outfit_wear_events w WHERE w.outfit_id=o.outfit_id) AS wear_count
                       FROM outfits o WHERE o.user_id=%s AND o.outfit_id=%s''', (user_id, outfit_id))
        outfit = cur.fetchone()
        if not outfit:
            return None
        cur.execute('''SELECT original_item_id AS item_id, item_id AS wardrobe_item_id,
                              slot, category_snapshot FROM outfit_items
                       WHERE outfit_id=%s ORDER BY outfit_item_id''', (outfit_id,))
        outfit['items'] = cur.fetchall()
        outfit['image_url'] = f'/p1/outfits/{outfit_id}/image'
        return outfit


def create_saved_look(user_id: UUID, sid: UUID, name: str, source: str):
    """Appelé UNIQUEMENT par 'Save the Look', jamais lors de /render_core.

    Verrouille la session pendant la copie pour assurer composition + rendu cohérents.
    SQL est transactionnel; si l'INSERT échoue, l'image copiée est effacée.
    """
    outfit_id = uuid4()
    key = f'outfits/{user_id}/{outfit_id}/image.png'
    target = _image_path(key)
    with vto_sessions._lock(sid):
        try:
            state = vto_sessions.load(user_id, sid)
        except vto_sessions.SessionNotFound as exc:
            raise HTTPException(404, detail=str(exc)) from exc
        steps = state.get('steps') or []
        if not steps:
            raise HTTPException(422, detail='Génère un look VTO avant de le sauvegarder')
        render_id = UUID(steps[-1]['image_id'])
        parts = _composition(state, user_id)
        source_image = vto_sessions.last_image(user_id, sid, state)
        if not source_image.is_file():
            raise HTTPException(404, detail='Image de résultat VTO introuvable')
        target.parent.mkdir(parents=True, exist_ok=False)
        committed = False
        try:
            shutil.copyfile(source_image, target)
            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute('''INSERT INTO outfits (outfit_id,user_id,name,source,image_key,vto_render_id)
                                   VALUES (%s,%s,%s,%s,%s,%s)''',
                                (outfit_id,user_id,name,source,key,render_id))
                    for part in parts:
                        cur.execute('''INSERT INTO outfit_items
                                       (outfit_item_id,outfit_id,item_id,original_item_id,slot,category_snapshot)
                                       VALUES (%s,%s,%s,%s,%s,%s)''',
                                    (uuid4(),outfit_id,part['item_id'],part['item_id'],
                                     part['slot'],part['category_snapshot']))
                result = _details(conn,user_id,outfit_id)
            committed = True
            return result
        except UniqueViolation:
            raise HTTPException(409, detail='Ce rendu VTO est déjà sauvegardé') from None
        finally:
            # Rollback SQL et nettoyage de l'image en cas d'échec.
            if not committed:
                target.unlink(missing_ok=True)
                try: target.parent.rmdir()
                except OSError: pass


def get_saved(user_id: UUID, outfit_id: UUID):
    with get_connection() as conn:
        return _details(conn,user_id,outfit_id)


def list_saved(user_id: UUID, limit: int, offset: int, favorite_only: bool):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('''SELECT outfit_id FROM outfits
                           WHERE user_id=%s AND (%s=false OR is_favorite=true)
                           ORDER BY created_at DESC, outfit_id DESC LIMIT %s OFFSET %s''',
                        (user_id,favorite_only,limit,offset))
            ids = [row['outfit_id'] for row in cur.fetchall()]
        return [_details(conn,user_id,outfit_id) for outfit_id in ids]


def get_saved_image(user_id: UUID, outfit_id: UUID) -> Path | None:
    with get_connection() as conn:
        row = conn.execute('SELECT image_key FROM outfits WHERE user_id=%s AND outfit_id=%s',
                           (user_id,outfit_id)).fetchone()
    if row is None:
        return None
    path = _image_path(row[0])
    return path if path.is_file() else None


def set_favorite(user_id: UUID, outfit_id: UUID, favorite: bool):
    # Favoris uniquement sur les outfits, jamais sur les vêtements.
    with get_connection() as conn:
        row = conn.execute('''UPDATE outfits
              SET is_favorite=%s,
                  favorited_at=CASE WHEN %s THEN now() ELSE NULL END
              WHERE user_id=%s AND outfit_id=%s RETURNING outfit_id''',
              (favorite, favorite, user_id, outfit_id)).fetchone()
    return get_saved(user_id, outfit_id) if row else None


def record_wear(user_id: UUID, outfit_id: UUID):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('SELECT 1 FROM outfits WHERE user_id=%s AND outfit_id=%s', (user_id,outfit_id))
            if not cur.fetchone():
                return None
            cur.execute('''INSERT INTO outfit_wear_events(wear_id,outfit_id)
                           VALUES (%s,%s) RETURNING wear_id, outfit_id, worn_at''', (uuid4(),outfit_id))
            return cur.fetchone()


def list_wears(user_id: UUID, outfit_id: UUID):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('SELECT 1 FROM outfits WHERE user_id=%s AND outfit_id=%s', (user_id,outfit_id))
            if cur.fetchone() is None:
                return None
            cur.execute('''SELECT w.wear_id,w.outfit_id,w.worn_at FROM outfit_wear_events w
                           WHERE w.outfit_id=%s ORDER BY w.worn_at DESC''', (outfit_id,))
            return cur.fetchall()


def delete_wear(user_id: UUID, outfit_id: UUID, wear_id: UUID) -> bool:
    with get_connection() as conn:
        row = conn.execute('''DELETE FROM outfit_wear_events WHERE wear_id=%s AND outfit_id=%s
                              AND EXISTS(SELECT 1 FROM outfits WHERE outfit_id=%s AND user_id=%s)
                              RETURNING wear_id''', (wear_id,outfit_id,outfit_id,user_id)).fetchone()
    return row is not None


def delete_saved(user_id: UUID, outfit_id: UUID) -> bool:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute('DELETE FROM outfits WHERE outfit_id=%s AND user_id=%s RETURNING image_key',
                        (outfit_id,user_id))
            deleted = cur.fetchone()
    if not deleted:
        return False
    image = _image_path(deleted[0])
    image.unlink(missing_ok=True)
    try: image.parent.rmdir()
    except OSError: pass
    return True
