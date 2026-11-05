"""DressMe integration: existing user/wardrobe/outfit tables + PostgreSQL state.

The colleague's pure quiz, taste, Rocchio and budget-gate algorithms are reused.
There is NO item-like event store: only outfits.is_favorite and real outfit_wear_events.
All reads and writes are scoped by the authenticated user UUID.
"""
from __future__ import annotations

import os
import json
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
from uuid import UUID, uuid4
import logging

import numpy as np
from psycopg.rows import dict_row
from fastapi import HTTPException

from app.db.database import get_connection
from app.modules.personalization.config import settings
from app.modules.personalization.contracts import QuizAnswers, Style
from app.modules.personalization.services.user_modeling.prior import compute_prior_from_quiz
from app.modules.personalization.services.user_modeling.quiz import build_preferences
from app.modules.personalization.services.user_modeling.feedback import FeedbackEvent, apply_feedback
from app.modules.personalization.services.user_modeling.taste_vector import blend, wear_weight
from app.modules.personalization.services.user_modeling.vectors import unit_or_none
from app.modules.personalization.services.budget.gate import decide
from app.modules.personalization.budget_explain import explain_budget
from app.modules.personalization.style_vectors_pg import load_style_vectors
from app.modules.personalization.p1_source_pg import wardrobe_snapshot, favorite_outfits, count_outfit_wears
from app.modules.personalization.style_engine import prepare_entries, analyze_style

log = logging.getLogger(__name__)


def _row(conn, query: str, args=()):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, args)
        return cur.fetchone()


def _rows(conn, query: str, args=()):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, args)
        return cur.fetchall()


def _owned_user(conn, user_id: UUID):
    if not _row(conn, 'SELECT 1 FROM users WHERE user_id=%s', (user_id,)):
        raise HTTPException(401, detail='Compte introuvable')


def _iso(row):
    return {k: (v.isoformat() if isinstance(v, (date, datetime)) else float(v) if isinstance(v, Decimal) else str(v) if isinstance(v, UUID) else v) for k, v in row.items()}


def _month(month: str | None = None) -> date:
    if not month:
        return date.today().replace(day=1)
    try:
        parsed = date.fromisoformat(month + '-01')
        if parsed.strftime('%Y-%m') != month:
            raise ValueError('Month canonicalization')
        return parsed
    except (ValueError, TypeError):
        raise HTTPException(422, detail='Mois attendu au format YYYY-MM') from None


def get_quiz(user_id: UUID):
    with get_connection() as conn:
        _owned_user(conn, user_id)
        row = _row(conn, 'SELECT answers, revision, updated_at FROM user_style_quizzes WHERE user_id=%s', (user_id,))
    return {'completed': bool(row), 'answers': row['answers'] if row else None,
            'revision': row['revision'] if row else 0,
            'updated_at': row['updated_at'].isoformat() if row else None}


def submit_quiz(user_id: UUID, quiz: QuizAnswers):
    data = quiz.model_dump(mode='json')
    with get_connection() as conn:
        _owned_user(conn, user_id)
        # serialize concurrent submissions per account
        conn.execute('SELECT user_id FROM users WHERE user_id=%s FOR UPDATE', (user_id,))
        row = _row(conn, '''INSERT INTO user_style_quizzes(user_id,quiz_version,answers,revision,updated_at)
                    VALUES (%s,%s,%s::jsonb,1,now())
                    ON CONFLICT (user_id) DO UPDATE SET
                    quiz_version=EXCLUDED.quiz_version, answers=EXCLUDED.answers,
                    revision=user_style_quizzes.revision+1, updated_at=now()
                    RETURNING revision, updated_at''',
                    (user_id,quiz.quiz_version,json.dumps(data)))
        conn.execute('''INSERT INTO user_style_quiz_revisions(revision_id,user_id,revision,quiz_version,answers)
                        VALUES (%s,%s,%s,%s,%s::jsonb)''',
                     (uuid4(),user_id,row['revision'],quiz.quiz_version,json.dumps(data)))
        # Retaking a style quiz never erases a budget manually set in My Budget.
        budget_synced = False
        if quiz.monthly_budget_tnd is not None:
            inherited = _row(conn, """SELECT source FROM user_monthly_budgets
                         WHERE user_id=%s AND month<=%s ORDER BY month DESC LIMIT 1""",
                         (user_id, _month()))
            saved = None
            if inherited is None or inherited['source'] == 'quiz':
                saved = _row(conn, """INSERT INTO user_monthly_budgets(user_id,month,amount_tnd,source)
                    VALUES (%s,%s,%s,'quiz') ON CONFLICT (user_id,month) DO UPDATE
                    SET amount_tnd=EXCLUDED.amount_tnd, source='quiz', updated_at=now()
                    WHERE user_monthly_budgets.source='quiz' RETURNING amount_tnd""",
                    (user_id, _month(), Decimal(str(quiz.monthly_budget_tnd))))
            budget_synced = saved is not None
    return {'completed':True,'revision':row['revision'],'updated_at':row['updated_at'].isoformat(),
            'answers':data, 'budget_synced':budget_synced}


