from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .. import billing
from ..db import get_db

router = APIRouter(prefix="/api/payments", tags=["payments"])
log = logging.getLogger("ofiagente.payments")


@router.post("/mercadopago/webhook")
async def mercadopago_webhook(request: Request, db: Session = Depends(get_db)):
    params = dict(request.query_params)
    try:
        body = await request.json()
    except Exception:
        body = {}
    kind = body.get("type") or params.get("type") or params.get("topic") or ""
    data_id = str((body.get("data") or {}).get("id") or params.get("data.id") or params.get("id") or "")
    if not data_id:
        return {"ok": True, "result": "sin id"}
    if not billing.mp_verify_signature(request.headers.get("x-signature", ""),
                                       request.headers.get("x-request-id", ""), data_id):
        raise HTTPException(401, "Firma no válida.")
    try:
        result = billing.mp_handle_notification(db, kind, data_id)
        db.commit()
    except billing.MercadoPagoError as exc:
        db.rollback()
        log.warning("Webhook Mercado Pago: %s", exc)
        raise HTTPException(502, "Reintentar más tarde.")
    return {"ok": True, "result": result}
