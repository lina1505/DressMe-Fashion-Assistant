from types import SimpleNamespace
import pytest
from app.services.closet_validation import (
    ClosetValidationError, ensure_supported, ensure_upload_intent, inspect_analysis,
)
from app.core.taxonomy import accessory_family


def item(kind, family, category, master, review=False):
    return SimpleNamespace(upload_kind=kind, family=family, category=category,
                           master_category=master, needs_review=review)


def test_wrong_upload_type_clothing_shoes_blocked():
    result = inspect_analysis(item('clothing', 'garment', 'unknown', 'Footwear'))
    assert result['code'] == 'wrong_upload_type'
    assert result['suggested_kind'] == 'shoes'
    with pytest.raises(ClosetValidationError):
        ensure_supported(item('clothing', 'garment', 'unknown', 'Footwear'))


def test_wrong_upload_type_accessory_garment_blocked():
    result = inspect_analysis(item('accessory', 'unknown', 'unknown', 'Topwear'))
    assert result['suggested_kind'] == 'clothing'


def test_broad_parent_can_be_saved_as_review_but_family_conflicts_still_blocked():
    assert inspect_analysis(item('clothing', 'garment', 'unknown', 'Topwear'))['status'] == 'review'
    assert inspect_analysis(item('accessory', 'accessory', 'accessories', 'Accessories'))['status'] == 'review'
    assert inspect_analysis(item('clothing', 'garment', 'shoe', 'Unknown'))['status'] == 'blocked'
    assert inspect_analysis(item('accessory', 'jewelry', 'shoe', 'Accessories'))['status'] == 'blocked'


def test_valid_clothing_and_footwear_and_jewelry_allowed():
    for obj in [item('clothing','garment','cardigan','Outerwear'),
                item('accessory','footwear','shoes','Footwear',True),
                item('accessory','jewelry','ring','Accessories')]:
        assert ensure_supported(obj)['status'] in {'ready','review'}


def test_no_single_item_checkbox_required():
    # The previous checkbox was removed: crop guidance is informational.
    assert ensure_supported(item('accessory','jewelry','ring','Accessories'))['status'] == 'ready'


def test_headwear_prediction_labels_supported():
    for label in ('hat','hats','cap','caps','beanie','beanies','headwear'):
        assert ensure_supported(item('accessory','accessory',label,'Apparel'))['status'] in {'ready','review'}
    assert accessory_family('Apparel','Headwear','Hats') == 'accessory'
    assert accessory_family('Apparel','Topwear','Shirt') == 'unknown'


def test_shoes_choice_restricts_model_category():
    shoe=item('accessory','footwear','shoes','Footwear')
    assert ensure_upload_intent(shoe,'shoes')['status']=='ready'
    with pytest.raises(ClosetValidationError) as exc:
        ensure_upload_intent(shoe,'accessory')
    assert exc.value.guidance['suggested_kind']=='shoes'


def test_accessories_choice_rejects_footwear_and_clothing():
    clothes=item('clothing','garment','shirt','Topwear')
    with pytest.raises(ClosetValidationError):
        ensure_upload_intent(clothes,'accessory')
