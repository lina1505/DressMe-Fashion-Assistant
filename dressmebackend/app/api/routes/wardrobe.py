"""P1 private wardrobe API. Auth in this standalone lab is localhost-only opt-in."""
from __future__ import annotations
from io import BytesIO
from uuid import UUID
from PIL import Image, ImageOps, UnidentifiedImageError
from fastapi import APIRouter, Depends, File, HTTPException, Header, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from app.contracts.item import ItemRepresentation, ItemAttributes, UploadKind
from app.core import p1_config as conf
from app.db import wardrobe_repository as repo
from app.modules.perception.pipeline import analyze_item
from app.modules.perception import model_adapters as models
from app.modules.perception import drafts
from app.services import wardrobe_visuals
from app.services.closet_validation import ClosetValidationError, ensure_supported
from app.services.category_review import review_choices
import logging
log = logging.getLogger(__name__)


def _optional_display(user_id: UUID, item_id: UUID, isolated_shoes: bool=False):
    if not conf.SEG_ENABLED:
        return {"status":"disabled"}
    try:
        return wardrobe_visuals.prepare_saved_item(user_id,item_id,isolated_shoes=isolated_shoes)
    except Exception:
        log.exception('Display cutout failed; wardrobe item was saved')
        return {"status":"segmentation_unavailable"}

router = APIRouter(prefix='/p1', tags=['DressMe P1'])


# Alias conservé pour ne pas changer toutes les routes Wardrobe/VTO existantes.
# La session signée est prioritaire. Le header de développement reste autorisé
# uniquement si P1_DEV_AUTH=1 ET la requête provient de localhost.
from app.core.auth_session import require_user as _dev_user


def _load_upload(data: bytes) -> Image.Image:
    if len(data) > conf.MAX_UPLOAD_BYTES:
        raise HTTPException(413, detail='Image > 12 Mo')
    if not data:
        raise HTTPException(400, detail='Image vide')
    try:
        with Image.open(BytesIO(data)) as source:
            if source.format not in ('PNG','JPEG','WEBP'):
                raise HTTPException(415, detail='JPEG, PNG ou WebP requis')
            if source.width * source.height > conf.MAX_IMAGE_PIXELS:
                raise HTTPException(413, detail='Résolution trop élevée')
            img = ImageOps.exif_transpose(source)
            if img.mode in ('RGBA','LA') or ('transparency' in img.info):
                rgba = img.convert('RGBA')
                canvas = Image.new('RGBA',rgba.size,(255,255,255,255))
                result = Image.alpha_composite(canvas,rgba).convert('RGB')
                clean = Image.new('RGB', result.size)
                clean.paste(result)
                return clean
            result = img.convert('RGB')
            clean = Image.new('RGB', result.size)
            clean.paste(result)
            return clean
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(415, detail=f'Image illisible: {type(exc).__name__}')


@router.post('/analyze')
async def analyze_preview(request: Request, upload_kind: UploadKind=Query(...),
                          file: UploadFile=File(...), user_id:UUID=Depends(_dev_user)):
    """Inference without persisting a wardrobe item. Preview + draft token."""
    image=_load_upload(await file.read(conf.MAX_UPLOAD_BYTES+1))
    try:
        analysis=await run_in_threadpool(analyze_item,image,upload_kind)
        await run_in_threadpool(ensure_supported, analysis)
        return await run_in_threadpool(drafts.create_draft,user_id,image,analysis)
    except ClosetValidationError as exc:
        raise HTTPException(422, detail=exc.guidance) from exc
    except (RuntimeError,ImportError,FileNotFoundError,ValueError) as exc:
        raise HTTPException(503,detail=f'P1 analyse indisponible : {type(exc).__name__}: {exc}')


class ConfirmDraft(BaseModel):
    attributes: dict = Field(default_factory=dict)
    category_choice: str | None = None
    use_original: bool = False


