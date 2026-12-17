"""Contraseñas, tokens, segundo factor (TOTP) y cifrado en reposo."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

from .config import settings

_ph = PasswordHasher()
SESSION_HOURS = 12


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    if not hashed:
        return False
    try:
        return _ph.verify(hashed, password)
    except (VerificationError, InvalidHashError):
        return False


def password_problems(password: str) -> list[str]:
    problems = []
    if len(password) < 10:
        problems.append("debe tener al menos 10 caracteres")
    if password.lower() == password or password.upper() == password:
        problems.append("debe combinar mayúsculas y minúsculas")
    if not any(ch.isdigit() for ch in password):
        problems.append("debe incluir al menos un número")
    return problems


def random_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> str:
    """Los tokens se guardan solo como hash (si roban la base, no sirven)."""
    return hashlib.sha256((settings.secret_key + ":" + token).encode()).hexdigest()


# --------------------------------------------------------------------- JWT
def make_session_token(user_id: int, token_version: int, mfa: bool) -> str:
    payload = {
        "sub": str(user_id),
        "ver": token_version,
        "mfa": mfa,
        "exp": datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS),
        "iat": datetime.now(timezone.utc),
        "typ": "session",
    }
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


VERIFY_HOURS = 48


def make_verify_token(user_id: int, token_version: int, email: str) -> str:
    """Enlace de confirmación de correo (firmado, caduca en 48 h)."""
    payload = {
        "sub": str(user_id), "ver": token_version, "email": email, "typ": "verify",
        "exp": datetime.now(timezone.utc) + timedelta(hours=VERIFY_HOURS),
    }
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


def read_verify_token(token: str) -> dict | None:
    try:
        data = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return data if data.get("typ") == "verify" else None


def read_session_token(token: str) -> dict | None:
    try:
        data = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    if data.get("typ") != "session":
        return None
    return data


# --------------------------------------------------------------------- TOTP
def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp_uri(secret: str, email: str, issuer: str = "OfiAgente") -> str:
    return "otpauth://totp/%s:%s?secret=%s&issuer=%s&digits=6&period=30" % (
        quote(issuer), quote(email), secret, quote(issuer)
    )


def _totp_at(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return "%06d" % code


def totp_now(secret: str, at: float | None = None) -> str:
    return _totp_at(secret, int((at or time.time()) // 30))


def verify_totp(secret: str, code: str, window: int = 1) -> bool:
    code = (code or "").strip().replace(" ", "")
    if not code.isdigit() or len(code) != 6:
        return False
    counter = int(time.time() // 30)
    return any(
        hmac.compare_digest(_totp_at(secret, counter + d), code) for d in range(-window, window + 1)
    )


# ------------------------------------------------------------------ cifrado
def _fernet() -> Fernet:
    key = hashlib.sha256(("fernet:" + settings.secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise ValueError("No se pudo descifrar (¿cambió OFIAGENTE_SECRET_KEY?)")


def user_code() -> str:
    """Código corto legible para vincular equipos: ABCD-2345 (sin 0/O/1/I)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    raw = "".join(secrets.choice(alphabet) for _ in range(8))
    return raw[:4] + "-" + raw[4:]
