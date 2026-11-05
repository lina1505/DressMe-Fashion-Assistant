"""Authentification MVP : cookies HMAC signés, expiration et passwords PBKDF2.

Zéro JWT/Redis/refresh token. Cookie non révocable côté serveur : logout retire
uniquement le cookie du navigateur. Ne pas utiliser tel quel pour la production.
"""
from __future__ import annotations
import base64
import binascii
import hashlib
import hmac
import os
import secrets
import time
from uuid import UUID

from fastapi import HTTPException, Request
from app.core import p1_config as conf
from app.db.database import get_connection

COOKIE_NAME = 'dressme_session'
COOKIE_AGE = 7 * 24 * 3600
ITERATIONS = 600_000


def _secret() -> bytes:
    secret = os.environ.get('DRESSME_SESSION_SECRET', '')
    if len(secret) < 32:
        raise HTTPException(503, detail='Configurer DRESSME_SESSION_SECRET (au moins 32 caractères) dans .env')
    return secret.encode('utf-8')


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, ITERATIONS)
    return f'pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}'


def check_password(password: str, encoded: str) -> bool:
    try:
        algorithm, count, salt_hex, reference = encoded.split('$')
        if algorithm != 'pbkdf2_sha256' or not (200_000 <= int(count) <= 1_000_000):
            return False
        digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt_hex), int(count))
        return hmac.compare_digest(digest, bytes.fromhex(reference))
    except (ValueError, TypeError, OverflowError):
        return False


def make_session(user_id: UUID) -> str:
    # Nonce différent à chaque login, en plus de l'ID et de la date d'expiration.
    body = f'{user_id}.{int(time.time()) + COOKIE_AGE}.{secrets.token_urlsafe(12)}'
    encoded = base64.urlsafe_b64encode(body.encode()).decode().rstrip('=')
    signature = hmac.new(_secret(), encoded.encode(), hashlib.sha256).hexdigest()
    return f'{encoded}.{signature}'


def read_session(token: str) -> UUID:
    if len(token) > 2048:
        raise HTTPException(401, detail='Session invalide')
    try:
        encoded, signature = token.split('.', 1)
        expected = hmac.new(_secret(), encoded.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError('Signature invalide')
        data = base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4)).decode()
        user_str, expires, _nonce = data.split('.', 2)
        if int(expires) < time.time():
            raise ValueError('Cookie expiré')
        return UUID(user_str)
    except (ValueError, UnicodeError, TypeError, binascii.Error):
        raise HTTPException(401, detail='Session absente ou expirée') from None


def require_user(request: Request) -> UUID:
    """UUID fiable : cookie signé OU ancien mode local explicite pour migration frontend."""
    token = request.cookies.get(COOKIE_NAME)
    if token:
        user_id = read_session(token)
        with get_connection() as conn:
            exists = conn.execute('SELECT 1 FROM users WHERE user_id=%s', (user_id,)).fetchone()
        if exists:
            return user_id
        raise HTTPException(401, detail='Compte introuvable')

    # TEMPORAIRE : garde les pages existantes opérationnelles avant intégration auth React.
    # À désactiver avec P1_DEV_AUTH=0 dès le branchement de AuthPage/api.js.
    if conf.DEV_AUTH and request.client and request.client.host in ('127.0.0.1', '::1', 'testclient'):
        header = request.headers.get('X-Dev-User-Id')
        if header:
            try:
                return UUID(header)
            except ValueError:
                raise HTTPException(400, detail='X-Dev-User-Id invalide') from None
    raise HTTPException(401, detail='Connecte-toi pour accéder à DressMe')


def cookie_https() -> bool:
    return os.environ.get('DRESSME_COOKIE_SECURE', '0') == '1'
