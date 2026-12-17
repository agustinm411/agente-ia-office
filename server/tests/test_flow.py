import hashlib
import hmac
from datetime import timedelta

from fastapi.testclient import TestClient

from app import billing, db as dbmod
from app.main import app
from app.models import RequestLog, Subscription, User, now
from conftest import link_device, login, make_user


def bearer(token):
    return {"Authorization": "Bearer " + token}


def test_extension_inline_flow(client, model):
    make_user()
    token = link_device(client)
    model.tool("writer_read", {"scope": "all"}, text="Voy a leer el documento.")
    model.reply("El documento tiene 2 párrafos.")
    ext = TestClient(app)
    r = ext.post("/api/chat/turns", headers=bearer(token),
                 json={"message": "Resume el documento", "context": {"app": "writer", "title": "a.odt"}})
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["status"] == "waiting_actions"
    assert view["actions"] == [{"id": "tu_1", "name": "writer_read", "input": {"scope": "all"}}]
    assert "Leyendo el texto" in view["progress"]
    r = ext.post("/api/chat/turns/%s/results" % view["turn_id"], headers=bearer(token),
                 json={"results": [{"id": "tu_1", "ok": True, "output": {"paragraphs": ["a", "b"]}}]})
    view = r.json()
    assert view["status"] == "done" and view["text"] == "El documento tiene 2 párrafos."
    assert view["quota"]["used"] == 1
    call = model.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    assert call["fallbacks"] == "default"
    assert call["thinking"] == {"type": "adaptive"}
    assert "<contexto>" in call["messages"][0]["content"][0]["text"]
    second = model.calls[1]["messages"]
    assert second[-1]["content"][0]["type"] == "tool_result"
    with dbmod.session_scope() as db:
        req = db.query(RequestLog).one()
        assert req.api_calls == 2 and req.cost_usd > 0


def test_confirmation_approve_and_deny(client, model):
    make_user()
    token = link_device(client)
    ext = TestClient(app)
    model.tool("document_save", {"path": "a.odt"})
    model.reply("Guardado.")
    v = ext.post("/api/chat/turns", headers=bearer(token), json={"message": "guarda"}).json()
    assert v["status"] == "waiting_confirm"
    assert "a.odt" in v["confirm"]["description"] and v["confirm"]["kind"] == "overwrite"
    v = ext.post("/api/chat/turns/%s/confirm" % v["turn_id"], headers=bearer(token),
                 json={"id": "tu_1", "approved": True}).json()
    assert v["status"] == "waiting_actions" and v["actions"][0]["name"] == "document_save"
    v = ext.post("/api/chat/turns/%s/results" % v["turn_id"], headers=bearer(token),
                 json={"results": [{"id": "tu_1", "ok": True, "output": {"saved": "a.odt"}}]}).json()
    assert v["status"] == "done"
    # rechazo
    model.tool("impress_delete_slides", {"indexes": [0]}, tool_id="tu_2")
    model.reply("De acuerdo, no borro nada.")
    v = ext.post("/api/chat/turns", headers=bearer(token),
                 json={"message": "borra", "conversation_id": v["conversation_id"]}).json()
    v = ext.post("/api/chat/turns/%s/confirm" % v["turn_id"], headers=bearer(token),
                 json={"id": "tu_2", "approved": False}).json()
    assert v["status"] == "done"
    last = model.calls[-1]["messages"][-1]["content"][0]
    assert last["is_error"] and "no autorizó" in last["content"]


