"""Production adaptation of test_segformer_b2_v2.py and test_dressme_shoe_rescue.py.

This is DISPLAY ONLY. Predictions, embeddings and FLUX references use the original.
Model remains cached in-process. No GPU and no trained weights checked into Git.
"""
from __future__ import annotations

import os
import threading
from functools import lru_cache

import cv2
import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageOps

MODEL_ID = 'sayeed99/segformer-b2-fashion'
CORE_CLASSES = {
    'top': {1, 2, 3, 4, 5, 6, 10}, 'shirt': {1, 2}, 'sweater': {3},
    'cardigan': {4}, 'jacket': {5, 10}, 'vest': {6},
    'bottom': {7, 8, 9}, 'pants': {7}, 'shorts': {8}, 'skirt': {9},
    'dress': {11}, 'jumpsuit': {12}, 'shoe': {24}, 'bag': {25},
    'belt': {20}, 'glasses': {14}, 'hat': {15}, 'scarf': {26}, 'watch': {19},
}
PART_CLASSES = {
    'top': {28, 29, 30, 31, 32, 33, 34, 35, 36},
    'shirt': {29, 32, 33, 34, 36}, 'sweater': {29, 32, 34},
    'cardigan': {29, 30, 32, 33, 34, 36},
    'jacket': {28, 29, 30, 31, 32, 33, 34, 35, 36},
    'vest': {29, 30, 33, 34}, 'bottom': {33, 35, 36},
    'pants': {33, 35, 36}, 'shorts': {33, 35, 36}, 'skirt': {33, 35, 36},
    'dress': {29, 32, 33, 34, 35, 36, 37, 39, 40, 41, 42, 44, 45},
    'jumpsuit': {29, 32, 33, 34, 35, 36}, 'shoe': {35, 42},
    'bag': {35, 36},
}
_LOCK = threading.Lock()


def normalize_category(category: str, family: str, master_category: str | None = None) -> str | None:
    """Explicit conservative mapping from P1 Wardrobe to SegFormer benchmark slots."""
    from app.core.taxonomy import slug
    cat, master = slug(category), slug(master_category)
    if family == 'footwear':
        return 'shoe'
    if family == 'bag':
        return 'bag'
    if family == 'watch':
        return 'watch'
    if family == 'jewelry':
        return None  # No faithful jewelry-class mask for ring/necklace/earrings.
    aliases = {
        'tshirt': 'shirt', 't_shirt': 'shirt', 'blouse': 'shirt',
        'sweatshirt': 'top', 'hoodie': 'top', 'pullover': 'sweater',
        'coat': 'jacket', 'blazer': 'jacket',
        'jeans': 'pants', 'trousers': 'pants', 'trouser': 'pants',
        'dresses': 'dress', 'overalls': 'jumpsuit', 'romper': 'jumpsuit',
        'sneakers': 'shoe', 'casual_shoes': 'shoe', 'sports_shoes': 'shoe',
        'handbag': 'bag', 'handbags': 'bag', 'backpack': 'bag', 'tote_bag': 'bag',
        'cap': 'hat', 'caps': 'hat', 'hats': 'hat', 'beanie': 'hat', 'beanies': 'hat', 'headwear': 'hat', 'sunglasses': 'glasses', 'muffler': 'scarf',
    }
    c = aliases.get(cat, cat)
    if c in CORE_CLASSES:
        return c
    if family == 'garment' and master in ('topwear', 'outerwear'):
        return 'top'
    if family == 'garment' and master == 'bottomwear':
        return 'bottom'
    return None


