"""Complemento de Microsoft Office: manifiesto, panel y turnos con las herramientas de Office."""

import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest
from fastapi.testclient import TestClient

from app.main import app
from conftest import link_device, make_user
from ofiagente_core.catalog import OFFICE_ACTIONS, tools_for

NS = {"o": "http://schemas.microsoft.com/office/appforoffice/1.1",
      "ov": "http://schemas.microsoft.com/office/taskpaneappversionoverrides",
      "bt": "http://schemas.microsoft.com/office/officeappbasictypes/1.0"}
XSI = "{http://www.w3.org/2001/XMLSchema-instance}type"


def bearer(token):
    return {"Authorization": "Bearer " + token}


def test_manifest(client):
    r = client.get("/office/manifest.xml")
    assert r.status_code == 200
    root = ET.fromstring(r.content)
    assert root.get(XSI) == "TaskPaneApp"
    # Orden de elementos que exige el esquema de Office.
    order = [c.tag.split("}")[1] for c in root]
    assert order == ["Id", "Version", "ProviderName", "DefaultLocale", "DisplayName", "Description",
                     "IconUrl", "HighResolutionIconUrl", "SupportUrl", "AppDomains", "Hosts",
                     "DefaultSettings", "Permissions", "VersionOverrides"]
    assert [h.get("Name") for h in root.find("o:Hosts", NS)] == ["Document", "Workbook", "Presentation"]
    assert root.find("o:DefaultSettings/o:SourceLocation", NS).get("DefaultValue") == "https://oficina.example.com/office/panel"
    vo = root.find("ov:VersionOverrides", NS)
    hosts = vo.findall("ov:Hosts/ov:Host", NS)
    assert [h.get(XSI) for h in hosts] == ["Document", "Workbook", "Presentation"]
    # Cada resid usado está definido.
    defined = {e.get("id") for e in vo.iter() if e.get("id") and e.tag.startswith("{%s}" % NS["bt"])}
    used = {e.get("resid") for e in vo.iter() if e.get("resid")}
    assert used <= defined, used - defined
    # Los iconos y páginas a los que apunta existen.
    for url in [e.get("DefaultValue") for e in root.iter() if (e.get("DefaultValue") or "").startswith("https://")]:
        path = url.replace("https://oficina.example.com", "")
        assert client.get(path).status_code == 200, path
    assert len(set(e.get("id") for e in vo.iter() if e.tag.endswith("}Control"))) == 3


def test_panel_headers(client):
    r = client.get("/office/panel")
    assert r.status_code == 200 and "Asistente IA" in r.text
    csp = r.headers["content-security-policy"]
    assert "https://appsforoffice.microsoft.com" in csp and "frame-ancestors" in csp
    assert "x-frame-options" not in r.headers
    # El resto del sitio sigue sin poder mostrarse en marcos.
    assert client.get("/login").headers["x-frame-options"] == "DENY"
    assert client.get("/office/comandos").status_code == 200


def test_office_tools():
    tools = tools_for(["writer", "calc", "impress", "base", "email"], host="office")
    names = {t["name"] for t in tools}
    assert names == set(OFFICE_ACTIONS)
    for t in tools:
        assert "doc" not in t["input_schema"]["properties"]
    email = next(t for t in tools if t["name"] == "email_send")
    assert "attachment_ids" not in email["input_schema"]["properties"]
    # Respeta las apps del plan: Word solo si el plan tiene writer.
    assert {t["name"] for t in tools_for(["calc"], host="office")} == {n for n in OFFICE_ACTIONS if n.startswith("calc_")}
    # LibreOffice no cambia.
    assert "files_list" in {t["name"] for t in tools_for(["writer"])}
    assert "doc" in next(t for t in tools_for(["writer"]) if t["name"] == "writer_read")["input_schema"]["properties"]


def test_office_turn(client, model):
    make_user()
    token = link_device(client)  # misma vinculación y token que la extensión
    model.tool("calc_read_range", {"range": "A1:B2"})
    model.tool("files_list", {}, tool_id="tu_2")  # no existe en Office: se rechaza sin ejecutarla
    model.reply("Listo.")
    ext = TestClient(app)
    v = ext.post("/api/chat/turns", headers=bearer(token), json={
        "message": "Suma la columna B", "context": {"host": "office", "app": "Excel", "title": "ventas.xlsx"}}).json()
    assert v["status"] == "waiting_actions"
    assert v["actions"] == [{"id": "tu_1", "name": "calc_read_range", "input": {"range": "A1:B2"}}]
    first = model.calls[0]
    names = {t["name"] for t in first["tools"]}
    assert "calc_read_range" in names and "files_list" not in names and "document_open" not in names
    ctx = first["messages"][0]["content"][0]["text"]
    assert "origen: Microsoft Office" in ctx and "Excel" in ctx
    v = ext.post("/api/chat/turns/%s/results" % v["turn_id"], headers=bearer(token),
                 json={"results": [{"id": "tu_1", "ok": True, "output": {"values": [[1, 2]]}}]}).json()
    assert v["status"] == "done", v
    results = model.calls[2]["messages"][-1]["content"]
    assert results[0]["is_error"] is True and "no permitida" in results[0]["content"]
    convs = client.get("/api/chat/conversations").json()["conversations"]
    assert convs[0]["source"] == "office"


def test_libreoffice_turn_unchanged(client, model):
    make_user()
    token = link_device(client)
    model.reply("Hola.")
    v = TestClient(app).post("/api/chat/turns", headers=bearer(token),
                             json={"message": "hola", "context": {"app": "writer"}}).json()
    assert v["status"] == "done"
    assert "files_list" in {t["name"] for t in model.calls[0]["tools"]}
    assert "origen: LibreOffice" in model.calls[0]["messages"][0]["content"][0]["text"]


@pytest.mark.skipif(shutil.which("node") is None, reason="falta Node.js")
def test_office_js_actions():
    """Las acciones de Office.js (Word, Excel y PowerPoint) con dobles de prueba."""
    import os

    here = os.path.join(os.path.dirname(__file__), "office", "acciones.test.js")
    res = subprocess.run(["node", "--test", here], capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stdout[-3000:] + res.stderr[-2000:]
