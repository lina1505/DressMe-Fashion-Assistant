"""Conservative policy for the *validated* DressMe Closet upload workflows.

This validates model output and upload route consistency. It DOES NOT detect the
number of items in a photograph; no validated multi-item detector is available.
"""
from __future__ import annotations

from app.core.taxonomy import slug


# No manual allow-list of exact articleType values: the trained models have
# their own vocabularies. These are ONLY generic placeholders with no meaning.
PLACEHOLDERS = {'unknown', 'none', 'null', 'n_a', 'not_applicable', 'unclassified', ''}
NON_CLOTHING_MASTERS = {'footwear', 'accessories', 'accessory', 'headwear'}
CLOTHING_MASTERS = {'apparel', 'clothing', 'garment', 'topwear', 'bottomwear',
                    'outerwear', 'dress', 'dresses', 'onepiece', 'one_piece'}
KNOWN_GARMENT_LABELS = {'shirt','shirts','top','tops','tshirt','blouse',
                        'sweater','cardigan','dress','dresses','pants','jeans',
                        'shorts','skirt','hoodie','jacket','coat','blazer',
                        'jumpsuit','suit'}


class ClosetValidationError(ValueError):
    def __init__(self, guidance: dict):
        super().__init__(guidance['message'])
        self.guidance = guidance


def inspect_analysis(analysis) -> dict:
    """Accept informative model labels without a numeric confidence cutoff.

    Block only an *incompatible broad upload path* or a truly unknown family.
    A recognized broad parent is allowed with a visible review notice.
    """
    kind = getattr(analysis.upload_kind, 'value', analysis.upload_kind)
    family = getattr(analysis.family, 'value', analysis.family)
    category = slug(analysis.category)
    master = slug(analysis.master_category)
    sub = slug(getattr(analysis, 'subcategory', None))
    if kind == 'clothing':
        if master in NON_CLOTHING_MASTERS:
            target = 'shoes' if master == 'footwear' else 'accessory'
            return {'status':'blocked','code':'wrong_upload_type',
                    'suggested_kind':target,
                    'message': f'This looks like {"shoes" if target == "shoes" else "an accessory"}. Choose {"Shoes" if target == "shoes" else "Accessories"} to try the same photo again.',
                    'action':'switch_kind'}
        if family != 'garment' or (category in PLACEHOLDERS and master not in CLOTHING_MASTERS):
            return {'status':'blocked','code':'unrecognized_clothing',
                    'suggested_kind':None,
                    'message':'We could not determine a clothing family for this photo. Try a clearer crop or choose another collection.',
                    'action':'recrop'}
        if category in {'shoe','shoes','bag','wallet','hat','glasses','jewelry'}:
            return {'status':'blocked','code':'wrong_upload_type',
                    'suggested_kind':'shoes' if category in {'shoe','shoes'} else 'accessory',
                    'message':'This appears to belong in Shoes or Accessories. Try that collection.',
                    'action':'switch_kind'}
    elif kind == 'accessory':
        if family == 'unknown':
            target = 'clothing' if master in CLOTHING_MASTERS and sub != 'headwear' else None
            return {'status':'blocked','code':'wrong_upload_type' if target else 'unrecognized_accessory',
                    'suggested_kind':target,
                    'message':('This looks like clothing. Try the Clothing button.' if target else
                               'We could not determine an accessory family. Please check the crop.'),
                    'action':'switch_kind' if target else 'recrop'}
        if family == 'garment':
            return {'status':'blocked','code':'wrong_upload_type',
                    'suggested_kind':'clothing','message':'This looks like clothing. Try Clothing instead.',
                    'action':'switch_kind'}
        # Reject only obvious *cross-family* contradictions; this is not a
        # list of permitted AutoCatalog articleTypes.
        if family == 'jewelry' and category in {'shoe', 'shoes', 'sneakers', 'boots', 'sandals', 'dress', 'shirt'}:
            return {'status':'blocked','code':'incompatible_family',
                    'suggested_kind':'shoes' if category in {'shoe','shoes','sneakers','boots','sandals'} else 'clothing',
                    'message':'The model labels disagree about the kind of item. Try another crop or switch collection.',
                    'action':'recrop'}
        # No exact-category allow-list: sunglasses, caps, bracelets, and any
        # other actual native label remain eligible for Closet storage.
        if category in PLACEHOLDERS and master in PLACEHOLDERS and sub in PLACEHOLDERS:
            return {'status':'blocked','code':'unrecognized_accessory',
                    'suggested_kind':None,'message':'No usable accessory prediction was returned. Try a different crop.',
                    'action':'recrop'}
    else:
        return {'status':'blocked','code':'invalid_upload_type',
                'suggested_kind':None,'message':'Choose Clothing, Shoes or Accessories.',
                'action':'choose_kind'}

    if category in PLACEHOLDERS or category in {'accessories', 'accessory', 'jewelry', 'jewellery', 'headwear',
                                                'footwear', 'bags', 'topwear', 'bottomwear', 'outerwear'}:
        return {'status':'review','code':'broad_ai_category','suggested_kind':None,
                'message':'We found a broad category, but not an exact type. You can save this AI suggestion and review it later.',
                'action':'review'}
    if getattr(analysis, 'needs_review', False):
        return {'status':'review','code':'check_ai_suggestion','suggested_kind':None,
                'message':'AI suggestion — check the details when you like. You can still add this piece.',
                'action':'review'}
    return {'status':'ready','code':'model_suggestion','suggested_kind':None,
            'message':'AI category suggested. Your item is ready to add.',
            'action':'review'}


