from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..billing import get_subscription
from ..config import settings
from ..db import get_db
from ..deps import COOKIE, Principal, principal, web_user
from ..models import Invitation, LoginAttempt, User, aware, now
from ..security import (
    SESSION_HOURS,
    hash_password,
    make_session_token,
    new_totp_secret,
    password_problems,
    token_hash,
    totp_uri,
    verify_password,
    verify_totp,
)
from ..services import audit, quota_status, user_apps

router = APIRouter(prefix="/api/auth", tags=["auth"])

MAX_ATTEMPTS = 8
WINDOW = timedelta(minutes=15)


class LoginIn(BaseModel):
    email: EmailStr
    password: str
    totp: str | None = None


def _throttle(db: Session, key: str) -> LoginAttempt:
    row = db.scalar(select(LoginAttempt).where(LoginAttempt.key == key))
    if row is None:
        row = LoginAttempt(key=key, count=0, window_start=now())
        db.add(row)
        db.flush()
    if now() - aware(row.window_start) > WINDOW:
        row.count = 0
        row.window_start = now()
    if row.count >= MAX_ATTEMPTS:
        raise HTTPException(429, "Demasiados intentos. Espera 15 minutos.")
    return row


def set_session(response: Response, user: User, mfa: bool) -> None:
    response.set_cookie(
        COOKIE,
        make_session_token(user.id, user.token_version, mfa),
        max_age=SESSION_HOURS * 3600,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )


def user_view(db: Session, user: User) -> dict:
    sub = get_subscription(db, user.id)
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "status": user.status,
        "plan": user.plan.name if user.plan else None,
        "apps": user_apps(user),
        "totp_enabled": user.totp_enabled,
        "subscription": {
            "status": sub.status,
            "period_end": aware(sub.current_period_end).isoformat() if sub.current_period_end else None,
            "provider": sub.provider,
        },
        "quota": quota_status(db, user),
    }


@router.post("/login")
def login(data: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "?"
    attempt = _throttle(db, "%s|%s" % (data.email.lower(), ip))
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    if user is None or not verify_password(data.password, user.password_hash):
        attempt.count += 1
        db.commit()
        raise HTTPException(401, "Correo o contraseña incorrectos.")
    if user.status == "suspended":
        raise HTTPException(403, "Tu cuenta está suspendida.")
    mfa = False
    if user.totp_enabled:
        if not data.totp:
            db.commit()
            return {"need_totp": True}
        if not verify_totp(user.totp_secret, data.totp):
            attempt.count += 1
            db.commit()
            raise HTTPException(401, "Código de verificación incorrecto.")
        mfa = True
    attempt.count = 0
    user.last_login = now()
    audit(db, "login", user_id=user.id, ip=ip)
    db.commit()
    set_session(response, user, mfa)
    return {"ok": True, "user": user_view(db, user)}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    view = user_view(db, p.user)
    if p.device is not None:
        view["device"] = {"id": p.device.id, "name": p.device.name, "kind": p.device.kind}
    return view


@router.get("/invitation/{token}")
def invitation_info(token: str, db: Session = Depends(get_db)):
    inv = db.scalar(select(Invitation).where(Invitation.token_hash == token_hash(token)))
    if inv is None or inv.used_at is not None or aware(inv.expires_at) < now():
        raise HTTPException(404, "La invitación no existe o expiró.")
    return {"email": inv.email}


class RegisterIn(BaseModel):
    token: str
    name: str
    password: str


@router.post("/register")
def register(data: RegisterIn, response: Response, db: Session = Depends(get_db)):
    inv = db.scalar(select(Invitation).where(Invitation.token_hash == token_hash(data.token)))
    if inv is None or inv.used_at is not None or aware(inv.expires_at) < now():
        raise HTTPException(404, "La invitación no existe o expiró.")
    problems = password_problems(data.password)
    if problems:
        raise HTTPException(400, "La contraseña " + ", ".join(problems) + ".")
    if db.scalar(select(User).where(User.email == inv.email)):
        raise HTTPException(409, "Ya existe una cuenta con ese correo.")
    user = User(email=inv.email, name=data.name.strip()[:120], password_hash=hash_password(data.password),
                role=inv.role, plan_id=inv.plan_id, status="active")
    db.add(user)
    db.flush()
    get_subscription(db, user.id)
    inv.used_at = now()
    audit(db, "user.registered", user_id=user.id)
    db.commit()
    set_session(response, user, False)
    return {"ok": True}


class PasswordIn(BaseModel):
    current: str
    new: str


@router.post("/password")
def change_password(data: PasswordIn, response: Response, p: Principal = Depends(web_user),
                    db: Session = Depends(get_db)):
    if not verify_password(data.current, p.user.password_hash):
        raise HTTPException(400, "La contraseña actual no es correcta.")
    problems = password_problems(data.new)
    if problems:
        raise HTTPException(400, "La contraseña " + ", ".join(problems) + ".")
    p.user.password_hash = hash_password(data.new)
    p.user.token_version += 1  # cierra otras sesiones web
    audit(db, "password.changed", user_id=p.user.id)
    db.commit()
    set_session(response, p.user, p.mfa)
    return {"ok": True}


@router.post("/totp/setup")
def totp_setup(p: Principal = Depends(web_user), db: Session = Depends(get_db)):
    if p.user.totp_enabled:
        raise HTTPException(400, "El segundo factor ya está activo.")
    p.user.totp_secret = new_totp_secret()
    db.commit()
    return {"secret": p.user.totp_secret, "uri": totp_uri(p.user.totp_secret, p.user.email)}


class CodeIn(BaseModel):
    code: str


@router.post("/totp/enable")
def totp_enable(data: CodeIn, response: Response, p: Principal = Depends(web_user),
                db: Session = Depends(get_db)):
    if not p.user.totp_secret or not verify_totp(p.user.totp_secret, data.code):
        raise HTTPException(400, "Código incorrecto. Revisa la hora de tu teléfono.")
    p.user.totp_enabled = True
    audit(db, "totp.enabled", user_id=p.user.id)
    db.commit()
    set_session(response, p.user, True)
    return {"ok": True}
