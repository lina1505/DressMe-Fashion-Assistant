"""Regression tests for DressMe's adaptation of Eya P2, no PostgreSQL needed.
Run: python -m pytest tests/test_p2_dressme_adaptation.py -q
"""
from datetime import datetime, timezone, timedelta

import numpy as np
import pytest

from app.modules.personalization.contracts import QuizAnswers, Style
from app.modules.personalization.style_engine import prepare_entries, analyze_style, p2_category
from app.modules.personalization.budget_explain import explain_budget
from app.modules.personalization.services.user_modeling.style_match import style_match


def vec(i):
    a = np.zeros(768, dtype=float)
    a[i] = 1.
    return a


def row(item_id, i, category='dress', family='garment', revision='p1-rev'):
    return {'item_id':item_id, 'embedding':vec(i), 'category':category, 'family':family,
            'master_category': 'onepiece' if category == 'dress' else 'topwear',
            'model_revision':revision, 'attributes':{'primary_color':'black'}}


def references():
    return {style:vec(i) for i,style in enumerate(Style)}


def quiz():
    return QuizAnswers(favorite_styles=['classic','elegant'], occasion_frequency={'casual':3})


def test_single_piece_outfit_valid_for_taste():
    entries,skipped=prepare_entries([row('dress-1',2)], {'dress-1': 3})
    favorite={'item_ids':['dress-1'], 'favorited_at':datetime.now(timezone.utc)}
    profile=analyze_style(quiz(),entries,[favorite],references())
    assert not skipped
    assert profile['favorite_outfit_signals']==1
    assert profile['style_shares']==[{'style':'classic','share':1.0}]
    assert profile['prior_weight']==pytest.approx(4/5)
    assert profile['ranked_pieces'][0]['percentile']==1.0


def test_removing_outfit_favorite_removes_positive_feedback_not_dislike():
    entries,_=prepare_entries([row('dress-1',2)], {'dress-1':0})
    liked=[{'item_ids':['dress-1'], 'favorited_at':datetime.now(timezone.utc)}]
    before=analyze_style(quiz(),entries,liked,references())
    after=analyze_style(quiz(),entries,[],references())
    assert before['favorite_outfit_signals']==1
    assert after['favorite_outfit_signals']==0
    assert np.linalg.norm(np.asarray(before['taste_vector'])-np.asarray(after['taste_vector']))>0.01


def test_true_style_profile_is_weighted_by_real_wears():
    entries,_=prepare_entries([row('a',2),row('b',0,category='shirt')], {'a':8, 'b':0})
    result=analyze_style(quiz(),entries,[],references())
    shares={s['style']:s['share'] for s in result['style_shares']}
    assert shares['classic']>shares['casual']
    assert result['style_ambiguity']==pytest.approx(1.)
    assert result['assignments']=={'a':'classic','b':'casual'}


def test_cold_start_prior_with_zero_wardrobe_pieces():
    result=analyze_style(quiz(),[],[],references())
    assert result['taste_vector'] is not None
    assert result['prior_weight']==1
    assert result['style_shares']==[]


def test_wrong_p1_family_never_invented_as_clothing():
    assert p2_category({'category':'unknown', 'family':'unknown'}) is None
    assert p2_category({'category':'sneakers','family':'footwear'}).value == 'SHOES'


def test_eya_style_match_equivalent():
    taste=vec(0)
    assert style_match(taste,vec(0))==1.
    assert style_match(taste,vec(1))==0.5
    assert style_match(taste,vec(0),'percentile',[vec(0),vec(1)])==1.


def test_budget_xai_is_independent_of_taste_and_uses_only_supplied_purchases():
    state={'month':'2026-10','monthly_budget_tnd':200.,'spent_tnd':100.,
           'remaining_tnd':100.,'budget_source':'edited','quiz_budget_tnd':300.}
    purchases=[{'purchase_id':'p1','title':'Jacket','price_tnd':100.}]
    decision=explain_budget('user1',state,90.,purchases)
    assert decision['decision']['status']=='warn'
    assert decision['facts']['warn_ratio']==0.8
    assert decision['counterfactuals']['cancel_to_make_ok']['purchase_id']=='p1'
    assert decision['budget_source']=='edited'


def test_budget_empty_does_not_block():
    state={'month':'2026-10','monthly_budget_tnd':None,'spent_tnd':0.,'remaining_tnd':None,
           'budget_source':None,'quiz_budget_tnd':None}
    assert explain_budget('user1',state,40.,[])['decision']['status']=='no_budget'