def test_email_send_with_attachment(client, model, outbox):
    make_user()
    login(client)
    r = client.put("/api/me/mail", json={"smtp_host": "smtp.example.com", "smtp_port": 587,
                                         "security": "starttls", "username": "ana@example.com",
                                         "password": "secreto", "from_addr": "ana@example.com"})
    assert r.status_code == 200, r.text
    token = link_device(client)
    ext = TestClient(app)
    att = ext.post("/api/chat/attachments", headers={**bearer(token), "X-Filename": "informe.pdf",
                                                     "Content-Type": "application/pdf"},
                   content=b"%PDF-1.4 prueba").json()
    model.tool("email_send", {"to": ["jefe@example.com"], "subject": "Informe", "body": "Adjunto",
                              "attachment_ids": [att["id"]]})
    model.reply("Correo enviado.")
    v = ext.post("/api/chat/turns", headers=bearer(token), json={"message": "envía"}).json()
    assert v["status"] == "waiting_confirm" and "jefe@example.com" in v["confirm"]["description"]
    v = ext.post("/api/chat/turns/%s/confirm" % v["turn_id"], headers=bearer(token),
                 json={"id": "tu_1", "approved": True}).json()
    assert v["status"] == "done"
    assert len(outbox) == 1
    msg = outbox[0]
    assert msg["To"] == "jefe@example.com"
    assert [p.get_filename() for p in msg.iter_attachments()] == ["informe.pdf"]


def test_web_chat_through_agent(client, model):
    make_user()
    agent_token = link_device(client, kind="agent")
    agent = TestClient(app)
    agent.post("/api/devices/heartbeat", headers=bearer(agent_token), json={"lo_version": "26.2"})
    model.tool("files_list", {})
    model.reply("Tienes un archivo.")
    v = client.post("/api/chat/turns", json={"message": "¿qué archivos tengo?"}).json()
    assert v["status"] == "waiting_device"
    polled = agent.get("/api/agent/poll?wait=0", headers=bearer(agent_token)).json()
    assert polled["tasks"][0]["name"] == "files_list"
    assert "writer" in polled["allowed_apps"]
    r = agent.post("/api/agent/results", headers=bearer(agent_token), json={"results": [
        {"task_id": polled["tasks"][0]["task_id"], "ok": True, "output": {"files": ["a.odt"]}}]})
    assert r.json()["accepted"] == 1
    v = client.get("/api/chat/turns/" + v["turn_id"]).json()
    assert v["status"] == "done" and v["text"] == "Tienes un archivo."
    conv = client.get("/api/chat/conversations/" + v["conversation_id"]).json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]


def test_web_chat_without_agent(client, model):
    make_user()
    login(client)
    model.tool("files_list", {})
    model.reply("Tu equipo no está conectado.")
    v = client.post("/api/chat/turns", json={"message": "lista"}).json()
    assert v["status"] == "done"
    result = model.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "agente local" in result["content"]


def test_quota_alert_and_block(client, model):
    from app.models import Plan

    with dbmod.session_scope() as db:
        db.add(Plan(name="Mini", price_clp=1000, monthly_requests=5, apps=["writer"]))
    make_user(plan="Mini")
    login(client)
    for i in range(4):
        model.reply("ok")
        v = client.post("/api/chat/turns", json={"message": "hola %d" % i}).json()
    assert v["quota"]["alert"] is True and v["quota"]["used"] == 4
    model.reply("ok")
    client.post("/api/chat/turns", json={"message": "quinta"})
    r = client.post("/api/chat/turns", json={"message": "sexta"})
    assert r.status_code == 429 and "100" in r.json()["detail"]


def test_disabled_app_is_rejected(client, model):
    from app.models import Plan

    with dbmod.session_scope() as db:
        db.add(Plan(name="Solo Writer", price_clp=0, monthly_requests=10, apps=["writer"]))
    make_user(plan="Solo Writer")
    token = link_device(client)
    model.tool("calc_read_range", {"range": "A1"})
    model.reply("No tengo Calc.")
    ext = TestClient(app)
    v = ext.post("/api/chat/turns", headers=bearer(token), json={"message": "lee A1"}).json()
    assert v["status"] == "done"
    names = [t["name"] for t in model.calls[0]["tools"]]
    assert "writer_read" in names and "calc_read_range" not in names
    assert "no está habilitada" in model.calls[1]["messages"][-1]["content"][0]["content"]