@router.post('/drafts/{draft_id}/confirm',response_model=ItemRepresentation,status_code=201)
async def confirm_preview(draft_id:UUID,body:ConfirmDraft,user_id:UUID=Depends(_dev_user)):
    try:
        item = await run_in_threadpool(drafts.confirm_draft,user_id,draft_id,body.attributes,body.category_choice)
        if not body.use_original:
            await run_in_threadpool(_optional_display,user_id,item.item_id)
        return item
    except FileNotFoundError:
        raise HTTPException(404,detail='Brouillon introuvable ou expiré')
    except ClosetValidationError as exc:
        raise HTTPException(422, detail=exc.guidance) from exc
    except (ValueError,ValidationError) as exc:
        raise HTTPException(422,detail=str(exc))


@router.delete('/drafts/{draft_id}',status_code=204)
async def cancel_preview(draft_id:UUID,user_id:UUID=Depends(_dev_user)):
    await run_in_threadpool(drafts.remove_draft,user_id,draft_id)


@router.post('/items',response_model=ItemRepresentation,status_code=201)
async def upload_item(request: Request, upload_kind: UploadKind = Query(...),
                      file: UploadFile = File(...), isolated_shoes: bool = Query(False),
                      user_id: UUID = Depends(_dev_user)):
    data = await file.read(conf.MAX_UPLOAD_BYTES+1)
    image = _load_upload(data)
    try:
        analysis=await run_in_threadpool(analyze_item,image,upload_kind)
        await run_in_threadpool(ensure_supported, analysis)
        item = await run_in_threadpool(repo.save_item,user_id,image,analysis)
        await run_in_threadpool(_optional_display,user_id,item.item_id,isolated_shoes)
        return item
    except ClosetValidationError as exc:
        raise HTTPException(422, detail=exc.guidance) from exc
    except (RuntimeError,ImportError,FileNotFoundError,ValueError) as exc:
        # Logs should contain full exception in a production observability layer.
        raise HTTPException(503, detail=f'P1 indisponible : {type(exc).__name__}: {exc}')


@router.get('/items',response_model=list[ItemRepresentation])
async def list_user_items(user_id: UUID=Depends(_dev_user),limit: int=Query(50,ge=1,le=100),
                          offset: int=Query(0,ge=0)):
    return await run_in_threadpool(repo.list_items,user_id,limit,offset)


@router.get('/items/{item_id}',response_model=ItemRepresentation)
async def read_item(item_id: UUID,user_id: UUID=Depends(_dev_user)):
    result=await run_in_threadpool(repo.get_item,user_id,item_id)
    if result is None:
        raise HTTPException(404,detail='Article introuvable')
    return result


@router.get('/items/{item_id}/image')
async def view_image(item_id: UUID,user_id: UUID=Depends(_dev_user)):
    img=await run_in_threadpool(repo.get_image,user_id,item_id)
    if img is None:
        raise HTTPException(404,detail='Image introuvable')
    path,mime=img
    return FileResponse(str(path),media_type=mime,headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})


@router.get('/items/{item_id}/display-image')
async def view_display_image(item_id:UUID,user_id:UUID=Depends(_dev_user)):
    """RGBA cutout when prepared, otherwise the same original as /image."""
    image=await run_in_threadpool(wardrobe_visuals.get_display,user_id,item_id)
    if image is None:
        raise HTTPException(404,detail='Image introuvable')
    path,mime,_=image
    return FileResponse(str(path),media_type=mime,
        headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})


@router.post('/items/{item_id}/prepare-display')
async def prepare_display(item_id:UUID,isolated_shoes:bool=Query(False),
                          user_id:UUID=Depends(_dev_user)):
    """Manual re-run, including explicit isolated-sneaker rescue opt-in."""
    if await run_in_threadpool(repo.get_item,user_id,item_id) is None:
        raise HTTPException(404,detail='Article introuvable')
    return await run_in_threadpool(_optional_display,user_id,item_id,isolated_shoes)


class CategoryChoiceRequest(BaseModel):
    category_choice: str = Field(min_length=1, max_length=128)


