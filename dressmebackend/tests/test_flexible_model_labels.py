"""Offline checks for permissive model-label handling (no model downloads)."""
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image

from app.core.taxonomy import accessory_family, clothing_category
from app.services.closet_validation import inspect_analysis, ensure_supported, ensure_upload_intent
from app.modules.perception.pipeline import analyze_item

VEC = [1.0] + [0.0] * 767


def fake_auto(article, score, sub, master='Accessories'):
    return {
        'masterCategory': {'label':master, 'confidence':0.8},
        'subCategory': {'label':sub, 'confidence':0.25},
        'articleType': {'label':article, 'confidence':score,
                        'top_3':[{'label':article, 'confidence':score},
                                 {'label':'Other item', 'confidence':0.18}]},
    }


def analyze_accessory(article, score=0.1, sub='Jewellery', master='Accessories'):
    with patch('app.modules.perception.model_adapters.predict_autocatalog',return_value=fake_auto(article,score,sub,master)), \
         patch('app.modules.perception.model_adapters.autocatalog_revision',return_value='sha256:revision'), \
         patch('app.modules.perception.model_adapters.predict_florence',return_value={'tags':{},'repaired':False}), \
         patch('app.modules.perception.model_adapters.florence_revision',return_value='florence_revision'), \
         patch('app.modules.perception.model_adapters.embed_image',return_value=(VEC,'siglip_revision')):
        return analyze_item(Image.new('RGB',(24,24)),'accessory')


def test_bangle_low_score_preserved():
    result=analyze_accessory('Bracelets',0.10)
    assert result.family.value=='jewelry'
    assert result.category=='bracelets'
    assert result.prediction_metadata['category'].raw_value=='Bracelets'
    assert result.prediction_metadata['category'].score==0.10
    assert 'Model candidates' in result.prediction_metadata['category'].note
    assert ensure_supported(result)['status'] == 'ready'


def test_hat_low_score_preserved():
    result=analyze_accessory('Caps',0.12,sub='Headwear',master='Apparel')
    assert result.family.value=='accessory'
    assert result.category=='caps'
    assert ensure_upload_intent(result,'accessory')['status']=='ready'


def test_new_native_accessory_label_without_allowlist():
    result=analyze_accessory('Hair Clips',0.19,sub='Accessories')
    assert result.family.value=='accessory'
    assert result.category=='hair_clips'
    assert ensure_supported(result)['status']=='ready'


def test_new_native_footwear_label_without_allowlist():
    result=analyze_accessory('Clogs',0.04,sub='Shoes',master='Footwear')
    assert result.family.value=='footwear'
    assert result.category=='clogs'
    assert ensure_upload_intent(result,'shoes')['status']=='ready'
    assert inspect_analysis(result)['status']=='ready'


def test_broad_fallback_when_no_precise_article():
    result=analyze_accessory(None,0.04,sub='Jewellery')
    assert result.category=='jewellery'
    assert result.needs_review
    assert inspect_analysis(result)['status']=='review'


def test_wrong_collection_still_rejected():
    result=analyze_accessory('Clogs',0.04,sub='Shoes',master='Footwear')
    assert inspect_analysis(result)['status']=='ready'
    assert inspect_analysis(SimpleNamespace(upload_kind='clothing',family='garment',
        category='unknown',master_category='Footwear',subcategory=None,needs_review=True))['status']=='blocked'


def test_unknown_family_still_blocked():
    result=SimpleNamespace(upload_kind='accessory',family='unknown',category='unknown',
        master_category='Electronics',subcategory='Computers',needs_review=True)
    assert inspect_analysis(result)['status']=='blocked'


def test_native_clothing_category_not_restricted_to_allowlist():
    result=SimpleNamespace(upload_kind='clothing',family='garment',category='Maxi Dresses',
        master_category='Dresses',subcategory=None,needs_review=False)
    assert ensure_supported(result)['status']=='ready'


def test_moda_rare_attributes_not_rejected_by_pydantic():
    from app.contracts.item import ItemAttributes
    attrs=ItemAttributes(pattern='striped',sleeve_length='three-quarter',collar_presence='absent')
    assert attrs.pattern=='striped'
    assert attrs.sleeve_length=='three-quarter'
    assert attrs.collar_presence=='absent'


def test_known_accessory_taxonomy():
    assert accessory_family('Accessories','Jewellery','Bracelets')=='jewelry'
    assert accessory_family('Accessories','Eyewear','Sunglasses')=='accessory'
    assert accessory_family('Footwear','Shoes','Clogs')=='footwear'
    assert accessory_family('Apparel','Topwear','Shirts')=='unknown'


def test_moda_low_score_native_attribute_kept_if_applicable():
    """No DressMe 0.70 score cutoff; leave model applicability gating intact."""
    native = {
        'master_category': {'label':'Topwear','score':0.51},
        'category': {'label':'Shirt Blouse','score':0.42},
        'pattern': {'label':'striped','score':0.11,'applicability':0.95,'app_threshold':0.70},
        'sleeve_length': {'label':'three-quarter','score':0.19,'applicability':0.90,'app_threshold':0.70},
        'collar_presence': {'label':'absent','score':0.13,'applicability':0.85,'app_threshold':0.70},
    }
    with patch('app.modules.perception.model_adapters.predict_moda',return_value=native), \
         patch('app.modules.perception.model_adapters.moda_revision',return_value='moda_rev'), \
         patch('app.modules.perception.model_adapters.predict_autocatalog',return_value={'season':{}}), \
         patch('app.modules.perception.model_adapters.autocatalog_revision',return_value='auto_rev'), \
         patch('app.modules.perception.model_adapters.predict_florence',return_value={'tags':{},'repaired':False}), \
         patch('app.modules.perception.model_adapters.florence_revision',return_value='florence_rev'), \
         patch('app.modules.perception.model_adapters.embed_image',return_value=(VEC,'siglip_rev')):
        result=analyze_item(Image.new('RGB',(24,24)),'clothing')
    assert result.category=='shirt'
    assert result.attributes.pattern=='striped'
    assert result.attributes.sleeve_length=='three-quarter'
    assert result.attributes.collar_presence=='absent'
    assert result.prediction_metadata['attributes.pattern'].score==0.11
