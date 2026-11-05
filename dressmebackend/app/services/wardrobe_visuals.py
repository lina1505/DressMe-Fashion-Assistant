"""Optional, best-effort cutout storage next to the private wardrobe original."""
from __future__ import annotations
import logging
import os
from pathlib import Path
from uuid import UUID,uuid4
from PIL import Image
from app.db import wardrobe_repository as repo
from app.modules.segmentation.service import normalize_category,segment_image

log=logging.getLogger(__name__)


def display_path(original: Path) -> Path:
    return original.parent/'display.png'


def get_display(user_id:UUID,item_id:UUID):
    original = repo.get_image(user_id,item_id)
    if original is None:
        return None
    path, mime = original
    derived = display_path(path)
    return (derived,'image/png',True) if derived.is_file() else (path,mime,False)


def prepare_saved_item(user_id:UUID,item_id:UUID,*,isolated_shoes:bool=False)->dict:
    """Does not modify any P1 record or change existing embedding provenance."""
    item=repo.get_item(user_id,item_id)
    if item is None:
        return {'status':'item_not_found'}
    source=repo.get_image(user_id,item_id)
    if source is None:
        return {'status':'source_missing'}
    path,_=source
    category=normalize_category(item.category,item.family.value,item.master_category)
    out=display_path(path)
    if category is None:
        out.unlink(missing_ok=True)
        return {'status':'unsupported_category'}
    try:
        with Image.open(path) as src:
            result,meta=segment_image(src,category,isolated_shoes=isolated_shoes)
        if result is None:
            out.unlink(missing_ok=True)
            return {'category':category,**meta}
        temp=out.parent / ('.display-'+uuid4().hex+'.png')
        try:
            result.save(temp,'PNG',optimize=True)
            os.replace(temp,out)
        finally:
            temp.unlink(missing_ok=True)
        return {'category':category,**meta}
    except Exception:
        log.exception('Optional segmentation failed for item %s',item_id)
        out.unlink(missing_ok=True)
        return {'status':'segmentation_unavailable','category':category}
