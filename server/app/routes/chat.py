"""Chat: lo usan la extensión (token de dispositivo) y el chat web (cookie)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import orchestrator as orch
from ..db import get_db
from ..deps import Principal, principal
from ..models import Attachment, Conversation, Turn, aware
from ..services import QuotaError

router = APIRouter(prefix="/api/chat", tags=["chat"])

MAX_ATTACHMENT = 20 * 1024 * 1024


class TurnIn(BaseModel):
    message: str
    conversation_id: str | None = None
    context: dict | None = None
    device_id: int | None = None


def _own_turn(db: Session, p: Principal, turn_id: str) -> Turn:
    turn = db.get(Turn, turn_id)
    if turn is None or turn.user_id != p.user.id:
        raise HTTPException(404, "Turno no encontrado.")
    return turn


@router.post("/turns")
def create_turn(data: TurnIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    try:
        turn = orch.start_turn(db, p.user, data.message, conversation_id=data.conversation_id,
                               context=data.context, source=p.source, device_id=data.device_id)
    except QuotaError as exc:
        db.rollback()
        raise HTTPException(429, str(exc))
    except orch.TurnError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))
    db.commit()
    return orch.turn_view(db, turn)


@router.get("/turns/{turn_id}")
def get_turn(turn_id: str, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    return orch.turn_view(db, _own_turn(db, p, turn_id))


class ResultIn(BaseModel):
    id: str
    ok: bool
    output: object | None = None
    error: str | None = Field(None, max_length=20000)


class ResultsIn(BaseModel):
    results: list[ResultIn]


@router.post("/turns/{turn_id}/results")
def post_results(turn_id: str, data: ResultsIn, p: Principal = Depends(principal),
                 db: Session = Depends(get_db)):
    turn = _own_turn(db, p, turn_id)
    if turn.executor != "inline":
        raise HTTPException(400, "Este turno lo ejecuta el agente local.")
    with orch.turn_lock(turn.id):
        db.refresh(turn)
        try:
            orch.submit_results(db, turn, [r.model_dump() for r in data.results])
        except orch.TurnError as exc:
            db.rollback()
            raise HTTPException(409, str(exc))
        db.commit()
    return orch.turn_view(db, turn)


class ConfirmIn(BaseModel):
    id: str
    approved: bool


@router.post("/turns/{turn_id}/confirm")
def post_confirm(turn_id: str, data: ConfirmIn, p: Principal = Depends(principal),
                 db: Session = Depends(get_db)):
    turn = _own_turn(db, p, turn_id)
    with orch.turn_lock(turn.id):
        db.refresh(turn)
        try:
            orch.confirm(db, turn, data.id, data.approved)
        except orch.TurnError as exc:
            db.rollback()
            raise HTTPException(409, str(exc))
        db.commit()
    return orch.turn_view(db, turn)


@router.post("/turns/{turn_id}/cancel")
def cancel(turn_id: str, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    turn = _own_turn(db, p, turn_id)
    with orch.turn_lock(turn.id):
        db.refresh(turn)
        orch.cancel_turn(db, turn)
        db.commit()
    return orch.turn_view(db, turn)


@router.get("/conversations")
def conversations(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    rows = db.scalars(select(Conversation).where(Conversation.user_id == p.user.id)
                      .order_by(Conversation.updated_at.desc()).limit(50)).all()
    return {"conversations": [
        {"id": c.id, "title": c.title, "source": c.source,
         "updated_at": aware(c.updated_at).isoformat()} for c in rows
    ]}


@router.get("/conversations/{conv_id}")
def conversation(conv_id: str, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conv_id)
    if conv is None or conv.user_id != p.user.id:
        raise HTTPException(404, "Conversación no encontrada.")
    turns = db.scalars(select(Turn).where(Turn.conversation_id == conv.id).order_by(Turn.created_at)).all()
    items = []
    for t in turns:
        items.append({"role": "user", "text": t.user_text})
        if t.final_text or t.error:
            items.append({"role": "assistant", "text": t.final_text or t.error, "status": t.status})
    return {"id": conv.id, "title": conv.title, "messages": items}


@router.delete("/conversations/{conv_id}")
def delete_conversation(conv_id: str, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conv_id)
    if conv is None or conv.user_id != p.user.id:
        raise HTTPException(404, "Conversación no encontrada.")
    for t in db.scalars(select(Turn).where(Turn.conversation_id == conv.id)):
        orch.cancel_turn(db, t)
    conv.messages = []
    conv.title = "(borrada)"
    db.commit()
    return {"ok": True}


@router.post("/attachments")
async def upload_attachment(request: Request, p: Principal = Depends(principal),
                            db: Session = Depends(get_db)):
    """Cuerpo binario; nombre en X-Filename y tipo en Content-Type."""
    data = await request.body()
    if not data:
        raise HTTPException(400, "Adjunto vacío.")
    if len(data) > MAX_ATTACHMENT:
        raise HTTPException(413, "El adjunto supera 20 MB.")
    from urllib.parse import unquote

    filename = unquote(request.headers.get("x-filename", "documento"))[:200]
    filename = filename.replace("/", "_").replace("\\", "_") or "documento"
    att = Attachment(user_id=p.user.id, filename=filename,
                     mime=request.headers.get("content-type", "application/octet-stream")[:120],
                     size=len(data), data=data)
    db.add(att)
    db.commit()
    return {"id": att.id, "filename": att.filename, "size": att.size}
