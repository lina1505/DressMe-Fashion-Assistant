"""DressMe P1 unified inference contract. Exactly 4 selected models."""
from __future__ import annotations
from PIL import Image
from app.contracts.item import ItemAnalysis, ItemAttributes, PredictionEvidence, UploadKind
from app.core.taxonomy import clothing_category, accessory_family, sleeves_applicable, collar_applicable, slug
from app.modules.perception import model_adapters as models


def _evidence(source: str, raw: object, score: float | None = None, note: str | None = None, revision: str | None = None):
    return PredictionEvidence(source=source, model_revision=revision, raw_value=str(raw) if raw is not None else None,
        score=score, score_kind='uncalibrated_softmax' if score is not None else None,
        status='candidate', note=note)


def _auto(pred: dict, key: str):
    p = pred.get(key)
    return p if isinstance(p, dict) else {}


def _str(p: dict, key: str = 'label') -> str | None:
    v = p.get(key)
    return v.strip() if isinstance(v, str) and v.strip() else None


def _score(p: dict) -> float | None:
    value = p.get('confidence')
    return float(value) if isinstance(value, (int,float)) and 0 <= float(value) <= 1 else None


def analyze_item(image: Image.Image, upload_kind: UploadKind | str) -> ItemAnalysis:
    upload_kind = UploadKind(upload_kind)
    image = image.convert('RGB')
    attrs: dict = {}
    evidence: dict = {}
    reasons: list[str] = []
    if upload_kind == UploadKind.clothing:
        native = models.predict_moda(image)
        moda_rev = models.moda_revision()
        mc, cat = native['master_category']['label'], native['category']['label']
        category = clothing_category(cat)
        master_category = mc
        family = 'garment'
        subcategory = None
        evidence['master_category'] = _evidence('moda_crop', mc, native['master_category']['score'],revision=moda_rev)
        evidence['category'] = _evidence('moda_crop', cat, native['category']['score'],revision=moda_rev)
        if slug(mc) in {'accessories', 'footwear', 'headwear'}:
            category = 'unknown'
            reasons.append('MODA suggests a non-clothing family; try Shoes or Accessories')
        elif category == 'unknown' and slug(mc) in {'topwear','bottomwear','outerwear','dress','dresses','garment','apparel'}:
            # Display the native broad parent rather than making a supported
            # fashion item disappear. Never invent a more precise category.
            category = slug(mc)
            reasons.append('Only the broad MODA category is available; check the suggestion')
        for key in ('pattern', 'sleeve_length', 'collar_presence'):
            info = native[key]
            value = info.get('label')
            applicable = (key == 'pattern' or (sleeves_applicable(mc, category) if key == 'sleeve_length'
                         else collar_applicable(mc, category))) and category != 'unknown'
            app_score = info.get('applicability')
            # Keep the model's own applicability gating: sleeve labels must not
            # be attached to items on which sleeves make no sense.
            app_ok = app_score is not None and app_score >= info.get('app_threshold',0.5)
            score = info.get('score')
            if isinstance(value, str) and value.strip() and applicable and app_ok:
                attrs[key] = value.strip()
                evidence[f'attributes.{key}'] = _evidence('moda_crop',value,score,
                    note=f'model applicability={app_score:.4f}; value is an AI suggestion',revision=moda_rev)
        auto = models.predict_autocatalog(image)
        auto_rev = models.autocatalog_revision()
        season = _auto(auto, 'season')
        if _str(season):
            attrs['season'] = _str(season)
            evidence['attributes.season'] = _evidence('autocatalog_v2',season['label'],_score(season),
                                                       note='Estimation, jamais filtre météo strict',revision=auto_rev)
    else:
        auto = models.predict_autocatalog(image)
        auto_rev = models.autocatalog_revision()
        mc = _str(_auto(auto,'masterCategory'))
        sub = _str(_auto(auto,'subCategory'))
        article = _str(_auto(auto,'articleType'))
        family = accessory_family(mc,sub,article)
        master_category = mc
        subcategory = sub
        category = slug(article)
        # Preserve every precise native AutoCatalog articleType, independent
        # of its softmax score. No 0.60 confidence fallback to subCategory.
        # category is a stable slug; the original label remains in evidence.
        if category == 'unknown' and sub:
            category = slug(sub)
            reasons.append('Only a broad AutoCatalog subcategory is available; please check')
        if category == 'unknown' and mc and family != 'unknown':
            category = slug(mc)
            reasons.append('Only a broad AutoCatalog master category is available; please check')
        for key, rawkey in (('master_category','masterCategory'),('subcategory','subCategory'),('category','articleType')):
            record = _auto(auto,rawkey)
            if _str(record):
                alternatives = record.get('top_3') or []
                choices = [f"{c['label']} ({float(c['confidence']):.2f})" for c in alternatives
                           if isinstance(c, dict) and isinstance(c.get('label'), str)
                           and isinstance(c.get('confidence'), (float, int))]
                note = '; '.join(filter(None, [
                    'Native model consistency rules applied' if record.get('corrected') else '',
                    'Model candidates: ' + ', '.join(choices) if choices else '',
                    'Scores are not calibrated probabilities' if choices else '',
                ])) or None
                evidence[key] = _evidence('autocatalog_v2',_str(record),_score(record),
                    note=note,revision=auto_rev)
        if family == 'unknown':
            category = 'unknown'
            reasons.append('AutoCatalog incompatible avec le parcours Add Accessory')
        if category == 'unknown':
            reasons.append('Type précis non identifié')
    # Fashion Florence is OPTIONAL: never invent visual attributes if it fails.
    try:
        florence = models.predict_florence(image)
        tags = florence['tags']
        florence_rev = models.florence_revision()
        for key in ('primary_color', 'secondary_colors', 'style_tags'):
            val = tags.get(key)
            if (isinstance(val, str) and val) or (isinstance(val, list) and len(val)>0):
                attrs[key] = val
                evidence[f'attributes.{key}'] = _evidence('fashion_florence_v2',val,
                         note='Attribut visuel candidat; pas de score publié par valeur',revision=florence_rev)
        if florence['repaired']:
            reasons.append('JSON Fashion Florence réparé/partiellement récupéré : vérifier couleurs et styles')
        florence_cat = slug(tags.get('category'))
        if florence_cat != 'unknown' and family == 'garment' and category != 'unknown':
            # Broad Florence categories are not a reliable replacement for MODA.
            pass
    except Exception as exc:
        reasons.append(f'Fashion Florence indisponible ({type(exc).__name__}) : couleurs/styles à confirmer')

    # Embedding is mandatory. If it fails, caller does not persist an incomplete item.
    vector, revision = models.embed_image(image)
    return ItemAnalysis(
        upload_kind=upload_kind, family=family, category=category,
        master_category=master_category, subcategory=subcategory,
        attributes=ItemAttributes.model_validate(attrs), prediction_metadata=evidence,
        needs_review=bool(reasons), review_reasons=reasons,
        embedding_vector=vector, embedding_model_revision=revision,
        embedding_source_scope='full_image',
    )