def selective_parts(pred: np.ndarray, core_ids: set[int], part_ids: set[int], proximity_px: int | None = None):
    """Copied behavior from the selected V3 experiment (no blind union)."""
    core = np.isin(pred, list(core_ids))
    parts = np.isin(pred, list(part_ids)) if part_ids else np.zeros_like(core)
    h, w = core.shape
    px = max(3, min(12, round(min(h, w) * .018))) if proximity_px is None else max(0, proximity_px)
    stats = {'anchor_pixels': int(core.sum()), 'part_pixels': int(parts.sum()),
             'proximity_pixels': px, 'kept_part_components': [], 'rejected_part_components': 0}
    if not core.any():
        stats['warning'] = 'No target anchor class predicted'
        return core, stats
    if not parts.any():
        return core, stats
    zone = cv2.dilate(core.astype('uint8'), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*px+1, 2*px+1))) > 0 if px else core
    result = core.copy()
    for class_id in sorted(part_ids):
        binary = (pred == class_id).astype('uint8')
        if not binary.any():
            continue
        n, comp, cc_stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
        for label in range(1, n):
            part = comp == label
            size = int(cc_stats[label, cv2.CC_STAT_AREA])
            if size >= 3 and np.any(part & zone):
                result |= part
                stats['kept_part_components'].append({'class_id': class_id, 'pixels': size})
            else:
                stats['rejected_part_components'] += 1
    stats['selected_part_pixels'] = int((result & ~core).sum())
    return result, stats


def remove_tiny_islands(mask: np.ndarray, min_area: int = 6):
    if min_area <= 1 or not mask.any():
        return mask.copy(), 0
    n, comp, areas, _ = cv2.connectedComponentsWithStats(mask.astype('uint8'), connectivity=8)
    clean, removed = np.zeros(mask.shape, dtype=bool), 0
    for i in range(1, n):
        if int(areas[i, cv2.CC_STAT_AREA]) >= min_area:
            clean |= comp == i
        else:
            removed += int(areas[i, cv2.CC_STAT_AREA])
    return clean, removed


def confidence_edge_alpha(hard_mask: np.ndarray, conf: np.ndarray, band_px: int = 2, gaussian_sigma: float = .9):
    base = hard_mask.astype('uint8')
    if not base.any():
        return np.zeros(base.shape, dtype='uint8')
    radius = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*max(1,band_px)+1, 2*max(1,band_px)+1))
    inner = cv2.erode(base, radius) > 0
    outer = cv2.dilate(base, radius) > 0
    edge = outer & ~inner
    smooth = cv2.GaussianBlur(base.astype('float32'), (0,0), gaussian_sigma)
    conf = np.clip(conf.astype('float32'), 0, 1)
    mixed = np.clip(.8*smooth + .2*np.clip((conf-.12)/.76, 0, 1), 0, 1)
    alpha = np.zeros(base.shape, 'float32')
    alpha[inner] = 1.0
    alpha[edge] = mixed[edge]
    return np.round(alpha*255).astype('uint8')


def attach_neighbor_components(pred: np.ndarray, added_ids: tuple[int,...] = (2,32),
                               near_px: int = 7, min_area: int = 7,
                               initial_mask: np.ndarray | None = None):
    """Shoe-rescue experiment: only adjacent class-2/32 components, not worn shoes."""
    out = (pred == 24) if initial_mask is None else ((pred == 24) | initial_mask.astype(bool))
    info = []
    if not out.any():
        return out, info
    pending = []
    for cls in added_ids:
        binary = np.uint8(pred == cls)
        n, groups, stats, _ = cv2.connectedComponentsWithStats(binary, 8)
        for k in range(1, n):
            area = int(stats[k, cv2.CC_STAT_AREA])
            if area >= min_area:
                pending.append((cls, area, groups == k))
    r = max(0,int(near_px))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*r+1,2*r+1)) if r else None
    while pending:
        zone = (cv2.dilate(out.astype('uint8'), kernel)>0) if kernel is not None else out
        accepted = [i for i,(_,_,m) in enumerate(pending) if (m & zone).any()]
        if not accepted:
            break
        for j in reversed(accepted):
            cls,area,comp = pending.pop(j)
            out |= comp
            info.append({'class_id':cls,'pixels':area})
    return out, info


def shoe_edge_alpha(binary: np.ndarray):
    b = binary.astype('uint8')
    blurred = cv2.GaussianBlur(b.astype('float32'),(0,0),.65)
    inner = cv2.erode(b,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(3,3)))!=0
    blurred[inner] = 1.0
    return np.round(np.clip(blurred,0,1)*255).astype('uint8')


