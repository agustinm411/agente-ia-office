"""Vinculación de equipos (agente local y extensión) sin pasos manuales.

Flujo: el equipo pide un código, abre el navegador en /vincular?codigo=XXXX,
la persona (ya con sesión) pulsa "Autorizar" y el equipo recibe su token.
"""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import Principal, device_principal, web_user
from ..models import Device, DeviceCode, aware, now
from ..security import random_token, token_hash, user_code
from ..services import audit

router = APIRouter(prefix="/api/devices", tags=["devices"])

CODE_TTL = timedelta(minutes=15)


class StartIn(BaseModel):
    kind: str = Field("agent", pattern="^(agent|extension)$")
    name: str = Field("", max_length=120)
    os: str = Field("", max_length=80)
    lo_version: str = Field("", max_length=40)
    agent_version: str = Field("", max_length=40)


@router.post("/start")
def start(data: StartIn, db: Session = Depends(get_db)):
    device_code = random_token()
    code = user_code()
    db.add(DeviceCode(device_code_hash=token_hash(device_code), user_code=code,
                      info=data.model_dump(), expires_at=now() + CODE_TTL))
    db.commit()
    base = settings.public_url.rstrip("/")
    return {
        "device_code": device_code,
        "user_code": code,
        "verification_uri": base + "/vincular",
        "verification_uri_complete": base + "/vincular?codigo=" + code,
        "interval": 3,
        "expires_in": int(CODE_TTL.total_seconds()),
    }


class TokenIn(BaseModel):
    device_code: str


@router.post("/token")
def token(data: TokenIn, db: Session = Depends(get_db)):
    dc = db.scalar(select(DeviceCode).where(DeviceCode.device_code_hash == token_hash(data.device_code)))
    if dc is None or aware(dc.expires_at) < now():
        raise HTTPException(410, "El código expiró. Vuelve a vincular.")
    if dc.status == "pending":
        raise HTTPException(428, "Esperando autorización.")
    if dc.status == "denied":
        raise HTTPException(403, "La vinculación fue rechazada.")
    if dc.status != "approved":
        raise HTTPException(410, "Este código ya se usó.")
    secret = "dev_" + random_token()
    info = dc.info or {}
    device = Device(user_id=dc.user_id, kind=info.get("kind", "agent"), name=info.get("name", ""),
                    os=info.get("os", ""), lo_version=info.get("lo_version", ""),
                    agent_version=info.get("agent_version", ""), token_hash=token_hash(secret),
                    last_seen=now())
    db.add(device)
    dc.status = "consumed"
    db.flush()
    audit(db, "device.linked", user_id=dc.user_id, device_id=device.id, device_kind=device.kind,
          os=device.os, name=device.name)
    db.commit()
    return {"token": secret, "device_id": device.id, "email": device.user.email}


def _lookup(db: Session, code: str) -> DeviceCode:
    code = (code or "").strip().upper().replace(" ", "")
    if len(code) == 8:
        code = code[:4] + "-" + code[4:]
    dc = db.scalar(select(DeviceCode).where(DeviceCode.user_code == code))
    if dc is None or aware(dc.expires_at) < now() or dc.status != "pending":
        raise HTTPException(404, "El código no existe o expiró.")
    return dc


@router.get("/lookup")
def lookup(code: str, p: Principal = Depends(web_user), db: Session = Depends(get_db)):
    dc = _lookup(db, code)
    return {"user_code": dc.user_code, "info": dc.info}


class ApproveIn(BaseModel):
    user_code: str
    approve: bool


@router.post("/approve")
def approve(data: ApproveIn, p: Principal = Depends(web_user), db: Session = Depends(get_db)):
    dc = _lookup(db, data.user_code)
    dc.user_id = p.user.id
    dc.status = "approved" if data.approve else "denied"
    db.commit()
    return {"ok": True, "status": dc.status}


def device_view(d: Device) -> dict:
    return {
        "id": d.id, "user_id": d.user_id, "name": d.name, "kind": d.kind, "os": d.os,
        "lo_version": d.lo_version, "agent_version": d.agent_version,
        "created_at": aware(d.created_at).isoformat(),
        "last_seen": aware(d.last_seen).isoformat() if d.last_seen else None,
        "online": bool(d.last_seen and aware(d.last_seen) > now() - timedelta(seconds=90)),
        "revoked": d.revoked_at is not None,
    }


@router.get("/mine")
def mine(p: Principal = Depends(web_user), db: Session = Depends(get_db)):
    devices = db.scalars(select(Device).where(Device.user_id == p.user.id).order_by(Device.id.desc())).all()
    return {"devices": [device_view(d) for d in devices]}


@router.post("/{device_id}/revoke")
def revoke_mine(device_id: int, p: Principal = Depends(web_user), db: Session = Depends(get_db)):
    d = db.get(Device, device_id)
    if d is None or d.user_id != p.user.id:
        raise HTTPException(404, "Equipo no encontrado.")
    d.revoked_at = now()
    audit(db, "device.revoked", user_id=p.user.id, actor_id=p.user.id, device_id=d.id)
    db.commit()
    return {"ok": True}


class HeartbeatIn(BaseModel):
    lo_version: str | None = Field(None, max_length=40)
    agent_version: str | None = Field(None, max_length=40)
    os: str | None = Field(None, max_length=80)


@router.post("/heartbeat")
def heartbeat(data: HeartbeatIn, p: Principal = Depends(device_principal), db: Session = Depends(get_db)):
    d = p.device
    for field in ("lo_version", "agent_version", "os"):
        value = getattr(data, field)
        if value:
            setattr(d, field, value)
    d.last_seen = now()
    db.commit()
    return {"ok": True}
