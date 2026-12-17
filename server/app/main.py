"""Aplicación FastAPI del servidor central."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

_HERE = os.path.dirname(os.path.abspath(__file__))

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from . import billing
from .config import settings
from .db import init_db, session_scope
from .models import Plan, User
from .routes import admin, agent, auth, chat, devices, me, payments, updates
from .security import hash_password
from .services import ensure_default_plans

log = logging.getLogger("ofiagente")
STATIC = os.path.join(_HERE, "static")


def bootstrap() -> None:
    init_db()
    with session_scope() as db:
        ensure_default_plans(db)
        admins = db.scalar(select(func.count(User.id)).where(User.role == "admin"))
        if not admins and settings.bootstrap_admin_email and settings.bootstrap_admin_password:
            guest = db.scalar(select(Plan).order_by(Plan.monthly_requests.desc()).where(Plan.price_clp == 0))
            db.add(User(email=settings.bootstrap_admin_email.lower(), name="Administrador",
                        password_hash=hash_password(settings.bootstrap_admin_password),
                        role="admin", status="active", plan_id=guest.id if guest else None))
            log.warning("Administrador inicial creado: %s", settings.bootstrap_admin_email)


async def _scheduler():
    while True:
        try:
            with session_scope() as db:
                billing.refresh_statuses(db)
        except Exception:
            log.exception("Error actualizando suscripciones")
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate()
    bootstrap()
    task = asyncio.create_task(_scheduler()) if settings.scheduler else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="OfiAgente", lifespan=lifespan, docs_url=None, redoc_url=None)

for r in (auth, devices, chat, agent, me, admin, payments, updates):
    app.include_router(r.router)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    )
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.get("/api/health")
def health():
    return {"ok": True}


@app.exception_handler(ValueError)
async def value_error(request: Request, exc: ValueError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


app.mount("/static", StaticFiles(directory=STATIC), name="static")

PAGES = {
    "/": "chat.html",
    "/login": "login.html",
    "/registro": "registro.html",
    "/vincular": "vincular.html",
    "/cuenta": "cuenta.html",
    "/admin": "admin.html",
    "/ayuda": "ayuda.html",
}


def _page(name):
    async def handler():
        return FileResponse(os.path.join(STATIC, name), media_type="text/html")

    return handler


for _path, _file in PAGES.items():
    app.add_api_route(_path, _page(_file), methods=["GET"], include_in_schema=False)
