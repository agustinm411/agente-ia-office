"""Canal con el agente local: espera larga (long polling) por HTTPS saliente.

El agente no abre puertos: pregunta cada pocos segundos si hay tareas y el
servidor mantiene la respuesta abierta hasta 25 s si no hay nada.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import orchestrator as orch
from ..db import SessionLocal, get_db
from ..deps import Principal, device_principal
from ..models import AgentTask, Device, Turn, User, now
from ..services import user_apps

router = APIRouter(prefix="/api/agent", tags=["agent"])


def _claim(device_id: int) -> tuple[list[dict], list[str]]:
    db = SessionLocal()
    try:
        device = db.get(Device, device_id)
        device.last_seen = now()
        tasks = db.scalars(select(AgentTask).where(AgentTask.device_id == device_id,
                                                   AgentTask.status == "queued")
                           .order_by(AgentTask.created_at)).all()
        out = []
        for t in tasks:
            t.status = "sent"
            t.sent_at = now()
            out.append({"task_id": t.id, "turn_id": t.turn_id, "name": t.name, "input": t.input})
        apps = user_apps(db.get(User, device.user_id))
        db.commit()
        return out, apps
    finally:
        db.close()


@router.get("/poll")
async def poll(wait: int = 25, p: Principal = Depends(device_principal)):
    if p.device.kind != "agent":
        raise HTTPException(403, "Solo el agente local.")
    wait = max(0, min(wait, 25))
    device_id = p.device.id
    loops = wait or 1
    for i in range(loops):
        tasks, apps = await asyncio.to_thread(_claim, device_id)
        if tasks or i == loops - 1:
            return {"tasks": tasks, "allowed_apps": apps}
        await asyncio.sleep(1)


class AgentResult(BaseModel):
    task_id: str
    ok: bool
    output: object | None = None
    error: str | None = Field(None, max_length=20000)


class AgentResultsIn(BaseModel):
    results: list[AgentResult]


def _submit(device_id: int, results: list[dict]) -> dict:
    by_turn: dict[str, list[dict]] = {}
    db = SessionLocal()
    try:
        for r in results:
            task = db.get(AgentTask, r["task_id"])
            if task is None or task.device_id != device_id or task.status != "sent":
                continue
            task.status = "done"
            task.done_at = now()
            by_turn.setdefault(task.turn_id, []).append(
                {"id": task.tool_use_id, "ok": r["ok"], "output": r.get("output"), "error": r.get("error")}
            )
        db.commit()
        accepted = 0
        for turn_id, items in by_turn.items():
            with orch.turn_lock(turn_id):
                turn = db.get(Turn, turn_id)
                db.refresh(turn)
                if turn.status != "waiting_device":
                    continue
                try:
                    orch.submit_results(db, turn, items)
                    accepted += len(items)
                    db.commit()
                except orch.TurnError:
                    db.rollback()
        return {"accepted": accepted}
    finally:
        db.close()


@router.post("/results")
async def results(data: AgentResultsIn, p: Principal = Depends(device_principal)):
    # El turno sigue avanzando (llama al modelo) en un hilo para no bloquear.
    return await asyncio.to_thread(_submit, p.device.id, [r.model_dump() for r in data.results])
