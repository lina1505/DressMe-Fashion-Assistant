"""Authenticated personalization API. Never accept a user_id in URL/body."""
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.core.auth_session import require_user
from app.modules.personalization.contracts import QuizAnswers
from app.modules.personalization.services.user_modeling.quiz_definition import load_quiz_definition
from app.services import personalization_service as service

router=APIRouter(prefix='/p1/personalization',tags=['DressMe Personalized Style & Budget'])

class BudgetInput(BaseModel):
    monthly_budget_tnd: Decimal = Field(ge=0,le=999999999,decimal_places=3)
    month: str | None = None

class PurchaseInput(BaseModel):
    title: str = Field(min_length=1,max_length=160)
    price_tnd: Decimal = Field(gt=0,le=999999999,decimal_places=3)
    purchased_on: date | None = None
    confirmed: bool = True
    wardrobe_item_id: UUID | None = None

class PurchaseUpdate(BaseModel):
    title: str | None = Field(default=None,min_length=1,max_length=160)
    price_tnd: Decimal | None = Field(default=None,gt=0,le=999999999,decimal_places=3)
    purchased_on: date | None = None
    confirmed: bool | None = None
    wardrobe_item_id: UUID | None = None

@router.get('/quiz-definition')
def quiz_definition(user_id: UUID = Depends(require_user)):
    return load_quiz_definition().model_dump(mode='json')

@router.get('/quiz')
async def get_quiz(user_id: UUID = Depends(require_user)):
    return await run_in_threadpool(service.get_quiz,user_id)

@router.put('/quiz')
async def put_quiz(quiz: QuizAnswers,user_id: UUID = Depends(require_user)):
    return await run_in_threadpool(service.submit_quiz,user_id,quiz)

@router.get('/profile')
async def profile(user_id: UUID = Depends(require_user)):
    return await run_in_threadpool(service.get_profile,user_id)

@router.get('/budget')
async def budget(month: str | None = None,user_id: UUID = Depends(require_user)):
    return await run_in_threadpool(service.get_budget,user_id,month)

@router.put('/budget')
async def set_budget(body: BudgetInput,user_id: UUID = Depends(require_user)):
    return await run_in_threadpool(service.set_budget,user_id,body.monthly_budget_tnd,body.month)

@router.get('/budget/history')
async def history(months: int=Query(6,ge=1,le=24),user_id: UUID=Depends(require_user)):
    return await run_in_threadpool(service.budget_history,user_id,months)

@router.get('/budget/check')
async def check_affordability(price_tnd: Decimal=Query(gt=0),month: str|None=None,user_id: UUID=Depends(require_user)):
    return await run_in_threadpool(service.affordability,user_id,price_tnd,month)

@router.get('/budget/explain')
async def explain_budget(price_tnd: Decimal = Query(ge=0), month: str | None = None,
                         user_id: UUID = Depends(require_user)):
    return await run_in_threadpool(service.budget_explanation,user_id,price_tnd,month)

@router.get('/style-match')
async def style_match(top_k: int | None = Query(None, ge=1, le=200),
                      user_id: UUID = Depends(require_user)):
    """Eya StyleMatch: cosplay/closet similarity, bound to the signed-in user."""
    return await run_in_threadpool(service.get_style_matches,user_id,top_k)

@router.get('/purchases')
async def purchases(month: str | None = None,user_id: UUID=Depends(require_user)):
    return await run_in_threadpool(service.purchases,user_id,month)

@router.post('/purchases',status_code=201)
async def create_purchase(body: PurchaseInput,user_id: UUID=Depends(require_user)):
    return await run_in_threadpool(service.create_purchase,user_id,body.title,body.price_tnd,
                                   body.purchased_on,body.confirmed,body.wardrobe_item_id)

@router.patch('/purchases/{purchase_id}')
async def edit_purchase(purchase_id: UUID,body: PurchaseUpdate,user_id: UUID=Depends(require_user)):
    changes=body.model_dump(exclude_unset=True)
    return await run_in_threadpool(service.update_purchase,user_id,purchase_id,changes)

@router.delete('/purchases/{purchase_id}',status_code=204)
async def remove_purchase(purchase_id:UUID,user_id:UUID=Depends(require_user)):
    await run_in_threadpool(service.delete_purchase,user_id,purchase_id)