def _budget(conn, uid, month):
    budget = _row(conn, '''SELECT amount_tnd,month,source FROM user_monthly_budgets
                            WHERE user_id=%s AND month<=%s ORDER BY month DESC LIMIT 1''', (uid,month))
    next_month = (month.replace(day=28)+timedelta(days=4)).replace(day=1)
    spend = _row(conn, '''SELECT COALESCE(sum(price_tnd),0) amount, COUNT(*)::int count
                          FROM user_purchases WHERE user_id=%s AND confirmed=true
                          AND purchased_on >= %s AND purchased_on < %s''', (uid,month,next_month))
    amt = float(budget['amount_tnd']) if budget else None
    spent = float(spend['amount'])
    return {'month': month.strftime('%Y-%m'), 'monthly_budget_tnd': amt,
            'budget_set_on': budget['month'].strftime('%Y-%m') if budget else None,
            'budget_source':budget['source'] if budget else None,
            'spent_tnd':spent,'remaining_tnd':round(amt-spent,3) if amt is not None else None,
            'confirmed_purchase_count':spend['count'],
            'warn_ratio':settings.budget_warn_ratio,
            'utilization_percent':round(100*spent/amt,1) if amt and amt>0 else None}


def get_budget(user_id, month=None):
    with get_connection() as conn:
        _owned_user(conn,user_id)
        return _budget(conn,user_id,_month(month))


def set_budget(user_id, amount, month=None):
    with get_connection() as conn:
        _owned_user(conn,user_id)
        conn.execute('''INSERT INTO user_monthly_budgets(user_id,month,amount_tnd,source)
                        VALUES(%s,%s,%s,'edited') ON CONFLICT (user_id,month) DO UPDATE
                        SET amount_tnd=EXCLUDED.amount_tnd,source='edited',updated_at=now()''',
                     (user_id,_month(month),Decimal(str(amount))))
        return _budget(conn,user_id,_month(month))


def _require_wardrobe_item(conn, uid, item_id):
    if item_id and not _row(conn, 'SELECT 1 FROM wardrobe_items WHERE user_id=%s AND item_id=%s', (uid,item_id)):
        raise HTTPException(422,detail='Cet article ne se trouve pas dans votre garde-robe')


def purchases(user_id, month=None):
    m=_month(month) if month else None
    with get_connection() as conn:
        _owned_user(conn,user_id)
        items=_rows(conn, '''SELECT purchase_id,title,price_tnd,wardrobe_item_id,purchased_on,
                               confirmed,created_at FROM user_purchases WHERE user_id=%s
                               AND (%s::date IS NULL OR (purchased_on >= %s AND purchased_on < (%s::date + interval '1 month')))
                               ORDER BY purchased_on DESC,created_at DESC LIMIT 500''', (user_id,m,m,m))
    return [_iso(r) for r in items]


def create_purchase(user_id, title, price_tnd, purchased_on, confirmed, wardrobe_item_id):
    with get_connection() as conn:
        _owned_user(conn,user_id)
        _require_wardrobe_item(conn,user_id,wardrobe_item_id)
        row=_row(conn, '''INSERT INTO user_purchases(purchase_id,user_id,title,price_tnd,purchased_on,confirmed,wardrobe_item_id)
                            VALUES (%s,%s,%s,%s,%s,%s,%s)
                            RETURNING purchase_id,title,price_tnd,wardrobe_item_id,purchased_on,confirmed,created_at''',
                 (uuid4(),user_id,title.strip(),Decimal(str(price_tnd)),purchased_on or date.today(),confirmed,wardrobe_item_id))
    return _iso(row)