@lru_cache(maxsize=1)
def _model():
    from transformers import AutoImageProcessor, SegformerForSemanticSegmentation
    revision = os.environ.get('P1_SEG_REVISION', '').strip() or None
    kw = {'revision': revision} if revision else {}
    processor = AutoImageProcessor.from_pretrained(MODEL_ID, **kw)
    model = SegformerForSemanticSegmentation.from_pretrained(MODEL_ID, use_safetensors=True, **kw).eval().to('cpu')
    names = {int(k):str(v) for k,v in model.config.id2label.items()}
    if len(names)!=47 or names.get(4)!='cardigan' or names.get(11)!='dress':
        raise RuntimeError('SegFormer taxonomy mismatch: checkpoint revision unexpected')
    return processor, model


def segment_image(image: Image.Image, category: str, *, isolated_shoes: bool = False):
    """Return (RGBA cutout, details) or (None, reason); heuristic quality only."""
    if category not in CORE_CLASSES:
        return None, {'status':'unsupported_category'}
    if category == 'shoe' and not isolated_shoes:
        return None, {'status':'fallback_worn_or_unknown_shoes'}
    original = ImageOps.exif_transpose(image).convert('RGB')
    # Bounding spatial tensor memory is essential on a CPU machine: do not
    # interpolate 47-channel logits to a 30-Mpixel original image.
    work = original.copy()
    max_edge = max(512, min(1536, int(os.environ.get('P1_SEG_MAX_EDGE', '1024'))))
    if max(work.size) > max_edge:
        work.thumbnail((max_edge,max_edge), Image.Resampling.LANCZOS)
    with _LOCK:
        processor, model = _model()
        inputs = processor(images=work,return_tensors='pt')
        with torch.inference_mode():
            logits = F.interpolate(model(**inputs).logits,size=(work.height,work.width),mode='bilinear',align_corners=False)
            pred = logits.argmax(dim=1)[0].cpu().numpy().astype('uint8')
            core_ids = CORE_CLASSES[category]
            parts = PART_CLASSES.get(category,set())
            mask,stats = selective_parts(pred,core_ids,parts)
            clean,removed = remove_tiny_islands(mask,6)
            selected_parts = {k['class_id'] for k in stats.get('kept_part_components',[])}
            valid = sorted(core_ids|selected_parts)
            numerator = torch.logsumexp(logits[:,valid,:,:],dim=1)
            confidence = torch.exp(numerator-torch.logsumexp(logits,dim=1))[0].cpu().numpy().astype('float32')
            alpha = confidence_edge_alpha(clean,confidence,band_px=2)
            rescue = []
            if category == 'shoe' and isolated_shoes:
                recovered,rescue = attach_neighbor_components(pred,(2,32),7,initial_mask=alpha>127)
                # The shoe experiment is unvalidated: fail closed if a rescue
                # unexpectedly swallows large additional background regions.
                added = int((recovered & ~(alpha>127)).sum())
                if added > .35*pred.size or int((pred==24).sum()) < .002*pred.size:
                    return None, {'status':'shoe_rescue_quality_fallback','added_pixels':added}
                alpha = shoe_edge_alpha(recovered)
            del logits
    covered = float((alpha>127).mean())
    if covered < .004 or covered > .94 or not np.isin(pred,list(CORE_CLASSES[category])).any():
        return None, {'status':'mask_quality_fallback','coverage':covered}
    if alpha.shape != (original.height,original.width):
        alpha = np.array(Image.fromarray(alpha,'L').resize(original.size,Image.Resampling.BILINEAR))
    result=original.convert('RGBA')
    result.putalpha(Image.fromarray(alpha,'L'))
    return result, {'status':'cutout','method':'V3 SoftEdge'+(' + isolated shoe rescue' if rescue else ''),
                    'coverage':round(covered,4),'tiny_pixels_removed':removed,'shoe_rescue_components':rescue,
                    'processing_size':list(work.size)}
