import os
import sys
import tempfile
from types import SimpleNamespace

import pytest

_tmp = tempfile.mkdtemp(prefix="ofiagente-test-")
os.environ["OFIAGENTE_SECRET_KEY"] = "prueba-" + "x" * 40
# OFIAGENTE_TEST_DATABASE_URL permite probar contra PostgreSQL.
os.environ["OFIAGENTE_DATABASE_URL"] = os.environ.get("OFIAGENTE_TEST_DATABASE_URL") or "sqlite:///%s/test.db" % _tmp
os.environ["OFIAGENTE_SECURE_COOKIES"] = "false"
os.environ["OFIAGENTE_SCHEDULER"] = "false"
os.environ["OFIAGENTE_RELEASES_DIR"] = os.path.join(_tmp, "releases")
os.environ["OFIAGENTE_PUBLIC_URL"] = "https://oficina.example.com"

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402

from app import db as dbmod  # noqa: E402
from app import mailer, orchestrator  # noqa: E402
from app.db import Base  # noqa: E402
from app.main import app, bootstrap  # noqa: E402
from app.models import User  # noqa: E402
from app.security import hash_password, totp_now  # noqa: E402

PASSWORD = "Clave-Segura-123"


class FakeBlock(dict):
    def to_dict(self, mode="json"):
        return dict(self)


class FakeModel:
    """Modelo simulado: devuelve respuestas programadas en orden."""

    def __init__(self):
        self.script = []
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        import copy

        self.calls.append(copy.deepcopy(kwargs))
        if not self.script:
            raise AssertionError("El modelo simulado no tiene más respuestas")
        stop, blocks = self.script.pop(0)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=200,
                                cache_read_input_tokens=500, cache_creation_input_tokens=0)
        return SimpleNamespace(stop_reason=stop, content=[FakeBlock(b) for b in blocks], usage=usage)

    def reply(self, text):
        self.script.append(("end_turn", [{"type": "text", "text": text}]))

    def tool(self, name, inp, tool_id="tu_1", text=None):
        blocks = []
        if text:
            blocks.append({"type": "text", "text": text})
        blocks.append({"type": "tool_use", "id": tool_id, "name": name, "input": inp})
        self.script.append(("tool_use", blocks))

    def tools(self, calls):
        self.script.append(("tool_use", [
            {"type": "tool_use", "id": i, "name": n, "input": inp} for i, n, inp in calls
        ]))


@pytest.fixture
def model():
    fake = FakeModel()
    orchestrator.client_factory = lambda: fake
    orchestrator.reset_client()
    yield fake
    orchestrator.reset_client()


@pytest.fixture
def outbox():
    sent = []
    mailer._outbox_hook = sent.append
    yield sent
    mailer._outbox_hook = None


@pytest.fixture
def client():
    Base.metadata.drop_all(dbmod.engine)
    bootstrap()
    _test_plans()
    with TestClient(app) as c:
        c.headers["X-Requested-With"] = "ofiagente"
        yield c


def _test_plans():
    """Planes solo para las pruebas: en producción los crea el administrador."""
    from app.models import Plan

    with dbmod.session_scope() as db:
        db.add_all([
            Plan(name="Prueba completa", price_clp=0, monthly_requests=300,
                 apps=["writer", "calc", "impress", "base", "email"]),
            Plan(name="Prueba de pago", price_clp=4990, monthly_requests=150,
                 apps=["writer", "calc", "impress"]),
        ])


def make_user(email="ana@example.com", role="user", plan="Prueba completa", totp=False):
    from sqlalchemy import select

    from app.models import Plan

    with dbmod.session_scope() as db:
        plan_obj = db.scalar(select(Plan).where(Plan.name == plan))
        u = User(email=email, name=email.split("@")[0], password_hash=hash_password(PASSWORD),
                 role=role, plan_id=plan_obj.id if plan_obj else None)
        if totp:
            u.totp_secret = "JBSWY3DPEHPK3PXP"
            u.totp_enabled = True
        db.add(u)
        db.flush()
        return u.id


def login(client, email="ana@example.com", totp=False):
    body = {"email": email, "password": PASSWORD}
    if totp:
        body["totp"] = totp_now("JBSWY3DPEHPK3PXP")
    r = client.post("/api/auth/login", json=body)
    assert r.status_code == 200, r.text
    return r


def link_device(client, kind="extension", email="ana@example.com"):
    """Vincula un equipo con el flujo de código y devuelve su token."""
    from fastapi.testclient import TestClient as TC

    anon = TC(app)
    start = anon.post("/api/devices/start", json={"kind": kind, "name": "PC", "os": "Windows 11"}).json()
    assert anon.post("/api/devices/token", json={"device_code": start["device_code"]}).status_code == 428
    login(client, email)
    r = client.post("/api/devices/approve", json={"user_code": start["user_code"], "approve": True})
    assert r.status_code == 200, r.text
    tok = anon.post("/api/devices/token", json={"device_code": start["device_code"]})
    assert tok.status_code == 200, tok.text
    return tok.json()["token"]
