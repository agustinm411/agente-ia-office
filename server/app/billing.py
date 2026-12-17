"""Suscripciones mensuales en CLP: pagos manuales y Mercado Pago."""

from __future__ import annotations

import calendar
import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import mailer
from .config import settings
from .models import Payment, Plan, Subscription, User, aware, now
from .services import audit, get_config

log = logging.getLogger("ofiagente.billing")


def add_month(dt: datetime) -> datetime:
    year = dt.year + (dt.month // 12)
    month = dt.month % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def get_subscription(db: Session, user_id: int) -> Subscription:
    sub = db.scalar(select(Subscription).where(Subscription.user_id == user_id))
    if sub is None:
        sub = Subscription(user_id=user_id, status="exempt")
        db.add(sub)
        db.flush()
    return sub


def extend_one_month(db: Session, user: User, provider: str) -> datetime:
    sub = get_subscription(db, user.id)
    start = max(now(), aware(sub.current_period_end) or now())
    sub.current_period_end = add_month(start)
    sub.status = "active"
    sub.provider = provider
    sub.last_notice_at = None
    return sub.current_period_end


def validate_payment(db: Session, payment: Payment, admin: User | None) -> Payment:
    if payment.status == "validated":
        return payment
    user = db.get(User, payment.user_id)
    payment.status = "validated"
    payment.validated_by = admin.id if admin else None
    payment.validated_at = now()
    payment.period_end = extend_one_month(db, user, "mercadopago" if payment.method == "mercadopago" else "manual")
    if user.status == "suspended_payment":
        user.status = "active"
    audit(db, "payment.validated", user_id=user.id, actor_id=admin.id if admin else None,
          payment_id=payment.id, amount_clp=payment.amount_clp, method=payment.method)
    return payment


def refresh_statuses(db: Session, at: datetime | None = None) -> dict:
    """Actualiza estados: activa, por vencer, vencida (gracia) y suspendida."""
    at = at or now()
    cfg = get_config(db)
    notice = timedelta(days=int(cfg["expiring_notice_days"]))
    grace = timedelta(days=int(cfg["grace_days"]))
    changed = {"expiring": 0, "expired": 0, "suspended": 0}
    subs = db.scalars(select(Subscription).where(Subscription.status != "exempt")).all()
    for sub in subs:
        end = aware(sub.current_period_end)
        if end is None:
            continue
        user = db.get(User, sub.user_id)
        if at < end - notice:
            new = "active"
        elif at < end:
            new = "expiring"
        elif at < end + grace:
            new = "expired"
        else:
            new = "suspended"
        if new != sub.status:
            sub.status = new
            if new in changed:
                changed[new] += 1
            audit(db, "subscription.%s" % new, user_id=sub.user_id, period_end=end.isoformat())
            if new in ("expiring", "expired", "suspended"):
                _notify(user, new, end, grace)
                sub.last_notice_at = at
    return changed


def _notify(user: User, status: str, end: datetime, grace: timedelta) -> None:
    fecha = end.astimezone(timezone.utc).strftime("%d-%m-%Y")
    if status == "expiring":
        subject = "Tu suscripción vence pronto"
        body = (
            "Hola %s:\n\nTu suscripción vence el %s. Para no perder el servicio, "
            "renueva tu pago antes de esa fecha.\n" % (user.name or user.email, fecha)
        )
    elif status == "expired":
        subject = "Tu suscripción venció"
        body = (
            "Hola %s:\n\nTu suscripción venció el %s. Tienes %d días de gracia antes "
            "de que se suspenda el servicio.\n" % (user.name or user.email, fecha, grace.days)
        )
    else:
        subject = "Servicio suspendido por falta de pago"
        body = (
            "Hola %s:\n\nSuspendimos el servicio porque no registramos tu pago. Se "
            "reactiva apenas se confirme.\n" % (user.name or user.email)
        )
    mailer.send_system(user.email, subject, body + "\n%s\n" % settings.public_url)


# ------------------------------------------------------------- Mercado Pago
class MercadoPagoError(Exception):
    pass


def _mp_headers() -> dict:
    if not settings.mp_access_token:
        raise MercadoPagoError("Mercado Pago no está configurado.")
    return {"Authorization": "Bearer %s" % settings.mp_access_token}


def mp_create_subscription(user: User, plan: Plan) -> str:
    """Crea una suscripción (preapproval) y devuelve el enlace de pago."""
    body = {
        "reason": "Suscripción %s" % plan.name,
        "external_reference": "user:%d" % user.id,
        "payer_email": user.email,
        "back_url": settings.public_url.rstrip("/") + "/cuenta",
        "auto_recurring": {
            "frequency": 1,
            "frequency_type": "months",
            "transaction_amount": plan.price_clp,
            "currency_id": "CLP",
        },
        "status": "pending",
    }
    r = httpx.post(settings.mp_api_base + "/preapproval", json=body, headers=_mp_headers(), timeout=20)
    if r.status_code >= 300:
        raise MercadoPagoError("Mercado Pago respondió %s" % r.status_code)
    data = r.json()
    return data.get("init_point") or data.get("sandbox_init_point") or ""


def mp_verify_signature(x_signature: str, x_request_id: str, data_id: str) -> bool:
    """Valida la firma x-signature de las notificaciones de Mercado Pago."""
    if not settings.mp_webhook_secret:
        return False
    parts = dict(
        p.strip().split("=", 1) for p in (x_signature or "").split(",") if "=" in p
    )
    ts, v1 = parts.get("ts"), parts.get("v1")
    if not ts or not v1:
        return False
    manifest = "id:%s;request-id:%s;ts:%s;" % (str(data_id).lower(), x_request_id or "", ts)
    expected = hmac.new(settings.mp_webhook_secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, v1)


def mp_fetch_payment(kind: str, data_id: str) -> dict:
    path = "/authorized_payments/%s" % data_id if kind == "subscription_authorized_payment" else "/v1/payments/%s" % data_id
    r = httpx.get(settings.mp_api_base + path, headers=_mp_headers(), timeout=20)
    if r.status_code >= 300:
        raise MercadoPagoError("No se pudo consultar el pago (%s)" % r.status_code)
    return r.json()


def mp_handle_notification(db: Session, kind: str, data_id: str) -> str:
    """Registra un pago aprobado de Mercado Pago (idempotente)."""
    if kind not in ("payment", "subscription_authorized_payment"):
        return "ignorado"
    info = mp_fetch_payment(kind, data_id)
    status = info.get("status") or (info.get("payment") or {}).get("status")
    if status not in ("approved", "processed"):
        return "estado %s" % status
    ref = info.get("external_reference") or ""
    if not ref.startswith("user:"):
        return "sin referencia"
    user = db.get(User, int(ref.split(":", 1)[1]))
    if user is None:
        return "usuario no existe"
    external_id = "mp:%s:%s" % (kind, data_id)
    if db.scalar(select(Payment).where(Payment.external_id == external_id)):
        return "duplicado"
    amount = info.get("transaction_amount") or info.get("amount") or 0
    payment = Payment(
        user_id=user.id, amount_clp=int(amount), method="mercadopago",
        reference=str(data_id), external_id=external_id, status="pending",
    )
    db.add(payment)
    db.flush()
    validate_payment(db, payment, None)
    return "validado"