@router.patch('/items/{item_id}/category-choice',response_model=ItemRepresentation)
async def change_category_choice(item_id:UUID,body:CategoryChoiceRequest,user_id:UUID=Depends(_dev_user)):
    """User selects ONLY among a very-close set of native model predictions."""
    try:
        result=await run_in_threadpool(repo.update_category_choice,user_id,item_id,body.category_choice)
    except (ValueError,ValidationError) as exc:
        raise HTTPException(422,detail=str(exc)) from exc
    if result is None:
        raise HTTPException(404,detail='Article introuvable')
    # A change of category may change which visual segmentation is appropriate.
    # Invalidate old display, but do not auto-compute a potentially wrong mask.
    old_image=await run_in_threadpool(repo.get_image,user_id,item_id)
    if old_image:
        wardrobe_visuals.display_path(old_image[0]).unlink(missing_ok=True)
    return result


@router.post('/items/{item_id}/use-original')
async def prefer_original_photo(item_id:UUID,user_id:UUID=Depends(_dev_user)):
    source=await run_in_threadpool(repo.get_image,user_id,item_id)
    if source is None:
        raise HTTPException(404,detail='Original image not found')
    await run_in_threadpool(wardrobe_visuals.display_path(source[0]).unlink,missing_ok=True)
    return {'status':'original','message':'Original photo selected'}


@router.delete('/items/{item_id}',status_code=204)
async def remove_item(item_id: UUID,user_id: UUID=Depends(_dev_user)):
    previous=await run_in_threadpool(repo.get_image,user_id,item_id)
    deleted=await run_in_threadpool(repo.delete_item,user_id,item_id)
    if deleted and previous:
        try:
            wardrobe_visuals.display_path(previous[0]).unlink(missing_ok=True)
        except OSError:
            log.warning('Unable to remove derived display image for %s',item_id)
    if not deleted:
        raise HTTPException(404,detail='Article introuvable')


class AttributePatch(BaseModel):
    # Patch only supplied keys; no free-form metadata, embeddings never changed.
    primary_color: str | None = None
    secondary_colors: list[str] | None = None
    style_tags: list[str] | None = None
    pattern: str | None = None
    sleeve_length: str | None = None
    collar_presence: str | None = None
    season: str | None = None


@router.patch('/items/{item_id}/attributes',response_model=ItemRepresentation)
async def correct_attributes(item_id:UUID,body:AttributePatch,user_id:UUID=Depends(_dev_user)):
    overrides=body.model_dump(exclude_unset=True)
    if not overrides:
        raise HTTPException(400,detail='Aucune correction fournie')
    try:
        result=await run_in_threadpool(repo.update_attributes,user_id,item_id,overrides)
    except (ValidationError,ValueError) as exc:
        raise HTTPException(422,detail=str(exc))
    if result is None:
        raise HTTPException(404,detail='Article introuvable')
    return result


class SearchRequest(BaseModel):
    text: str = Field(min_length=1,max_length=500)
    top_k: int = Field(default=10,ge=1,le=50)


@router.post('/search/text')
async def search_text(body:SearchRequest,user_id:UUID=Depends(_dev_user)):
    try:
        vec, revision = await run_in_threadpool(models.embed_text,body.text)
    except (RuntimeError,ValueError) as exc:
        raise HTTPException(503,detail=str(exc))
    return await run_in_threadpool(repo.search_vector,user_id,vec,revision,body.top_k)


@router.post('/search/image')
async def search_image(file: UploadFile=File(...),top_k:int=Query(10,ge=1,le=50),
                       user_id: UUID=Depends(_dev_user)):
    image=_load_upload(await file.read(conf.MAX_UPLOAD_BYTES+1))
    vec,revision=await run_in_threadpool(models.embed_image,image)
    return await run_in_threadpool(repo.search_vector,user_id,vec,revision,top_k)


@router.get('/items/{item_id}/similar')
async def similar_items(item_id:UUID,user_id:UUID=Depends(_dev_user),top_k:int=Query(10,ge=1,le=50)):
    row=await run_in_threadpool(repo.get_stored_vector,user_id,item_id)
    if row is None:
        raise HTTPException(404,detail='Article introuvable')
    vec,revision=row
    return await run_in_threadpool(repo.search_vector,user_id,vec,revision,top_k,item_id)
