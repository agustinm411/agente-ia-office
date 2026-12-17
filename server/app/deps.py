"""Autenticación de peticiones: cookie de sesión (web) o token de dispositivo."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Device, User, now
from .security import read_session_token, token_hash

COOKIE = "ofi_session"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "ofiagente"


@dataclass
class Principal:
    user: User
    device: Device | None = None
    mfa: bool = False

    @property
    def source(self) -> str:
        return "web" if self.device is None else "extension"


def _from_device(db: Session, token: str) -> Principal | None:
    device = db.scalar(select(Device).where(Device.token_hash == token_hash(token)))
    if device is None or device.revoked_at is not None:
        return None
    user = db.get(User, device.user_id)
    if user is None:
        return None
    device.last_seen = now()
    db.commit()
    return Principal(user=user, device=device)


def _from_cookie(request: Request, db: Session) -> Principal | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    data = read_session_token(token)
    if not data:
        return None
    user = db.get(User, int(data["sub"]))
    if user is None or user.token_version != data.get("ver"):
        return None
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        # Protección CSRF: el navegador no envía este encabezado desde otros sitios.
        if request.headers.get(CSRF_HEADER, "").lower() != CSRF_VALUE:
            raise HTTPException(403, "Falta el encabezado de seguridad.")
    return Principal(user=user, mfa=bool(data.get("mfa")))


def optional_principal(request: Request, db: Session = Depends(get_db)) -> Principal | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return _from_device(db, auth[7:].strip())
    return _from_cookie(request, db)


def principal(p: Principal | None = Depends(optional_principal)) -> Principal:
    if p is None:
        raise HTTPException(401, "Inicia sesión.")
    if p.user.status == "suspended":
        raise HTTPException(403, "Tu cuenta está suspendida.")
    if p.user.status != "active":
        raise HTTPException(403, "Tu cuenta aún no está activa.")
    return p


def web_user(p: Principal = Depends(principal)) -> Principal:
    if p.device is not None:
        raise HTTPException(403, "Esta operación solo está disponible en la web.")
    return p


def device_principal(p: Principal = Depends(principal)) -> Principal:
    if p.device is None:
        raise HTTPException(403, "Solo para equipos vinculados.")
    return p


def admin(p: Principal = Depends(web_user)) -> Principal:
    if p.user.role != "admin":
        raise HTTPException(403, "Solo para el administrador.")
    if not p.user.totp_enabled:
        raise HTTPException(403, "Configura el segundo factor (TOTP) antes de usar el panel.")
    if not p.mfa:
        raise HTTPException(403, "Vuelve a iniciar sesión con tu código de segundo factor.")
    return p