def test_spend_limit_blocks(client, model):
    make_user()
    login(client)
    with dbmod.session_scope() as db:
        from app.services import update_config

        update_config(db, {"monthly_spend_limit_usd": 0.0})
    r = client.post("/api/chat/turns", json={"message": "hola"})
    assert r.status_code == 429 and "gasto" in r.json()["detail"]


def test_cancel_and_new_message(client, model):
    make_user()
    token = link_device(client)
    ext = TestClient(app)
    model.tool("writer_read", {})
    v = ext.post("/api/chat/turns", headers=bearer(token), json={"message": "lee"}).json()
    v = ext.post("/api/chat/turns/%s/cancel" % v["turn_id"], headers=bearer(token)).json()
    assert v["status"] == "cancelled"
    model.reply("Hola de nuevo")
    v2 = ext.post("/api/chat/turns", headers=bearer(token),
                  json={"message": "hola", "conversation_id": v["conversation_id"]}).json()
    assert v2["status"] == "done"
    msgs = model.calls[-1]["messages"]
    roles = [m["role"] for m in msgs]
    assert roles == ["user", "assistant", "user"]  # resultados + mensaje nuevo en un solo turno


def test_revoked_device_and_csrf(client, model):
    make_user()
    token = link_device(client)
    devs = client.get("/api/devices/mine").json()["devices"]
    client.post("/api/devices/%d/revoke" % devs[0]["id"])
    assert TestClient(app).get("/api/auth/me", headers=bearer(token)).status_code == 401
    bare = TestClient(app)
    login(bare)
    assert bare.post("/api/chat/turns", json={"message": "x"}).status_code == 403


def test_admin_requires_totp_and_invites(client, outbox):
    make_user("admin@example.com", role="admin")
    login(client, "admin@example.com")
    assert client.get("/api/admin/users").status_code == 403
    make_user("jefa@example.com", role="admin", totp=True)
    c2 = TestClient(app)
    c2.headers["X-Requested-With"] = "ofiagente"
    r = c2.post("/api/auth/login", json={"email": "jefa@example.com", "password": "Clave-Segura-123"})
    assert r.json() == {"need_totp": True}
    login(c2, "jefa@example.com", totp=True)
    plans = c2.get("/api/admin/plans").json()["plans"]
    r = c2.post("/api/admin/invitations", json={"email": "nuevo@example.com", "plan_id": plans[0]["id"]})
    assert r.status_code == 200 and r.json()["email_sent"]
    assert "oficina.example.com/registro?token=" in outbox[0].get_content()
    tok = r.json()["link"].split("token=")[1]
    anon = TestClient(app)
    assert anon.get("/api/auth/invitation/" + tok).json()["email"] == "nuevo@example.com"
    bad = anon.post("/api/auth/register", json={"token": tok, "name": "N", "password": "corta"})
    assert bad.status_code == 400
    ok = anon.post("/api/auth/register", json={"token": tok, "name": "Nuevo", "password": "Otra-Clave-456"})
    assert ok.status_code == 200
    users = c2.get("/api/admin/users").json()["users"]
    nuevo = next(u for u in users if u["email"] == "nuevo@example.com")
    r = c2.post("/api/admin/users/%d/adjustments" % nuevo["id"], json={"extra_requests": 50, "reason": "regalo"})
    assert r.json()["limit"] == plans[0]["monthly_requests"] + 50
    r = c2.patch("/api/admin/users/%d" % nuevo["id"], json={"apps_override": ["writer"]})
    assert r.json()["apps"] == ["writer"]
    assert c2.get("/api/admin/audit").json()["entries"]
    assert c2.get("/api/admin/usage").status_code == 200
    r = c2.put("/api/admin/config", json={"effort": "low", "confirm_kinds": ["send"]})
    assert r.json()["effort"] == "low"


