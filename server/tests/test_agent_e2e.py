"""Prueba de punta a punta: chat web → servidor → agente local real → LibreOffice.

Necesita ``uno`` (python3-uno o el Python de LibreOffice). Si no está, se omite.
"""

import os
import socket
import sys
import threading
import time

import pytest
import uvicorn  # antes de uno: su gancho de import altera ImportError
import uvicorn.config  # noqa: F401

for _p in ("/usr/lib/python3/dist-packages", "/usr/lib/libreoffice/program"):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.append(_p)
uno = pytest.importorskip("uno")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "agent"))

from conftest import app, link_device, login, make_user  # noqa: E402


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def live_server():
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    yield "http://127.0.0.1:%d" % port
    server.should_exit = True
    th.join(10)


def test_agent_creates_and_saves_document(client, model, live_server, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    from ofiagente_agent import main as agent_main

    make_user()
    token = link_device(client, kind="agent")
    docs = tmp_path / "Documentos"
    docs.mkdir()
    cfg = {"server_url": live_server, "agent_token": token}
    agent = agent_main.Agent(cfg, fixed_roots=[str(docs)])
    agent.last_update = time.time()  # sin buscar actualizaciones en la prueba
    agent.heartbeat()

    model.tool("document_create", {"kind": "writer", "title": "Informe"}, tool_id="t1")
    model.tool("writer_insert_text", {"text": "Informe mensual\nTodo en orden.", "position": "end"},
               tool_id="t2")
    model.tool("document_save", {"path": "informe.odt"}, tool_id="t3")
    model.reply("Guardé informe.odt en Documentos.")

    login(client)
    v = client.post("/api/chat/turns", json={"message": "crea un informe y guárdalo"}).json()
    assert v["status"] == "waiting_device", v
    try:
        confirmed = False
        for _ in range(8):
            if v["status"] == "waiting_confirm":
                assert not confirmed and "informe.odt" in v["confirm"]["description"]
                v = client.post("/api/chat/turns/%s/confirm" % v["turn_id"],
                                json={"id": "t3", "approved": True}).json()
                confirmed = True
                continue
            if v["status"] != "waiting_device":
                break
            agent.step()
            v = client.get("/api/chat/turns/" + v["turn_id"]).json()
        assert confirmed
        assert v["status"] == "done", v
        assert "informe.odt" in v["text"]
        assert (docs / "informe.odt").exists()
        # Las tres acciones devolvieron resultados correctos al modelo.
        results = [c["messages"][-1]["content"][0] for c in model.calls[1:]]
        assert all(not r.get("is_error") for r in results), results
    finally:
        agent._drop_office()
