"""Very-ambiguous native AutoCatalog choices, never arbitrary category editing.

Scores are uncalibrated. A small gap is a UX heuristic, NOT a probability
of correctness. The selected label must come from the model's native top-3.
"""
from __future__ import annotations
import re
from app.core.taxonomy import slug
from app.contracts.item import PredictionEvidence

_CHOICES_RE = re.compile(r'(?P<label>[^,();]+?)\s*\((?P<score>(?:0(?:\.\d+)?|1(?:\.0+)?))\)')
_GENERIC = {'unknown', 'none', 'accessories', 'accessory', 'apparel', 'footwear',
            'headwear', 'jewelry', 'jewellery', 'other', 'unclassified'}
_JEWELRY = {'bracelet','bracelets','bangle','bangles','ring','rings','earring',
            'earrings','necklace','necklaces','pendant','pendants','chain','chains',
            'brooch','brooches'}
_BELTS = {'belt','belts'}
_HATS = {'hat','hats','cap','caps','beanie','beanies','headwear','fedora',
         'beret','sun_hat','bucket_hat'}
_BAGS = {'bag','bags','handbag','handbags','backpack','backpacks','tote_bag',
         'wallet','wallets','purse','purses','clutch','clutches'}
_SHOES = {'shoe','shoes','sneakers','sneaker','boots','boot','sandals','loafers','clogs'}
_GLASSES = {'glasses','sunglasses','eyeglasses','spectacles'}
_WATCHES = {'watch','watches','wrist_watch','smart_watch'}


def model_choices(metadata: dict) -> list[dict]:
    rec = (metadata or {}).get('category')
    note = rec.get('note') if isinstance(rec,dict) else getattr(rec,'note',None)
    if not isinstance(note,str) or 'Model candidates:' not in note:
        return []
    text = note.split('Model candidates:',1)[1].split(';',1)[0]
    options=[]; seen=set()
    for match in _CHOICES_RE.finditer(text):
        label = match.group('label').strip()
        ident = slug(label)
        if ident in _GENERIC or ident in seen:
            continue
        seen.add(ident)
        options.append({'label': label, 'category': ident, 'score': float(match.group('score'))})
    return sorted(options,key=lambda row:-row['score'])[:3]


def very_ambiguous_choices(metadata: dict) -> list[dict]:
    options=model_choices(metadata)
    if len(options)<2:
        return []
    top=options[0]['score']
    # Deliberately strict: only a near-tie without a dominant prediction.
    if top > .55 or top-options[1]['score'] > .04:
        return []
    if len(options)>=3 and top-options[2]['score'] <= .07:
        return options
    # Accept a two-way near tie, but don't display an irrelevant third guess.
    return options[:2] if top-options[1]['score'] <= .025 else []


def review_choices(analysis) -> list[dict]:
    metadata=getattr(analysis,'prediction_metadata',None) or {}
    return very_ambiguous_choices(metadata)


def selected_family(analysis, category:str) -> str:
    current = getattr(analysis.family,'value',analysis.family)
    c=slug(category)
    kind=getattr(analysis.upload_kind,'value',analysis.upload_kind)
    if kind=='clothing':
        return 'garment'
    if c in _SHOES: return 'footwear'
    if c in _JEWELRY: return 'jewelry'
    if c in _BAGS: return 'bag'
    if c in _WATCHES: return 'watch'
    if c in _BELTS or c in _HATS or c in _GLASSES or c in {'scarf','scarves','glove','gloves','hair_clips'}: return 'accessory'
    return current  # not invented: preserve the parent predicted by the model


def apply_review_choice(analysis, chosen:str):
    options=review_choices(analysis)
    matches=[v for v in options if v['category']==slug(chosen)]
    if not matches:
        raise ValueError('Category choice is not one of this item’s very-close model predictions')
    selection=matches[0]
    payload=analysis.model_dump(mode='python')
    former=getattr(analysis.family,'value',analysis.family)
    family=selected_family(analysis,selection['category'])
    payload['category']=selection['category']
    payload['family']=family
    if family != former:
        # Preserve native original subcategory in prediction_metadata, rather
        # than show a misleading Jewelry subcategory for a corrected belt.
        payload['subcategory']=None
    old=analysis.prediction_metadata.get('category')
    # Keep the entire original evidence (raw type, model revision and score)
    # when a user corrects a prediction, for traceability.
    if 'category_model_original' not in payload['prediction_metadata'] and old is not None:
        payload['prediction_metadata']['category_model_original']=old.model_dump()
    payload['prediction_metadata']['category']=PredictionEvidence(
        source='user',status='user_confirmed',raw_value=selection['label'],
        note=(getattr(old,'note',None) or '')+'; Selected from close AutoCatalog candidates',
    ).model_dump()
    payload['needs_review']=True
    reasons=list(payload.get('review_reasons') or [])
    if 'AI category selected by user among close candidates' not in reasons:
        reasons.append('AI category selected by user among close candidates')
    payload['review_reasons']=reasons
    return analysis.__class__.model_validate(payload)
