from unittest.mock import patch
from PIL import Image
import pytest
from pydantic import ValidationError
from app.contracts.item import ItemAnalysis
from app.core.taxonomy import clothing_category, accessory_family
from app.modules.perception.model_adapters import _decode_florence
from app.modules.perception.pipeline import analyze_item

VEC=[1.0]+[0.0]*767


def dummy_florence(_):
    return {'tags': {'category':'top','primary_color':'blue','secondary_colors':['red'],
                     'style_tags':['casual','preppy']},'repaired':False}


def fake_crop(_):
    return {
        'master_category':{'label':'topwear','score':.94},
        'category':{'label':'shirt blouse','score':.88},
        'pattern':{'label':'check','score':.89,'applicability':.98,'app_threshold':.7},
        'sleeve_length':{'label':'wrist-length','score':.96,'applicability':.98,'app_threshold':.7},
        'collar_presence':{'label':'present','score':1.0,'applicability':.97,'app_threshold':.7},
    }


def fake_auto_clothing(_):
    return {'season':{'label':'Fall','confidence':.75}}


def fake_auto_accessory(_):
    return {
        'masterCategory':{'label':'Accessories','confidence':.998},
        'subCategory':{'label':'Jewellery','confidence':.979},
        'articleType':{'label':'Ring','confidence':.989},
    }


def run_fake(kind, crop=None,auto=None,florence=None):
    with patch('app.modules.perception.model_adapters.moda_revision',return_value='sha256:ABC'), \
         patch('app.modules.perception.model_adapters.autocatalog_revision',return_value='sha256:DEF'), \
         patch('app.modules.perception.model_adapters.florence_revision',return_value='base:X|adapter:Y'), \
         patch('app.modules.perception.model_adapters.predict_moda',side_effect=crop or fake_crop), \
         patch('app.modules.perception.model_adapters.predict_autocatalog',side_effect=auto or fake_auto_clothing), \
         patch('app.modules.perception.model_adapters.predict_florence',side_effect=florence or dummy_florence), \
         patch('app.modules.perception.model_adapters.embed_image',return_value=(VEC,'EXACT_COMMIT')):
        return analyze_item(Image.new('RGB',(32,32)),kind)


def test_clothing_4_models():
    item=run_fake('clothing')
    assert item.family.value=='garment'
    assert item.category=='shirt'
    assert item.attributes.pattern=='check'
    assert item.attributes.sleeve_length=='wrist-length'
    assert item.attributes.collar_presence=='present'
    assert item.attributes.season=='Fall'
    assert item.attributes.style_tags==['casual','preppy']
    assert item.embedding_model_revision=='EXACT_COMMIT'
    assert len(item.embedding_vector)==768
    assert not item.needs_review


def test_jewelry_3_models_no_moda():
    def no_moda(_): raise AssertionError('MODA must NOT run for accessories')
    item=run_fake('accessory',crop=no_moda,auto=fake_auto_accessory)
    assert item.family.value=='jewelry'
    assert item.category=='ring'
    assert item.attributes.season is None
    assert item.attributes.pattern is None
    assert item.attributes.primary_color=='blue'


def test_low_confidence_accessory_backoff():
    def fake(_):
        return {'masterCategory':{'label':'Footwear','confidence':.99},
                'subCategory':{'label':'Shoes','confidence':.95},
                'articleType':{'label':'Casual Shoes','confidence':.515}}
    item=run_fake('accessory',auto=fake)
    assert item.family.value=='footwear'
    assert item.category=='casual_shoes'
    assert item.prediction_metadata['category'].score==0.515


def test_florence_error_does_not_fabricate_tags():
    def fail(_): raise ValueError('JSON invalid')
    item=run_fake('clothing',florence=fail)
    assert item.attributes.primary_color is None
    assert item.attributes.style_tags==[]
    assert item.needs_review


def test_parse_recover_direct_tags_without_inventing():
    raw='{"category":"ring","primary_color":"blue","style_tags":["elegant","glamorous"],"season_tagsstatement","all_season"]}'
    out,repaired=_decode_florence(raw)
    assert repaired
    assert out['category']=='ring'
    assert out['primary_color']=='blue'
    assert out['style_tags']==['elegant','glamorous']
    assert 'season_tags' not in out


def test_contract_rejects_sleeves_for_ring():
    item=run_fake('accessory',auto=fake_auto_accessory)
    with pytest.raises(ValidationError):
        ItemAnalysis.model_validate({**item.model_dump(),
                                     'attributes':{**item.attributes.model_dump(),'sleeve_length':'short'}})


def test_taxonomy_independent_from_prototype():
    assert clothing_category('shirt blouse')=='shirt'
    assert accessory_family('Accessories','Jewellery','Ring')=='jewelry'
    assert accessory_family('Apparel','Topwear','Shirts')=='unknown'