def update_purchase(user_id, purchase_id, changes: dict):
    if not changes:
        raise HTTPException(422,detail='Aucune modification fournie')
    if any(value is None for key, value in changes.items() if key != 'wardrobe_item_id'):
        raise HTTPException(422,detail='Les champs de cet achat ne peuvent pas être vides')
    allowed={'title','price_tnd','purchased_on','confirmed','wardrobe_item_id'}
    if any(k not in allowed for k in changes):
        raise HTTPException(422,detail='Champ inconnu')
    with get_connection() as conn:
        _owned_user(conn,user_id)
        _require_wardrobe_item(conn,user_id,changes.get('wardrobe_item_id'))
        columns=[];args=[]
        for key,value in changes.items():
            columns.append(f'{key}=%s' if key!='wardrobe_item_id' else 'wardrobe_item_id=%s')
            args.append(value)
        args.extend([purchase_id,user_id])
        result=_row(conn, f'''UPDATE user_purchases SET {', '.join(columns)},updated_at=now()
                   WHERE purchase_id=%s AND user_id=%s
                   RETURNING purchase_id,title,price_tnd,wardrobe_item_id,purchased_on,confirmed,created_at''', args)
    if not result: raise HTTPException(404,detail='Achat introuvable')
    return _iso(result)


def delete_purchase(user_id,purchase_id):
    with get_connection() as conn:
        _owned_user(conn,user_id)
        row=_row(conn, 'DELETE FROM user_purchases WHERE user_id=%s AND purchase_id=%s RETURNING purchase_id',(user_id,purchase_id))
    if not row: raise HTTPException(404,detail='Achat introuvable')
    return None


def affordability(user_id,price,month=None):
    state=get_budget(user_id,month)
    return decide(str(user_id),state['month'],float(price),state['remaining_tnd']).model_dump(mode='json')


def budget_history(user_id, months=6):
    today=_month()
    values=[]
    for n in range(months-1,-1,-1):
        y=today.year;mon=today.month-n
        while mon<=0:mon+=12;y-=1
        values.append(get_budget(user_id,f'{y:04d}-{mon:02d}'))
    return values


def budget_explanation(user_id, price, month=None):
    """Eya's explainable gate, reading only purchases belonging to this session."""
    with get_connection() as conn:
        _owned_user(conn,user_id)
        period = _month(month)
        state = _budget(conn,user_id,period)
        quiz = _row(conn, 'SELECT answers FROM user_style_quizzes WHERE user_id=%s', (user_id,))
        state['quiz_budget_tnd'] = (quiz['answers'].get('monthly_budget_tnd') if quiz else None)
        owned_purchases = _rows(conn, '''SELECT purchase_id,title,price_tnd FROM user_purchases
                     WHERE user_id=%s AND confirmed=true AND purchased_on >= %s
                     AND purchased_on < (%s::date + interval '1 month')''',
                     (user_id,period,period))
        return explain_budget(str(user_id),state,float(price),owned_purchases)


def _tag_fallback(raw, wears, favorites):
    """Indicative exact-tag shares, NEVER the vector-based StyleProfile."""
    accepted={s.value for s in Style}
    favorite_ids={str(i) for f in favorites for i in f['item_ids']}
    totals={key:0.0 for key in accepted}
    from app.modules.personalization.services.user_modeling.taste_vector import wear_weight
    for row in raw:
        tags={str(t).lower().strip() for t in ((row.get('attributes') or {}).get('style_tags') or [])}
        tags=tags.intersection(accepted)
        if not tags:
            continue
        weight=wear_weight(wears.get(str(row['item_id']),0),settings.wear_weight_base)
        if str(row['item_id']) in favorite_ids:weight+=0.65
        for tag in tags:totals[tag]+=weight/len(tags)
    total=sum(totals.values())
    return ([{'style':style,'share':round(n/total,6)}
             for style,n in sorted(totals.items(),key=lambda item:-item[1]) if n>0]
            if total else [])