def ensure_supported(analysis) -> dict:
    guidance = inspect_analysis(analysis)
    if guidance['status'] == 'blocked':
        raise ClosetValidationError(guidance)
    return guidance


def inspect_upload_intent(analysis, upload_intent: str | None) -> dict:
    """Validate the three UI choices against the actual P1 category.

    No model is forced to claim a category: shoes still use AutoCatalogAI
    via upload_kind='accessory', and this intent is only a safety check.
    """
    if upload_intent is None:
        return {'status': 'ready'}  # Legacy API clients, validated by ensure_supported.
    family = getattr(analysis.family, 'value', analysis.family)
    kind = getattr(analysis.upload_kind, 'value', analysis.upload_kind)
    expected = {'clothing': ('clothing', {'garment'}),
                'shoes': ('accessory', {'footwear'}),
                'accessory': ('accessory', {'bag','jewelry','watch','accessory'})}
    if upload_intent not in expected:
        return {
            'status':'blocked','code':'invalid_upload_intent','suggested_kind':None,
            'message':'Please choose Clothing, Shoes or Accessories.', 'action':'choose_kind',
        }
    route, families = expected[upload_intent]
    if kind == route and family in families:
        return {'status': 'ready'}
    suggested = ('clothing' if family == 'garment' else
                 'shoes' if family == 'footwear' else
                 'accessory' if family in {'bag','jewelry','watch','accessory'} else None)
    if suggested == upload_intent:
        suggested = None
    return {
        'status': 'blocked', 'code': 'unexpected_item_type',
        'suggested_kind': suggested,
        'message': (f'This looks like {"Clothing" if suggested == "clothing" else "Shoes" if suggested == "shoes" else "Accessories"}. '
                    f'Choose that upload button and retry the same crop.'
                    if suggested else 'We could not reliably identify this item. Try another crop or photo.'),
        'action': 'switch_kind' if suggested else 'recrop',
    }


def ensure_upload_intent(analysis, upload_intent: str | None):
    guidance = inspect_upload_intent(analysis, upload_intent)
    if guidance['status'] == 'blocked':
        raise ClosetValidationError(guidance)
    return guidance