def test_manual_payment_and_lifecycle(client, outbox):
    make_user("jefa@example.com", role="admin", totp=True)
    uid = make_user("cliente@example.com", plan="Prueba de pago")
    login(client, "jefa@example.com", totp=True)
    client.patch("/api/admin/users/%d/subscription" % uid, json={"billing": "paid", "period_end": now().isoformat()})
    r = client.post("/api/admin/payments", json={"user_id": uid, "amount_clp": 4990, "method": "transferencia",
                                                  "reference": "N° 123", "receipt_name": "c.png",
                                                  "receipt_base64": "aGVsbG8="})
    pay = r.json()
    assert pay["status"] == "pending" and pay["has_receipt"]
    r = client.post("/api/admin/payments/%d/validate" % pay["id"])
    assert r.json()["status"] == "validated"
    with dbmod.session_scope() as db:
        sub = db.query(Subscription).filter_by(user_id=uid).one()
        assert sub.status == "active"
        end = sub.current_period_end
        assert billing.refresh_statuses(db, at=end - timedelta(days=2))["expiring"] == 1
        assert billing.refresh_statuses(db, at=end + timedelta(days=1))["expired"] == 1
        assert billing.refresh_statuses(db, at=end + timedelta(days=4))["suspended"] == 1
        user = db.get(User, uid)
        from app.services import QuotaError, check_can_request

        try:
            check_can_request(db, user)
            raise AssertionError("debió bloquear")
        except QuotaError as exc:
            assert "suspendida" in str(exc)
    assert any("suspend" in m["Subject"].lower() for m in outbox)


def test_mercadopago_signature(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "mp_webhook_secret", "secreto")
    manifest = "id:123;request-id:abc;ts:1700000000;"
    v1 = hmac.new(b"secreto", manifest.encode(), hashlib.sha256).hexdigest()
    assert billing.mp_verify_signature("ts=1700000000,v1=%s" % v1, "abc", "123")
    assert not billing.mp_verify_signature("ts=1700000000,v1=00", "abc", "123")


def test_catalog_validation():
    from ofiagente_core.catalog import tools_for, validate_input

    assert validate_input("calc_write_range", {"start_cell": "A1", "values": [[1, "x", None]]}) == []
    assert validate_input("calc_write_range", {"start_cell": 3})
    assert validate_input("nope", {})
    names = {t["name"] for t in tools_for(["email"])}
    assert names >= {"email_send", "attachment_prepare"}


def test_no_predefined_plans_and_admin_without_plan(client):
    from app.models import Plan
    from app.services import QuotaError, check_can_request

    with dbmod.session_scope() as db:
        # Solo existen los planes que crea la prueba; el arranque no crea ninguno.
        assert {p.name for p in db.query(Plan)} == {"Prueba completa", "Prueba de pago"}
    uid = make_user("sinplan@example.com", plan="No existe")
    with dbmod.session_scope() as db:
        try:
            check_can_request(db, db.get(User, uid))
            raise AssertionError("debió bloquear")
        except QuotaError as exc:
            assert "plan asignado" in str(exc)


def _verify_link(outbox, email):
    import re

    msg = [m for m in outbox if m["To"] == email][-1]
    body = msg.get_body(preferencelist=("plain",)).get_content()
    return re.search(r"/verificar\?token=(\S+)", body).group(1)


