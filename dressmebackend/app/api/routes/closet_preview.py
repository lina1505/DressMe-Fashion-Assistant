"""Optional PRE-SAVE cutout for My Closet: crop -> P1 draft -> preview -> confirm.

Kind is the ONLY user decision (clothing/accessory); model infers exact category.
No item is persisted until /p1/drafts/{draft_id}/confirm succeeds.
"""
from __future__ import annotations
import logging
from uuid import UUID
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from app.api.routes.wardrobe import _dev_user, _load_upload
from app.core import p1_config as conf
from app.contracts.item import UploadKind
from app.modules.perception import drafts
from app.modules.perception.pipeline import analyze_item
from app.modules.segmentation.service import normalize_category, segment_image
from app.services.closet_validation import inspect_analysis, inspect_upload_intent

logger = logging.getLogger(__name__)
router = APIRouter(prefix='/p1/closet', tags=['DressMe Closet Preview'])


def _preview_cutout(user_id, draft_id, image, analysis):
    _, source = drafts._paths(user_id, draft_id)
    cutout = source.with_suffix('.display.png')
    category = normalize_category(analysis.category, analysis.family.value, analysis.master_category)
    if not conf.SEG_ENABLED or not category:
        return {'status': 'fallback', 'reason': 'segmentation_not_supported'}
    if analysis.family.value == 'footwear':
        # Shoes worn vs isolated cannot be reliably inferred; never run shoe rescue blindly.
        return {'status': 'fallback', 'reason': 'footwear_preview_original'}
    try:
        rendered, meta = segment_image(image, category, isolated_shoes=False)
        if rendered is None:
            return {'status': 'fallback', **meta}
        rendered.save(cutout, 'PNG', optimize=True)
        return {'status': 'cutout', **meta}
    except Exception:
        logger.exception('Preview segmentation failed for draft %s', draft_id)
        cutout.unlink(missing_ok=True)
        return {'status': 'fallback', 'reason': 'segmentation_unavailable'}


@router.post('/preview')
async def preview_upload(upload_kind: UploadKind = Query(...),
                         upload_intent: str | None = Query(default=None),
                         file: UploadFile = File(...),
                         user_id: UUID = Depends(_dev_user)):
    """Temporary draft; neither PostgreSQL nor user wardrobe are changed."""
    image = _load_upload(await file.read(conf.MAX_UPLOAD_BYTES + 1))
    try:
        analysis = await run_in_threadpool(analyze_item, image, upload_kind)
        guidance = inspect_analysis(analysis)
        if guidance['status'] == 'blocked':
            raise HTTPException(status_code=422, detail=guidance)
        intended = inspect_upload_intent(analysis, upload_intent)
        if intended['status'] == 'blocked':
            raise HTTPException(status_code=422, detail=intended)
        draft = await run_in_threadpool(drafts.create_draft, user_id, image, analysis, upload_intent)
    except (RuntimeError, ImportError, ValueError, FileNotFoundError) as exc:
        raise HTTPException(503, detail=f'Analyse indisponible : {exc}') from exc
    try:
        seg = await run_in_threadpool(_preview_cutout, user_id, UUID(draft['draft_id']), image, analysis)
    except Exception:
        logger.exception('Preview failed; keeping original')
        seg = {'status': 'fallback', 'reason': 'preview_failed'}
    return {**draft, 'segmentation': seg, 'guidance': guidance,
            'image_url': f"/p1/closet/drafts/{draft['draft_id']}/display-image"}


@router.get('/drafts/{draft_id}/display-image')
async def draft_display_image(draft_id: UUID, user_id: UUID = Depends(_dev_user)):
    try:
        _, original = await run_in_threadpool(drafts._read, user_id, draft_id)
    except FileNotFoundError:
        raise HTTPException(404, detail='Brouillon introuvable ou expiré') from None
    cutout = original.with_suffix('.display.png')
    return FileResponse(str(cutout if cutout.is_file() else original), media_type='image/png',
                        headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})
