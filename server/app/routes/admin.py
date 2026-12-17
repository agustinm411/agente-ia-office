"""Panel de control del administrador."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import billing, mailer
from ..config import settings
from ..db import get_db
from ..deps import Principal, admin
from ..models import (
    AuditLog,
    Device,
    Invitation,
    Payment,
    Plan,
    QuotaAdjustment,
    RequestLog,
    Subscription,
    User,
    aware,
    now,
)
from ..security import random_token, token_hash
from ..services import (
    USER_APPS,
    audit,
    get_config,
    month_key,
    quota_status,
    update_config,
    user_apps,
)
from .devices import device_view

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _iso(dt):
    return aware(dt).isoformat() if dt else None


# ------------------------------------------------------------------ usuarios
def _user_row(db: Session, u: User) -> dict:
    sub = billing.get_subscription(db, u.id)
    return {
        "id": u.id, "email": u.email, "name": u.name, "role": u.role, "status": u.status,
        "plan_id": u.plan_id, "plan": u.plan.name if u.plan else None,
        "apps": user_apps(u), "apps_override": u.apps_override,
        "subscription": {"status": sub.status, "period_end": _iso(sub.current_period_end),
                         "provider": sub.provider},
        "quota": quota_status(db, u),
        "created_at": _iso(u.created_at), "last_login": _iso(u.last_login),
    }


@router.get("/users")
def list_users(p: Principal = Depends(admin), db: Session = Depends(get_db)):
    users = db.scalars(select(User).order_by(User.id)).all()
    invites = db.scalars(select(Invitation).where(Invitation.used_at.is_(None))
                         .order_by(Invitation.id.desc())).all()
    return {
        "users": [_user_row(db, u) for u in users],
        "invitations": [
            {"id": i.id, "email": i.email, "plan_id": i.plan_id, "expires_at": _iso(i.expires_at),
             "expired": aware(i.expires_at) < now()} for i in invites
        ],
        "apps": list(USER_APPS),
    }


class InviteIn(BaseModel):
    email: EmailStr
    plan_id: int | None = None
    role: str = Field("user", pattern="^(user|admin)$")
    send_email: bool = True


@router.post("/invitations")
def invite(data: InviteIn, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    email = str(data.email).lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Ya existe un usuario con ese correo.")
    if data.plan_id is not None and db.get(Plan, data.plan_id) is None:
        raise HTTPException(400, "Plan no existe.")
    token = random_token()
    inv = Invitation(email=email, token_hash=token_hash(token), plan_id=data.plan_id, role=data.role,
                     expires_at=now() + timedelta(days=7), created_by=p.user.id)
    db.add(inv)
    audit(db, "user.invited", actor_id=p.user.id, email=email)
    db.commit()
    link = settings.public_url.rstrip("/") + "/registro?token=" + token
    sent = False
    if data.send_email:
        sent = mailer.send_system(email, "Invitación al asistente de oficina",
                                  "Hola:\n\nTe invitaron a usar el asistente de IA para LibreOffice.\n"
                                  "Crea tu cuenta en este enlace (válido 7 días):\n\n%s\n" % link)
    return {"ok": True, "link": link, "email_sent": sent}


@router.delete("/invitations/{inv_id}")
def delete_invitation(inv_id: int, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    inv = db.get(Invitation, inv_id)
    if inv:
        db.delete(inv)
        db.commit()
    return {"ok": True}


class UserPatch(BaseModel):
    name: str | None = None
    status: str | None = Field(None, pattern="^(active|suspended|pending|unverified)$")
    plan_id: int | None = None
    apps_override: list[str] | None = None
    clear_apps_override: bool = False
    role: str | None = Field(None, pattern="^(user|admin)$")


@router.patch("/users/{user_id}")
def patch_user(user_id: int, data: UserPatch, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "Usuario no encontrado.")
    changes = data.model_dump(exclude_unset=True)
    if u.id == p.user.id and (data.status in ("suspended", "pending") or data.role == "user"):
        raise HTTPException(400, "No puedes suspenderte ni quitarte el rol de administrador.")
    if data.name is not None:
        u.name = data.name[:120]
    if data.status is not None:
        approved = u.status == "pending" and data.status == "active"
        u.status = data.status
        if data.status != "active":
            u.token_version += 1
        if approved:
            mailer.send_system(u.email, "Tu cuenta fue aprobada",
                        "Hola %s:\n\nEl administrador aprobó tu cuenta. Ya puedes entrar en %s/login\n"
                        % (u.name or "", settings.public_url.rstrip("/")))
    if "plan_id" in changes:
        if data.plan_id is not None and db.get(Plan, data.plan_id) is None:
            raise HTTPException(400, "Plan no existe.")
        u.plan_id = data.plan_id
    if data.apps_override is not None:
        bad = [a for a in data.apps_override if a not in USER_APPS]
        if bad:
            raise HTTPException(400, "Apps desconocidas: %s" % ", ".join(bad))
        u.apps_override = data.apps_override
    if data.clear_apps_override:
        u.apps_override = None
    if data.role is not None:
        u.role = data.role
    audit(db, "user.updated", user_id=u.id, actor_id=p.user.id, changes=changes)
    db.commit()
    db.refresh(u)
    return _user_row(db, u)


@router.delete("/users/{user_id}")
def delete_user(user_id: int, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    """Elimina la cuenta: anonimiza datos personales y revoca equipos.

    Se conserva el registro de consumo (para cuadrar costos) sin datos personales.
    """
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "Usuario no encontrado.")
    if u.id == p.user.id:
        raise HTTPException(400, "No puedes eliminar tu propia cuenta.")
    from ..models import Attachment, Conversation, MailAccount, Turn

    for d in db.scalars(select(Device).where(Device.user_id == u.id)):
        d.revoked_at = d.revoked_at or now()
    acc = db.get(MailAccount, u.id)
    if acc:
        db.delete(acc)
    for a in db.scalars(select(Attachment).where(Attachment.user_id == u.id)):
        db.delete(a)
    for c in db.scalars(select(Conversation).where(Conversation.user_id == u.id)):
        c.messages = []
        c.title = ""
    for t in db.scalars(select(Turn).where(Turn.user_id == u.id)):
        t.user_text = ""
        t.final_text = ""
        t.pending = []
        t.progress = []
        if t.status not in ("done", "error", "cancelled"):
            t.status = "cancelled"
    u.email = "eliminado-%d@invalid" % u.id
    u.name = ""
    u.password_hash = ""
    u.status = "suspended"
    u.totp_secret = None
    u.token_version += 1
    audit(db, "user.deleted", user_id=u.id, actor_id=p.user.id)
    db.commit()
    return {"ok": True}


# -------------------------------------------------------------------- planes
class PlanIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    price_clp: int = Field(..., ge=0)
    monthly_requests: int = Field(..., ge=0)
    apps: list[str]
    active: bool = True


def _plan_view(pl: Plan, db: Session) -> dict:
    users = db.scalar(select(func.count(User.id)).where(User.plan_id == pl.id)) or 0
    return {"id": pl.id, "name": pl.name, "price_clp": pl.price_clp,
            "monthly_requests": pl.monthly_requests, "apps": pl.apps, "active": pl.active,
            "users": users}


@router.get("/plans")
def list_plans(p: Principal = Depends(admin), db: Session = Depends(get_db)):
    return {"plans": [_plan_view(pl, db) for pl in db.scalars(select(Plan).order_by(Plan.id))],
            "apps": list(USER_APPS)}


def _check_apps(apps):
    bad = [a for a in apps if a not in USER_APPS]
    if bad:
        raise HTTPException(400, "Apps desconocidas: %s" % ", ".join(bad))


@router.post("/plans")
def create_plan(data: PlanIn, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    _check_apps(data.apps)
    if db.scalar(select(Plan).where(Plan.name == data.name)):
        raise HTTPException(409, "Ya existe un plan con ese nombre.")
    pl = Plan(**data.model_dump())
    db.add(pl)
    audit(db, "plan.created", actor_id=p.user.id, name=data.name)
    db.commit()
    return _plan_view(pl, db)


@router.put("/plans/{plan_id}")
def update_plan(plan_id: int, data: PlanIn, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    _check_apps(data.apps)
    pl = db.get(Plan, plan_id)
    if pl is None:
        raise HTTPException(404, "Plan no encontrado.")
    for k, v in data.model_dump().items():
        setattr(pl, k, v)
    audit(db, "plan.updated", actor_id=p.user.id, plan_id=plan_id)
    db.commit()
    return _plan_view(pl, db)


@router.delete("/plans/{plan_id}")
def delete_plan(plan_id: int, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    pl = db.get(Plan, plan_id)
    if pl is None:
        raise HTTPException(404, "Plan no encontrado.")
    if db.scalar(select(func.count(User.id)).where(User.plan_id == plan_id)):
        raise HTTPException(409, "Hay usuarios con este plan. Cámbialos o desactiva el plan.")
    db.delete(pl)
    audit(db, "plan.deleted", actor_id=p.user.id, plan_id=plan_id)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------- ajustes de cuota
class AdjustIn(BaseModel):
    extra_requests: int = Field(..., ge=-100000, le=100000)
    reason: str = Field("", max_length=200)


@router.post("/users/{user_id}/adjustments")
def adjust(user_id: int, data: AdjustIn, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "Usuario no encontrado.")
    db.add(QuotaAdjustment(user_id=u.id, month=month_key(), extra_requests=data.extra_requests,
                           reason=data.reason, created_by=p.user.id))
    audit(db, "quota.adjusted", user_id=u.id, actor_id=p.user.id, extra=data.extra_requests,
          reason=data.reason)
    db.commit()
    return quota_status(db, u)


# --------------------------------------------------------------------- pagos
def _payment_view(pay: Payment, db: Session) -> dict:
    u = db.get(User, pay.user_id)
    return {"id": pay.id, "user_id": pay.user_id, "email": u.email if u else "",
            "amount_clp": pay.amount_clp, "method": pay.method, "paid_at": _iso(pay.paid_at),
            "reference": pay.reference, "status": pay.status, "has_receipt": pay.receipt_data is not None,
            "receipt_name": pay.receipt_name, "period_end": _iso(pay.period_end),
            "validated_at": _iso(pay.validated_at)}


@router.get("/payments")
def list_payments(p: Principal = Depends(admin), db: Session = Depends(get_db)):
    pays = db.scalars(select(Payment).order_by(Payment.id.desc()).limit(500)).all()
    subs = db.scalars(select(Subscription)).all()
    return {
        "payments": [_payment_view(x, db) for x in pays],
        "subscriptions": [
            {"user_id": s.user_id, "email": db.get(User, s.user_id).email, "status": s.status,
             "period_end": _iso(s.current_period_end), "provider": s.provider} for s in subs
        ],
    }


class PaymentIn(BaseModel):
    user_id: int
    amount_clp: int = Field(..., gt=0)
    method: str = Field(..., pattern="^(transferencia|efectivo)$")
    paid_at: datetime | None = None
    reference: str = Field("", max_length=200)
    receipt_name: str | None = Field(None, max_length=200)
    receipt_base64: str | None = None
    validate_now: bool = False


@router.post("/payments")
def register_payment(data: PaymentIn, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    if db.get(User, data.user_id) is None:
        raise HTTPException(404, "Usuario no encontrado.")
    receipt = None
    if data.receipt_base64:
        try:
            receipt = base64.b64decode(data.receipt_base64, validate=True)
        except Exception:
            raise HTTPException(400, "Comprobante no válido.")
        if len(receipt) > 5 * 1024 * 1024:
            raise HTTPException(413, "El comprobante supera 5 MB.")
    pay = Payment(user_id=data.user_id, amount_clp=data.amount_clp, method=data.method,
                  paid_at=data.paid_at or now(), reference=data.reference,
                  receipt_name=data.receipt_name, receipt_data=receipt, status="pending")
    db.add(pay)
    db.flush()
    audit(db, "payment.registered", user_id=data.user_id, actor_id=p.user.id, payment_id=pay.id,
          amount_clp=data.amount_clp, method=data.method)
    if data.validate_now:
        billing.validate_payment(db, pay, p.user)
    db.commit()
    return _payment_view(pay, db)


@router.post("/payments/{payment_id}/validate")
def validate(payment_id: int, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    pay = db.get(Payment, payment_id)
    if pay is None:
        raise HTTPException(404, "Pago no encontrado.")
    if pay.status == "rejected":
        raise HTTPException(409, "El pago fue rechazado.")
    billing.validate_payment(db, pay, p.user)
    db.commit()
    return _payment_view(pay, db)


@router.post("/payments/{payment_id}/reject")
def reject(payment_id: int, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    pay = db.get(Payment, payment_id)
    if pay is None:
        raise HTTPException(404, "Pago no encontrado.")
    if pay.status == "validated":
        raise HTTPException(409, "El pago ya fue validado.")
    pay.status = "rejected"
    audit(db, "payment.rejected", user_id=pay.user_id, actor_id=p.user.id, payment_id=pay.id)
    db.commit()
    return _payment_view(pay, db)


@router.get("/payments/{payment_id}/receipt")
def receipt(payment_id: int, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    pay = db.get(Payment, payment_id)
    if pay is None or pay.receipt_data is None:
        raise HTTPException(404, "Sin comprobante.")
    name = (pay.receipt_name or "comprobante").replace('"', "")
    return Response(pay.receipt_data, media_type="application/octet-stream",
                    headers={"Content-Disposition": 'attachment; filename="%s"' % name})


class SubscriptionPatch(BaseModel):
    billing: str = Field(..., pattern="^(exempt|paid)$")
    period_end: datetime | None = None


@router.patch("/users/{user_id}/subscription")
def patch_subscription(user_id: int, data: SubscriptionPatch, p: Principal = Depends(admin),
                       db: Session = Depends(get_db)):
    if db.get(User, user_id) is None:
        raise HTTPException(404, "Usuario no encontrado.")
    sub = billing.get_subscription(db, user_id)
    if data.billing == "exempt":
        sub.status = "exempt"
    else:
        sub.current_period_end = data.period_end or sub.current_period_end or now()
        sub.status = "active"
        billing.refresh_statuses(db)
    audit(db, "subscription.updated", user_id=user_id, actor_id=p.user.id, billing=data.billing)
    db.commit()
    return {"status": sub.status, "period_end": _iso(sub.current_period_end)}


@router.post("/subscriptions/refresh")
def refresh(p: Principal = Depends(admin), db: Session = Depends(get_db)):
    changed = billing.refresh_statuses(db)
    db.commit()
    return changed


# ------------------------------------------------------------------- consumo
@router.get("/usage")
def usage(month: str | None = None, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    month = month or month_key()
    cfg = get_config(db)
    rows = db.execute(
        select(RequestLog.user_id, func.count(RequestLog.id), func.sum(RequestLog.cost_usd),
               func.sum(RequestLog.input_tokens), func.sum(RequestLog.output_tokens),
               func.sum(RequestLog.cache_read_tokens))
        .where(RequestLog.month == month).group_by(RequestLog.user_id)
    ).all()
    out = []
    total_cost = 0.0
    total_req = 0
    for user_id, count, cost, tin, tout, tcache in rows:
        u = db.get(User, user_id)
        cost = float(cost or 0)
        total_cost += cost
        total_req += count
        out.append({"user_id": user_id, "email": u.email if u else "", "requests": count,
                    "cost_usd": round(cost, 4), "cost_clp": round(cost * cfg["usd_to_clp"]),
                    "input_tokens": int(tin or 0), "output_tokens": int(tout or 0),
                    "cache_read_tokens": int(tcache or 0),
                    "cost_per_request_usd": round(cost / count, 4) if count else 0})
    out.sort(key=lambda r: r["cost_usd"], reverse=True)
    months = [m for (m,) in db.execute(select(RequestLog.month).distinct().order_by(RequestLog.month.desc()))]
    return {"month": month, "months": months, "users": out, "total_requests": total_req,
            "total_cost_usd": round(total_cost, 4),
            "total_cost_clp": round(total_cost * cfg["usd_to_clp"]),
            "spend_limit_usd": cfg["monthly_spend_limit_usd"]}


# -------------------------------------------------------------- dispositivos
@router.get("/devices")
def devices(p: Principal = Depends(admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Device).order_by(Device.id.desc())).all()
    out = []
    for d in rows:
        v = device_view(d)
        v["email"] = d.user.email
        out.append(v)
    return {"devices": out}


@router.post("/devices/{device_id}/revoke")
def revoke_device(device_id: int, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    d = db.get(Device, device_id)
    if d is None:
        raise HTTPException(404, "Equipo no encontrado.")
    d.revoked_at = now()
    audit(db, "device.revoked", user_id=d.user_id, actor_id=p.user.id, device_id=d.id)
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ bitácora
@router.get("/audit")
def audit_log(user_id: int | None = None, kind: str | None = None, before_id: int | None = None,
              limit: int = 100, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(max(1, min(limit, 500)))
    if user_id:
        q = q.where(AuditLog.user_id == user_id)
    if kind:
        q = q.where(AuditLog.kind.like(kind + "%"))
    if before_id:
        q = q.where(AuditLog.id < before_id)
    rows = db.scalars(q).all()
    emails = {u.id: u.email for u in db.scalars(select(User))}
    return {"entries": [
        {"id": r.id, "kind": r.kind, "user": emails.get(r.user_id), "actor": emails.get(r.actor_id),
         "detail": r.detail, "created_at": _iso(r.created_at)} for r in rows
    ]}


# ------------------------------------------------------------- configuración
@router.get("/config")
def get_cfg(p: Principal = Depends(admin), db: Session = Depends(get_db)):
    return dict(get_config(db), system_mail_enabled=mailer.system_mail_enabled())


class ConfigIn(BaseModel):
    model: str | None = Field(None, max_length=80)
    effort: str | None = Field(None, pattern="^(low|medium|high|xhigh|max)$")
    monthly_spend_limit_usd: float | None = Field(None, ge=0)
    confirm_kinds: list[str] | None = None
    max_message_chars: int | None = Field(None, ge=100, le=200000)
    max_tool_iterations: int | None = Field(None, ge=1, le=100)
    max_tokens: int | None = Field(None, ge=1024, le=64000)
    price_input: float | None = Field(None, ge=0)
    price_output: float | None = Field(None, ge=0)
    price_cache_read: float | None = Field(None, ge=0)
    price_cache_write: float | None = Field(None, ge=0)
    usd_to_clp: float | None = Field(None, gt=0)
    alert_ratio: float | None = Field(None, gt=0, lt=1)
    grace_days: int | None = Field(None, ge=0, le=60)
    expiring_notice_days: int | None = Field(None, ge=0, le=60)
    signup_mode: str | None = Field(None, pattern="^(invite|open|approval)$")
    signup_plan_id: int | None = Field(None, ge=0)  # 0 = sin plan


@router.put("/config")
def put_cfg(data: ConfigIn, p: Principal = Depends(admin), db: Session = Depends(get_db)):
    changes = data.model_dump(exclude_none=True)
    if "signup_plan_id" in changes:
        if changes["signup_plan_id"] == 0:
            changes["signup_plan_id"] = None
        elif db.get(Plan, changes["signup_plan_id"]) is None:
            raise HTTPException(400, "Plan no existe.")
    if "confirm_kinds" in changes:
        bad = [k for k in changes["confirm_kinds"] if k not in ("send", "delete", "overwrite")]
        if bad:
            raise HTTPException(400, "Tipos de confirmación desconocidos: %s" % ", ".join(bad))
    cfg = update_config(db, changes)
    audit(db, "config.updated", actor_id=p.user.id, changes=changes)
    db.commit()
    return cfg
