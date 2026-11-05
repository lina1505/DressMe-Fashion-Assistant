"""Short-lived private analysis drafts, permitting user correction BEFORE saving."""
from __future__ import annotations
import json
import os
from datetime import datetime,timezone,timedelta
from pathlib import Path
from uuid import UUID,uuid4
from PIL import Image
from app.contracts.item import ItemAnalysis,ItemAttributes,PredictionEvidence
from app.core.p1_config import IMAGE_ROOT
from app.db.wardrobe_repository import serialize_image
from app.services.closet_validation import ensure_supported, ensure_upload_intent

DRAFT_TTL = timedelta(hours=2)


def _paths(user_id:UUID,draft_id:UUID) -> tuple[Path,Path]:
    root=(IMAGE_ROOT/'_drafts'/str(user_id)).resolve()
    if not root.is_relative_to(IMAGE_ROOT.resolve()):
        raise ValueError('Invalid draft path')
    return root / f'{draft_id}.json', root / f'{draft_id}.png'


def create_draft(user_id:UUID,image:Image.Image,analysis:ItemAnalysis,upload_intent:str|None=None)->dict:
    draft_id=uuid4()
    meta,imagefile=_paths(user_id,draft_id)
    meta.parent.mkdir(parents=True,exist_ok=True)
    expiry=datetime.now(timezone.utc)+DRAFT_TTL
    with imagefile.open('xb') as fh:
        fh.write(serialize_image(image))
    payload={'draft_id':str(draft_id),'user_id':str(user_id),'expires_at':expiry.isoformat(),
             'analysis':analysis.model_dump(mode='json'), 'upload_intent':upload_intent}
    try:
        with meta.open('x',encoding='utf-8') as fh:
            json.dump(payload,fh,ensure_ascii=False)
    except Exception:
        imagefile.unlink(missing_ok=True)
        raise
    return _public_preview(payload)


def _public_preview(payload:dict)->dict:
    data=payload['analysis'].copy()
    data.pop('embedding_vector',None)
    return {'draft_id':payload['draft_id'],'expires_at':payload['expires_at'],
            'analysis':data}


def _read(user_id:UUID,draft_id:UUID):
    meta,img=_paths(user_id,draft_id)
    if not meta.is_file() or not img.is_file():
        raise FileNotFoundError('Brouillon introuvable')
    payload=json.loads(meta.read_text(encoding='utf8'))
    if payload.get('user_id') != str(user_id) or payload.get('draft_id')!=str(draft_id):
        raise PermissionError('Brouillon non autorisé')
    expiry=datetime.fromisoformat(payload['expires_at'])
    if datetime.now(timezone.utc)>expiry:
        remove_draft(user_id,draft_id)
        raise FileNotFoundError('Brouillon expiré')
    return payload,img


def remove_draft(user_id:UUID,draft_id:UUID)->None:
    meta,img=_paths(user_id,draft_id)
    meta.unlink(missing_ok=True)
    img.unlink(missing_ok=True)


def confirm_draft(user_id:UUID,draft_id:UUID,overrides:dict,category_choice:str|None=None):
    from app.db.wardrobe_repository import save_item
    payload,imagefile=_read(user_id,draft_id)
    analysis=ItemAnalysis.model_validate(payload['analysis'])
    # Crop guidance remains in the UX, but no unverifiable user checkbox is required.
    ensure_supported(analysis)
    ensure_upload_intent(analysis,payload.get('upload_intent'))
    attr=analysis.attributes.model_dump()
    unknown=set(overrides)-set(attr)
    if unknown:
        raise ValueError(f'Attribut non reconnu : {sorted(unknown)}')
    attr.update(overrides)
    analysis.attributes=ItemAttributes.model_validate(attr)
    for key,value in overrides.items():
        analysis.prediction_metadata[f'attributes.{key}']=PredictionEvidence(
            source='user',status='user_confirmed',raw_value=str(value) if value is not None else None)
    if category_choice is not None:
        from app.services.category_review import apply_review_choice
        analysis = apply_review_choice(analysis,category_choice)
        ensure_supported(analysis)
        ensure_upload_intent(analysis,payload.get('upload_intent'))
    # Validate applicability on edited analysis (Pydantic assignment validation).
    analysis=ItemAnalysis.model_validate(analysis.model_dump())
    with Image.open(imagefile) as im:
        image=im.convert('RGB').copy()
    result=save_item(user_id,image,analysis)
    remove_draft(user_id,draft_id)
    return result