def test_signup_modes(client, outbox):
    from app import mailer
    from app.models import Plan

    body = {"email": "Libre@Example.com", "name": "Libre", "password": "Clave-Segura-789"}
    # Por defecto: solo invitación.
    assert client.get("/api/auth/signup-mode").json()["mode"] == "invite"
    assert client.post("/api/auth/signup", json=body).status_code == 403

    make_user("jefa@example.com", role="admin", totp=True)
    admin_c = TestClient(app)
    admin_c.headers["X-Requested-With"] = "ofiagente"
    login(admin_c, "jefa@example.com", totp=True)
    with dbmod.session_scope() as db:
        plan_id = db.query(Plan).filter_by(name="Prueba de pago").one().id
    r = admin_c.put("/api/admin/config", json={"signup_mode": "open", "signup_plan_id": plan_id})
    assert r.status_code == 200 and r.json()["signup_mode"] == "open"
    assert admin_c.get("/api/admin/config").json()["system_mail_enabled"] is True
    assert admin_c.put("/api/admin/config", json={"signup_mode": "nada"}).status_code == 422

    # Registro abierto: queda sin confirmar, no entra, y confirma con el enlace.
    anon = TestClient(app, headers={"X-Requested-With": "ofiagente"})
    assert anon.post("/api/auth/signup", json=body).json()["status"] == "unverified"
    r = anon.post("/api/auth/login", json={"email": body["email"], "password": body["password"]})
    assert r.status_code == 403 and "Confirma tu correo" in r.json()["detail"]
    # Otro registro con el mismo correo sin confirmar lo reemplaza e invalida el enlace viejo.
    old = _verify_link(outbox, "libre@example.com")
    assert anon.post("/api/auth/signup", json=dict(body, name="Libre 2")).json()["status"] == "unverified"
    assert anon.post("/api/auth/verify", json={"token": old}).status_code == 400
    assert anon.post("/api/auth/verify", json={"token": "basura"}).status_code == 400
    r = anon.post("/api/auth/verify", json={"token": _verify_link(outbox, "libre@example.com")})
    assert r.json()["status"] == "active"
    me = anon.get("/api/auth/me").json()
    assert me["email"] == "libre@example.com" and me["plan"] == "Prueba de pago" and me["name"] == "Libre 2"
    assert anon.post("/api/auth/signup", json=body).status_code == 409

    # Reenvío: misma respuesta exista o no la cuenta.
    n = len(outbox)
    assert anon.post("/api/auth/resend-verification", json={"email": "nadie@example.com"}).json() == {"ok": True}
    assert len(outbox) == n

    # Con aprobación: confirma el correo, queda pendiente y se avisa al administrador.
    admin_c.put("/api/admin/config", json={"signup_mode": "approval", "signup_plan_id": 0})
    anon2 = TestClient(app, headers={"X-Requested-With": "ofiagente"})
    body2 = dict(body, email="espera@example.com")
    assert anon2.post("/api/auth/signup", json=body2).json()["status"] == "unverified"
    assert anon2.post("/api/auth/resend-verification", json={"email": "espera@example.com"}).status_code == 200
    assert not any(m["To"] == "jefa@example.com" for m in outbox)
    r = anon2.post("/api/auth/verify", json={"token": _verify_link(outbox, "espera@example.com")})
    assert r.json()["status"] == "pending"
    assert any(m["To"] == "jefa@example.com" for m in outbox)
    r = anon2.post("/api/auth/login", json={"email": "espera@example.com", "password": body["password"]})
    assert r.status_code == 403 and "aprobación" in r.json()["detail"]
    users = admin_c.get("/api/admin/users").json()["users"]
    pend = next(u for u in users if u["email"] == "espera@example.com")
    assert pend["status"] == "pending" and pend["plan"] is None
    assert admin_c.patch("/api/admin/users/%d" % pend["id"], json={"status": "active"}).status_code == 200
    assert any(m["To"] == "espera@example.com" and "aprobada" in m["Subject"] for m in outbox)
    r = anon2.post("/api/auth/login", json={"email": "espera@example.com", "password": body["password"]})
    assert r.status_code == 200

    # Sin correo del sistema no se puede registrar (no habría cómo confirmar).
    hook, mailer._outbox_hook = mailer._outbox_hook, None
    try:
        r = anon2.post("/api/auth/signup", json=dict(body, email="sincorreo@example.com"))
        assert r.status_code == 503
    finally:
        mailer._outbox_hook = hook
