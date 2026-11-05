"""SQL-backed item/images/embeddings repository. Every read is user-scoped."""
from __future__ import annotations
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4
import hashlib
import os
import numpy as np
from PIL import Image
from psycopg.rows import dict_row
from app.contracts.item import ItemAnalysis, ItemRepresentation, ImageReference, EmbeddingReference, ItemAttributes, PredictionEvidence
from app.core.p1_config import IMAGE_ROOT
from app.db.database import get_connection
from app.services.closet_validation import ensure_supported


def _private_path(key: str) -> Path:
    base = IMAGE_ROOT.resolve()
    path = (base / Path(key)).resolve()
    if not path.is_relative_to(base):
        raise ValueError('Chemin de stockage invalide')
    return path


def serialize_image(rgb: Image.Image) -> bytes:
    buff = BytesIO()
    rgb.save(buff, format='PNG', optimize=True)
    return buff.getvalue()


def _serialize_json(value):
    from psycopg.types.json import Jsonb
    return Jsonb(value)


def save_item(user_id: UUID, image: Image.Image, analysis: ItemAnalysis) -> ItemRepresentation:
    """Create private image first; SQL transaction all-or-nothing; cleanup on rollback."""
    ensure_supported(analysis)
    item_id, image_id, embedding_id = uuid4(), uuid4(), uuid4()
    key = f'users/{user_id}/items/{item_id}/{image_id}.png'
    target = _private_path(key)
    data = serialize_image(image)
    digest = hashlib.sha256(data).hexdigest()
    target.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive create; do not serve uploaded original with embedded EXIF metadata.
    with target.open('xb') as file:
        file.write(data)
    now = datetime.now(timezone.utc)
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute('''INSERT INTO wardrobe_items
                  (item_id,user_id,schema_version,upload_kind,family,category,master_category,subcategory,
                   attributes,prediction_metadata,needs_review,review_reasons,primary_image_id,created_at,updated_at)
                   VALUES (%s,%s,'1.0',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                  (item_id,user_id,analysis.upload_kind.value,analysis.family.value,analysis.category,
                   analysis.master_category,analysis.subcategory,
                   _serialize_json(analysis.attributes.model_dump()),
                   _serialize_json({k:v.model_dump() for k,v in analysis.prediction_metadata.items()}),
                   analysis.needs_review,_serialize_json(analysis.review_reasons),image_id,now,now))
                cur.execute('''INSERT INTO item_images
                    (image_id,item_id,storage_key,role,mime_type,sha256,width,height)
                    VALUES (%s,%s,%s,'original','image/png',%s,%s,%s)''',
                    (image_id,item_id,key,digest,image.width,image.height))
                cur.execute('''INSERT INTO item_embeddings
                    (embedding_id,item_id,source_image_id,model_id,model_revision,embedding,normalized,source_scope)
                    VALUES (%s,%s,%s,%s,%s,%s,true,'full_image')''',
                    (embedding_id,item_id,image_id,'Marqo/marqo-fashionSigLIP',
                     analysis.embedding_model_revision,np.asarray(analysis.embedding_vector,dtype=np.float32)))
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return get_item(user_id,item_id)


def _record_to_contract(row: dict, images: list[dict], embedding: dict) -> ItemRepresentation:
    return ItemRepresentation.model_validate({
        **{k: row[k] for k in ('item_id','user_id','schema_version','upload_kind','family','category',
                               'master_category','subcategory','attributes','prediction_metadata',
                               'needs_review','review_reasons','primary_image_id','created_at','updated_at')},
        'images': images,
        'embedding': {k:embedding[k] for k in ('embedding_id','source_image_id','model_id',
                                              'model_revision','dimension','normalized','source_scope')},
    })


def get_item(user_id: UUID,item_id: UUID) -> ItemRepresentation | None:
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('SELECT * FROM wardrobe_items WHERE user_id=%s AND item_id=%s',(user_id,item_id))
            item = cur.fetchone()
            if not item:
                return None
            cur.execute('SELECT image_id,storage_key,role,mime_type,sha256,width,height FROM item_images WHERE item_id=%s ORDER BY created_at',(item_id,))
            images = cur.fetchall()
            cur.execute('''SELECT embedding_id,source_image_id,model_id,model_revision,768 AS dimension,
                             normalized,source_scope FROM item_embeddings WHERE item_id=%s LIMIT 1''',(item_id,))
            embedding = cur.fetchone()
            if embedding is None:
                raise RuntimeError('Article sans embedding (état de base incohérent)')
    return _record_to_contract(item,images,embedding)


def list_items(user_id: UUID, limit: int = 50, offset: int = 0) -> list[ItemRepresentation]:
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('''SELECT item_id FROM wardrobe_items WHERE user_id=%s
                           ORDER BY created_at DESC LIMIT %s OFFSET %s''',(user_id,limit,offset))
            keys=[r['item_id'] for r in cur.fetchall()]
    return [item for id in keys if (item := get_item(user_id,id)) is not None]


def get_image(user_id: UUID, item_id: UUID, image_id: UUID | None = None) -> tuple[Path,str] | None:
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('''SELECT im.storage_key,im.mime_type FROM item_images im
                 JOIN wardrobe_items wi ON wi.item_id=im.item_id
                 WHERE wi.user_id=%s AND wi.item_id=%s AND im.image_id=COALESCE(%s,wi.primary_image_id)''',
                 (user_id,item_id,image_id))
            row=cur.fetchone()
    if not row:
        return None
    path=_private_path(row['storage_key'])
    return (path,row['mime_type']) if path.is_file() else None


def delete_item(user_id: UUID,item_id: UUID) -> bool:
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('''SELECT im.storage_key FROM item_images im JOIN wardrobe_items wi USING(item_id)
                           WHERE wi.user_id=%s AND wi.item_id=%s''',(user_id,item_id))
            keys=[r['storage_key'] for r in cur.fetchall()]
            cur.execute('DELETE FROM wardrobe_items WHERE user_id=%s AND item_id=%s RETURNING item_id',(user_id,item_id))
            deleted=cur.fetchone() is not None
    if deleted:
        for key in keys:
            try: _private_path(key).unlink(missing_ok=True)
            except OSError: pass # Filesystem cleanup can be retried; SQL deletion succeeded.
    return deleted


def update_attributes(user_id: UUID, item_id: UUID, overrides: dict) -> ItemRepresentation | None:
    """User corrections never change embeddings; attributes still validated by Pydantic."""
    item=get_item(user_id,item_id)
    if item is None:
        return None
    updated = item.attributes.model_dump()
    unknown = set(overrides)-set(updated)
    if unknown:
        raise ValueError(f'Champs non autorisés: {sorted(unknown)}')
    updated.update(overrides)
    attrs=ItemAttributes.model_validate(updated)
    evidence={k:v.model_dump() for k,v in item.prediction_metadata.items()}
    for key,value in overrides.items():
        evidence[f'attributes.{key}'] = PredictionEvidence(source='user',status='user_confirmed',
                                                           raw_value=str(value) if value is not None else None).model_dump()
    # Validate applicability BEFORE modifying database.
    ItemRepresentation.model_validate({**item.model_dump(), 'attributes':attrs,
                                       'prediction_metadata':evidence})
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute('''UPDATE wardrobe_items SET attributes=%s,prediction_metadata=%s,
                             updated_at=now() WHERE item_id=%s AND user_id=%s''',
                        (_serialize_json(attrs.model_dump()),_serialize_json(evidence),item_id,user_id))
    return get_item(user_id,item_id)


def update_category_choice(user_id:UUID,item_id:UUID,choice:str)->ItemRepresentation|None:
    """Scoped, controlled correction. No embedding/image recomputation."""
    from app.services.category_review import apply_review_choice
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM wardrobe_items WHERE item_id=%s AND user_id=%s FOR UPDATE",
                        (item_id,user_id))
            row=cur.fetchone()
            if row is None:
                return None
            # Only the original prediction metadata is needed for the choice gate.
            from app.contracts.item import ItemCore
            original=ItemCore.model_validate({key:row[key] for key in
                ('upload_kind','family','category','master_category','subcategory','attributes',
                 'prediction_metadata','needs_review','review_reasons')})
            updated=apply_review_choice(original,choice)
            ensure_supported(updated)
            cur.execute("UPDATE wardrobe_items SET category=%s,family=%s, subcategory=%s, prediction_metadata=%s, needs_review=%s, review_reasons=%s, updated_at=now() WHERE item_id=%s AND user_id=%s",
                 (updated.category,updated.family.value,updated.subcategory,
                  _serialize_json({k:v.model_dump() for k,v in updated.prediction_metadata.items()}),
                  updated.needs_review,_serialize_json(updated.review_reasons),item_id,user_id))
    return get_item(user_id,item_id)


def _search(user_id: UUID, vector: list[float], revision: str, limit: int, exclude: UUID | None = None):
    if len(vector)!=768:
        raise ValueError('Vector dimension incorrecte')
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('''SELECT wi.item_id, 1.0 - (ie.embedding <=> %s) AS cosine_similarity
                  FROM wardrobe_items wi JOIN item_embeddings ie ON ie.item_id=wi.item_id
                  WHERE wi.user_id=%s AND ie.model_id='Marqo/marqo-fashionSigLIP'
                    AND ie.model_revision=%s AND (%s::uuid IS NULL OR wi.item_id<>%s::uuid)
                  ORDER BY ie.embedding <=> %s LIMIT %s''',
                (np.asarray(vector,dtype=np.float32), user_id,revision,exclude,exclude,
                 np.asarray(vector,dtype=np.float32),limit))
            return [{'item_id':str(r['item_id']),'cosine_similarity':float(r['cosine_similarity'])} for r in cur.fetchall()]


def search_vector(user_id:UUID, vector:list[float], revision:str,limit:int=10,exclude:UUID|None=None):
    return _search(user_id,vector,revision,limit,exclude)


def get_stored_vector(user_id: UUID,item_id: UUID) -> tuple[list[float],str] | None:
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('''SELECT ie.embedding,ie.model_revision FROM item_embeddings ie
                    JOIN wardrobe_items wi USING(item_id)
                    WHERE wi.user_id=%s AND wi.item_id=%s LIMIT 1''',(user_id,item_id))
            row=cur.fetchone()
    if not row:
        return None
    return row['embedding'].tolist(),row['model_revision']