def _style_context(conn,user_id):
    quizrow=_row(conn,'SELECT answers,revision,updated_at FROM user_style_quizzes WHERE user_id=%s',(user_id,))
    quiz=QuizAnswers.model_validate(quizrow['answers']) if quizrow else None
    raw,wears,preferred_revision=wardrobe_snapshot(conn,user_id)
    favorites=favorite_outfits(conn,user_id)
    refs,revision,ref_status=load_style_vectors(conn,preferred_revision)
    # Reference and image vectors must be the SAME FashionSigLIP revision.
    eligible=[r for r in raw if r.get('model_revision')==revision]
    entries,skipped=prepare_entries(eligible,wears)
    skipped.extend({'item_id':str(r['item_id']),'reason':'missing_matching_revision'}
                   for r in raw if r.get('model_revision')!=revision)
    analysis=analyze_style(quiz,entries,favorites,refs)
    fallback=_tag_fallback(raw,wears,favorites)
    return quizrow,quiz,raw,wears,favorites,revision,ref_status,entries,skipped,analysis,fallback


def get_profile(user_id):
    """Real P1 wardrobe/outfit data, linked to a verified current user session."""
    with get_connection() as conn:
        _owned_user(conn,user_id)
        quizrow,quiz,raw,wears,favs,revision,ref_status,entries,skipped,analysis,fallback=_style_context(conn,user_id)
        shares=analysis['style_shares']
        outfit_wears=count_outfit_wears(conn,user_id)
        return {
            'user_id':str(user_id),
            'quiz_completed':bool(quiz),
            'quiz_revision':quizrow['revision'] if quizrow else 0,
            'quiz_updated_at':quizrow['updated_at'].isoformat() if quizrow else None,
            'quiz':quiz.model_dump(mode='json') if quiz else None,
            'declared_styles':[s.value for s in quiz.favorite_styles] if quiz else [],
            'preferences':build_preferences(str(user_id),quiz).model_dump(mode='json'),
            'current_style':analysis['current_style'] or (fallback[0]['style'] if fallback else None),
            'observed_style_shares':shares if shares else fallback,
            'style_shares_source':'fashion_siglip' if shares else ('style_tags_indicative' if fallback else 'none'),
            'embedding_style_profile':{
                'shares':shares,
                'dominant_styles':analysis['dominant_styles'],
                'ambiguity':analysis['style_ambiguity'],
                'assignment':analysis['assignments'],
                'pieces_analyzed':len(entries),
                'reliability':'limited_sample' if len(entries)<8 else 'indicative',
            } if shares else None,
            'tag_style_shares':fallback,
            'vector_style_scores':analysis['vector_style_scores'],
            'model_revision':revision,
            'reference_vectors_status':ref_status,
            'vector_status':'ready' if analysis['taste_vector'] is not None else 'unavailable',
            'taste_vector':analysis['taste_vector'],
            'prior_weight':analysis['prior_weight'],
            'favorite_outfit_signals':analysis['favorite_outfit_signals'],
            'stats':{
                'wardrobe_pieces':len(raw),
                'wardrobe_pieces_with_embeddings':len(entries),
                'favorite_outfits':len(favs),
                'outfit_wear_events':outfit_wears,
                'garment_wears_derived':sum(wears.values()),
                'excluded_from_vector':len(skipped),
            },
            'vector_exclusions':skipped[:50],
            'feedback_definition':'Only currently-favorite saved outfits; no garment likes/dislikes',
        }


def get_style_matches(user_id,top_k=None):
    """Eya StyleMatch, computed on items from THIS user's P1 wardrobe only."""
    with get_connection() as conn:
        _owned_user(conn,user_id)
        _q,_quiz,_raw,_wear,_fav,revision,ref_status,entries,skipped,analysis,_fallback=_style_context(conn,user_id)
        return {
            'user_id':str(user_id),
            'model_revision':revision,
            'vector_status':'ready' if analysis['taste_vector'] is not None else 'unavailable',
            'style_match_mode':settings.style_match_mode,
            'reference_size':len(entries),
            'percentile_reliability':'limited_sample' if len(entries)<8 else 'indicative',
            'excluded_from_vector':len(skipped),
            'items':analysis['ranked_pieces'][:top_k] if top_k else analysis['ranked_pieces'],
        }
