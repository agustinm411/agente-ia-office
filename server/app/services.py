"""Reglas de negocio: configuración global, bitácora, apps, cuotas y costos."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import DEFAULT_GLOBAL_CONFIG, settings
from .models import (
    AuditLog,
    GlobalSetting,
    Plan,
    QuotaAdjustment,
    RequestLog,
    Subscription,
    User,
)

try:
    from ofiagente_core.catalog import USER_APPS
except ImportError:  # pragma: no cover
    USER_APPS = ("writer", "calc", "impress", "base", "email")


class QuotaError(Exception):
    pass


def month_key(dt: datetime | None = None) -> str:
    dt = dt or datetime.now(timezone.utc)
    return dt.strftime("%Y-%m")


# ------------------------------------------------------------ configuración
def get_config(db: Session) -> dict:
    row = db.get(GlobalSetting, "global")
    cfg = dict(DEFAULT_GLOBAL_CONFIG)
    if row:
        cfg.update(row.value or {})
    if not cfg.get("model"):
        cfg["model"] = settings.default_model
    return cfg


ALLOWED_CONFIG_KEYS = set(DEFAULT_GLOBAL_CONFIG)


def update_config(db: Session, changes: dict) -> dict:
    row = db.get(GlobalSetting, "global")
    current = dict(row.value) if row else {}
    for key, value in changes.items():
        if key in ALLOWED_CONFIG_KEYS:
            current[key] = value
    if row:
        row.value = current
    else:
        db.add(GlobalSetting(key="global", value=current))
    db.flush()
    return get_config(db)


# ----------------------------------------------------------------- bitácora
def audit(db: Session, kind: str, user_id: int | None = None, actor_id: int | None = None, **detail):
    db.add(AuditLog(kind=kind, user_id=user_id, actor_id=actor_id, detail=detail))


# --------------------------------------------------------------------- apps
def user_apps(user: User) -> list[str]:
    if user.apps_override is not None:
        apps = user.apps_override
    elif user.plan is not None:
        apps = user.plan.apps or []
    else:
        apps = []
    return [a for a in apps if a in USER_APPS]


# ------------------------------------------------------------------ cuotas
def used_requests(db: Session, user_id: int, month: str | None = None) -> int:
    month = month or month_key()
    return db.scalar(
        select(func.count(RequestLog.id)).where(
            RequestLog.user_id == user_id, RequestLog.month == month
        )
    ) or 0


def extra_requests(db: Session, user_id: int, month: str | None = None) -> int:
    month = month or month_key()
    return db.scalar(
        select(func.coalesce(func.sum(QuotaAdjustment.extra_requests), 0)).where(
            QuotaAdjustment.user_id == user_id, QuotaAdjustment.month == month
        )
    ) or 0


def month_spend_usd(db: Session, month: str | None = None) -> float:
    month = month or month_key()
    return float(
        db.scalar(select(func.coalesce(func.sum(RequestLog.cost_usd), 0.0)).where(RequestLog.month == month))
        or 0.0
    )


def quota_status(db: Session, user: User) -> dict:
    cfg = get_config(db)
    base = user.plan.monthly_requests if user.plan else 0
    extra = extra_requests(db, user.id)
    limit = base + extra
    used = used_requests(db, user.id)
    ratio = (used / limit) if limit else 1.0
    return {
        "month": month_key(),
        "limit": limit,
        "plan_requests": base,
        "extra_requests": extra,
        "used": used,
        "remaining": max(0, limit - used),
        "alert": ratio >= cfg["alert_ratio"] and used < limit,
        "blocked": used >= limit,
    }


def subscription_ok(db: Session, user: User) -> tuple[bool, str]:
    sub = db.scalar(select(Subscription).where(Subscription.user_id == user.id))
    if sub is None or sub.status in ("exempt", "active", "expiring", "expired"):
        # "expired" sigue funcionando durante los días de gracia
        return True, ""
    return False, "Tu suscripción está suspendida por falta de pago."


def check_can_request(db: Session, user: User) -> dict:
    """Lanza QuotaError si el usuario no puede hacer otra petición."""
    if user.status != "active":
        raise QuotaError("Tu cuenta está suspendida. Contacta al administrador.")
    ok, msg = subscription_ok(db, user)
    if not ok:
        raise QuotaError(msg)
    cfg = get_config(db)
    if month_spend_usd(db) >= float(cfg["monthly_spend_limit_usd"]):
        raise QuotaError(
            "El servicio alcanzó su límite de gasto mensual. Inténtalo más tarde o "
            "avisa al administrador."
        )
    status = quota_status(db, user)
    if status["blocked"]:
        raise QuotaError(
            "Llegaste al 100 %% de tus peticiones de este mes (%d de %d). La cuota "
            "se renueva el próximo mes." % (status["used"], status["limit"])
        )
    return status


def add_usage(db: Session, request: RequestLog, usage, cfg: dict) -> None:
    """Suma los tokens de una llamada al modelo y su costo en USD."""
    inp = int(getattr(usage, "input_tokens", 0) or 0)
    out = int(getattr(usage, "output_tokens", 0) or 0)
    cr = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    cw = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
    request.input_tokens += inp
    request.output_tokens += out
    request.cache_read_tokens += cr
    request.cache_write_tokens += cw
    request.api_calls += 1
    request.cost_usd += (
        inp * cfg["price_input"]
        + out * cfg["price_output"]
        + cr * cfg["price_cache_read"]
        + cw * cfg["price_cache_write"]
    ) / 1_000_000


def ensure_default_plans(db: Session) -> None:
    if db.scalar(select(func.count(Plan.id))):
        return
    db.add_all(
        [
            Plan(name="Invitado", price_clp=0, monthly_requests=300,
                 apps=["writer", "calc", "impress", "base", "email"]),
            Plan(name="Hogar Básico", price_clp=4990, monthly_requests=150,
                 apps=["writer", "calc", "impress"]),
            Plan(name="Hogar Completo", price_clp=9990, monthly_requests=400,
                 apps=["writer", "calc", "impress", "base", "email"]),
        ]
    )
    db.flush()
