"""DressMe : inscription, connexion, session courante et logout simple."""
from __future__ import annotations
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from app.core.auth_session import (
    COOKIE_NAME, COOKIE_AGE, check_password, hash_password, make_session, _secret,
    cookie_https, require_user,
)
from app.db.database import get_connection

router = APIRouter(prefix='/p1/auth', tags=['DressMe Users'])


class RegisterInput(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=3, max_length=254, pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
    password: str = Field(min_length=8, max_length=128)


class LoginInput(BaseModel):
    email: str
    password: str


def _public_user(row: dict) -> dict:
    return {'user_id': str(row['user_id']), 'name': row['display_name'],
            'email': row['email'], 'created_at': row['created_at']}


def _login_cookie(response: Response, user_id: UUID) -> None:
    response.set_cookie(key=COOKIE_NAME, value=make_session(user_id), max_age=COOKIE_AGE,
        httponly=True, secure=cookie_https(), samesite='lax', path='/')


@router.post('/register', status_code=201)
def register(body: RegisterInput, response: Response):
    _secret()  # Évite de créer un compte si le cookie ne peut pas être signé.
    user_id = uuid4()
    name = body.name.strip()
    if len(name) < 2:
        raise HTTPException(422, detail='Nom trop court')
    email = body.email.strip().lower()
    pwd = hash_password(body.password)
    try:
        with get_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute('''INSERT INTO users (user_id,display_name,email,password_hash)
                               VALUES (%s,%s,%s,%s)
                               RETURNING user_id,display_name,email,created_at''',
                            (user_id, name, email, pwd))
                user = cur.fetchone()
    except UniqueViolation:
        raise HTTPException(409, detail='Cette adresse email possède déjà un compte') from None
    _login_cookie(response, user_id)
    return _public_user(user)


@router.post('/login')
def login(body: LoginInput, response: Response):
    _secret()
    email = body.email.strip().lower()
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('SELECT * FROM users WHERE lower(email)=%s', (email,))
            user = cur.fetchone()
    if user is None or not check_password(body.password, user['password_hash']):
        raise HTTPException(401, detail='Email ou mot de passe incorrect')
    _login_cookie(response, user['user_id'])
    return _public_user(user)


@router.get('/me')
def me(user_id: UUID = Depends(require_user)):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('SELECT user_id,display_name,email,created_at FROM users WHERE user_id=%s', (user_id,))
            user = cur.fetchone()
    if not user:
        raise HTTPException(401, detail='Compte introuvable')
    return _public_user(user)


@router.post('/logout', status_code=204)
def logout(response: Response):
    response.delete_cookie(key=COOKIE_NAME, path='/', samesite='lax', secure=cookie_https(), httponly=True)
