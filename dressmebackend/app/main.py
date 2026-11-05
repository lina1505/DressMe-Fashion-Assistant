"""Existing DressMePerso FastAPI entrypoint, now with P1 wardrobe routes."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.routes.wardrobe import router as wardrobe_router
from app.api.routes.tryon import router as tryon_router
from app.api.routes.closet_preview import router as closet_preview_router
from app.api.routes.auth import router as auth_router
from app.api.routes.outfits import router as outfits_router
from app.api.routes.personalization import router as personalization_router

from app.api.routes.gaps import router as gaps_router
app = FastAPI(title=f'{settings.app_name} API',version='0.1.0')
app.add_middleware(CORSMiddleware,allow_origins=['http://localhost:5173','http://127.0.0.1:5173'],
                   allow_credentials=True,allow_methods=['*'],allow_headers=['*'])
app.include_router(wardrobe_router)
app.include_router(tryon_router)
app.include_router(closet_preview_router)
app.include_router(auth_router)
app.include_router(outfits_router)
app.include_router(personalization_router)

@app.get('/health')
def health_check():
    return {'status':'ok','service':'dressme-backend'}

# M3: Compatibility / Similarity, authenticated cookie + P2
from app.api.routes.compatibility import router as m3_router
app.include_router(m3_router)
app.include_router(gaps_router)

# M4: session DressMe, garde-robe P1, style Eya P2, Siamese M3
from app.api.routes.m4 import router as m4_router
app.include_router(m4_router)

# M6A original : My Shops, cookie signed auth, catalogue P3.
from app.api.routes.market import router as m6a_router
app.include_router(m6a_router)

#should I buy
from app.api.routes.purchase import router as purchase_router, register_purchase_errors
app.include_router(purchase_router)
register_purchase_errors(app)
#AIassistant
from app.api.routes.chat import router as chat_router, register_chat_errors
app.include_router(chat_router)
register_chat_errors(app)