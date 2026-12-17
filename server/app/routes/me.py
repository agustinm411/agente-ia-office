"""Ajustes del propio usuario: correo conectado, suscripción, cuota."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from .. import billing, mailer
from ..db import get_db
from ..deps import Principal, principal, web_user
from ..models import MailAccount
from ..security import decrypt, encrypt
from ..services import audit, quota_status

router = APIRouter(prefix="/api/me", tags=["me"])


@router.get("/quota")
def quota(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    return quota_status(db, p.user)


class MailIn(BaseModel):
    smtp_host: str = Field(..., max_length=200)
    smtp_port: int = Field(587, ge=1, le=65535)
    security: str = Field("starttls", pattern="^(starttls|ssl)$")
    username: str = Field(..., max_length=254)
    password: str | None = Field(None, max_length=500)
    from_addr: EmailStr
    from_name: str = Field("", max_length=120)


PRESETS = {
    "gmail": {"smtp_host": "smtp.gmail.com", "smtp_port": 587, "security": "starttls",
              "note": "Usa una contraseña de aplicación de Google (requiere verificación en dos pasos)."},
    "outlook": {"smtp_host": "smtp-mail.outlook.com", "smtp_port": 587, "security": "starttls",
                "note": "Outlook.com puede exigir contraseña de aplicación."},
}


@router.get("/mail")
def get_mail(p: Principal = Depends(web_user), db: Session = Depends(get_db)):
    acc = db.get(MailAccount, p.user.id)
    out = {"presets": PRESETS, "account": None}
    if acc:
        out["account"] = {"smtp_host": acc.smtp_host, "smtp_port": acc.smtp_port,
                          "security": acc.security, "username": acc.username,
                          "from_addr": acc.from_addr, "from_name": acc.from_name}
    return out


@router.put("/mail")
def put_mail(data: MailIn, p: Principal = Depends(web_user), db: Session = Depends(get_db)):
    acc = db.get(MailAccount, p.user.id)
    if acc is None:
        if not data.password:
            raise HTTPException(400, "Falta la contraseña.")
        acc = MailAccount(user_id=p.user.id, password_enc=encrypt(data.password),
                          smtp_host=data.smtp_host, username=data.username, from_addr=data.from_addr)
        db.add(acc)
    acc.smtp_host = data.smtp_host.strip()
    acc.smtp_port = data.smtp_port
    acc.security = data.security
    acc.username = data.username.strip()
    acc.from_addr = str(data.from_addr)
    acc.from_name = data.from_name.strip()
    if data.password:
        acc.password_enc = encrypt(data.password)
    audit(db, "mail.connected", user_id=p.user.id, host=acc.smtp_host)
    db.commit()
    return {"ok": True}


@router.delete("/mail")
def delete_mail(p: Principal = Depends(web_user), db: Session = Depends(get_db)):
    acc = db.get(MailAccount, p.user.id)
    if acc:
        db.delete(acc)
        audit(db, "mail.disconnected", user_id=p.user.id)
        db.commit()
    return {"ok": True}


@router.post("/mail/test")
def test_mail(p: Principal = Depends(web_user), db: Session = Depends(get_db)):
    acc = db.get(MailAccount, p.user.id)
    if acc is None:
        raise HTTPException(400, "Primero conecta tu correo.")
    try:
        mailer.send_user_mail(acc, decrypt(acc.password_enc), [acc.from_addr], [],
                              "Prueba del asistente de oficina",
                              "Este es un correo de prueba. La conexión funciona.", [])
    except Exception as exc:
        raise HTTPException(400, "No se pudo enviar: %s" % exc.__class__.__name__)
    return {"ok": True}


@router.post("/subscribe")
def subscribe(p: Principal = Depends(web_user), db: Session = Depends(get_db)):
    """Crea el cobro mensual automático en Mercado Pago y devuelve el enlace."""
    if p.user.plan is None or p.user.plan.price_clp <= 0:
        raise HTTPException(400, "Tu plan no tiene cobro.")
    try:
        url = billing.mp_create_subscription(p.user, p.user.plan)
    except billing.MercadoPagoError as exc:
        raise HTTPException(503, str(exc))
    audit(db, "subscription.checkout", user_id=p.user.id)
    db.commit()
    return {"url": url}
