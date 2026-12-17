"""Pruebas de las acciones contra un LibreOffice real sin interfaz.

Ejecutar con un Python que tenga ``uno`` (el de LibreOffice o python3-uno):

    python3 -m pytest core/tests
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

uno = pytest.importorskip("uno")

from ofiagente_core.executor import run_action  # noqa: E402
from ofiagente_core.office import HeadlessOffice  # noqa: E402
from ofiagente_core.session import Session  # noqa: E402


@pytest.fixture(scope="module")
def office(tmp_path_factory):
    off = HeadlessOffice(str(tmp_path_factory.mktemp("profile")))
    off.start()
    yield off
    off.stop()


@pytest.fixture
def session(office, tmp_path):
    uploads = []

    def uploader(name, data, mime):
        uploads.append((name, len(data), mime))
        return "att_%d" % len(uploads)

    s = Session(office.ctx, roots=[str(tmp_path)], hidden=True, uploader=uploader)
    s.uploads = uploads
    yield s
    s.close_created()


def ok(result):
    assert result["ok"], result
    return result["output"]


def test_writer_flow(session, tmp_path):
    doc = ok(run_action(session, "document_create", {"kind": "writer", "title": "Informe"}))["doc"]
    ok(run_action(session, "writer_insert_text", {"text": "Título\nHola mundo", "position": "end"}))
    ok(run_action(session, "writer_apply_style", {"style": "Heading 1", "indexes": [0]}))
    read = ok(run_action(session, "writer_read", {}))
    texts = [p.get("text") for p in read["paragraphs"]]
    assert "Título" in texts and "Hola mundo" in texts
    assert read["paragraphs"][0]["style"] == "Heading 1"
    assert ok(run_action(session, "writer_find_replace", {"search": "mundo", "replace": "Chile"}))["replacements"] == 1
    ok(run_action(session, "writer_replace_paragraphs", {"changes": [{"index": 1, "text": "Nuevo"}]}))
    ok(run_action(session, "writer_format_text", {"indexes": [1], "bold": True, "color": "#336699"}))
    ok(run_action(session, "writer_insert_table", {"rows": [["A", "B"], [1, 2]], "caption": "Tabla 1"}))
    styles = ok(run_action(session, "writer_list_styles", {}))["styles"]
    assert any(s["name"] == "Heading 1" for s in styles)
    saved = ok(run_action(session, "document_save", {"doc": doc, "path": "informes/informe.odt"}))
    assert os.path.exists(tmp_path / "informes" / "informe.odt")
    assert saved["saved"].endswith("informe.odt")
    ok(run_action(session, "document_save", {"path": "informes/informe.docx"}))
    ok(run_action(session, "document_export_pdf", {"path": "informes/informe.pdf"}))
    assert os.path.getsize(tmp_path / "informes" / "informe.pdf") > 500
    att = ok(run_action(session, "attachment_prepare", {"format": "pdf", "filename": "inf"}))
    assert att["filename"] == "inf.pdf" and session.uploads
    bad = run_action(session, "writer_apply_style", {"style": "NoExiste", "indexes": [0]})
    assert not bad["ok"] and "writer_list_styles" in bad["error"]


def test_paths_are_sandboxed(session):
    ok(run_action(session, "document_create", {"kind": "writer"}))
    res = run_action(session, "document_save", {"path": "../../etc/fuera.odt"})
    assert not res["ok"] and "fuera" in res["error"]
    res = run_action(session, "document_open", {"path": "/etc/passwd"})
    assert not res["ok"]


def test_calc_flow(session):
    ok(run_action(session, "document_create", {"kind": "calc"}))
    values = [
        ["Región", "Producto", "Ventas"],
        ["  Norte ", "A", 10],
        ["Sur", "B", 20],
        ["", "", ""],
        ["Norte", "A", 10],
        ["Norte", "B", 5],
    ]
    ok(run_action(session, "calc_write_range", {"start_cell": "A1", "values": values}))
    ok(run_action(session, "calc_write_range", {"start_cell": "E1", "values": [["=SUM(C2:C6)"]]}))
    read = ok(run_action(session, "calc_read_range", {"range": "E1"}))
    assert read["values"][0][0]["v"] == 45
    clean = ok(run_action(session, "calc_clean_range", {"range": "A1:C6", "remove_duplicates": True}))
    assert clean["removed_empty"] == 1 and clean["removed_duplicates"] == 1
    used = ok(run_action(session, "calc_read_range", {"range": "A1:C4"}))
    assert used["values"][1][0] == "Norte"
    ok(run_action(session, "calc_sort", {"range": "A1:C4", "column": "C", "descending": True}))
    assert ok(run_action(session, "calc_read_range", {"range": "C2"}))["values"][0][0] == 20
    ok(run_action(session, "calc_format_range", {"range": "C2:C4", "number_format": "#,##0.00", "bold": True, "background": "#FFFF00", "autofit": True}))
    ok(run_action(session, "calc_create_chart", {"data_range": "A1:C4", "chart_type": "column", "title": "Ventas"}))
    ok(run_action(session, "calc_add_sheet", {"name": "Resumen"}))
    piv = ok(run_action(session, "calc_create_pivot", {
        "sheet": "Sheet1" if False else "", "source_range": "A1:C4", "target_sheet": "Resumen",
        "target_cell": "A1", "row_fields": ["Región"], "data_field": "Ventas", "function": "sum"}))
    assert piv["sheet"] == "Resumen"
    info = ok(run_action(session, "calc_info", {}))
    assert [s["name"] for s in info["sheets"]][-1] == "Resumen"


def test_impress_flow(session):
    ok(run_action(session, "document_create", {"kind": "impress"}))
    ok(run_action(session, "impress_add_slides", {"slides": [
        {"title": "Portada", "subtitle": "Sub", "layout": "title"},
        {"title": "Puntos", "bullets": ["uno", "dos"], "notes": "nota"},
        {"title": "Fin", "bullets": ["gracias"]},
    ]}))
    slides = ok(run_action(session, "impress_read", {}))["slides"]
    assert [s["title"] for s in slides] == ["Portada", "Puntos", "Fin"]
    assert "uno\ndos" in slides[1]["texts"] and slides[1]["notes"] == "nota"
    ok(run_action(session, "impress_update_slide", {"index": 2, "title": "Cierre"}))
    ok(run_action(session, "impress_delete_slides", {"indexes": [1]}))
    slides = ok(run_action(session, "impress_read", {}))["slides"]
    assert [s["title"] for s in slides] == ["Portada", "Cierre"]


def test_base_flow(session, office, tmp_path):
    # Crea una base .odb con Firebird embebido
    smgr = office.ctx.ServiceManager
    dbctx = smgr.createInstanceWithContext("com.sun.star.sdb.DatabaseContext", office.ctx)
    ds = dbctx.createInstance()
    ds.URL = "sdbc:embedded:firebird"
    path = str(tmp_path / "ventas.odb")
    ds.DatabaseDocument.storeAsURL(uno.systemPathToFileUrl(path), ())
    conn = ds.getConnection("", "")
    st = conn.createStatement()
    st.executeUpdate('CREATE TABLE "Ventas" ("ID" INTEGER PRIMARY KEY, "Region" VARCHAR(20), "Monto" DOUBLE PRECISION)')
    st.executeUpdate("INSERT INTO \"Ventas\" VALUES (1, 'Norte', 10.5)")
    st.executeUpdate("INSERT INTO \"Ventas\" VALUES (2, 'Sur', 20)")
    conn.getTables().refresh()
    ds.DatabaseDocument.store()  # con Firebird embebido: guardar antes de cerrar
    conn.close()
    ds.DatabaseDocument.close(True)

    db = ok(run_action(session, "document_open", {"path": "ventas.odb"}))["doc"]
    tables = ok(run_action(session, "base_list_tables", {}))
    assert "Ventas" in tables["tables"]
    desc = ok(run_action(session, "base_describe_table", {"table": "Ventas"}))
    assert [c["name"] for c in desc["columns"]] == ["ID", "Region", "Monto"]
    res = ok(run_action(session, "base_query", {"sql": 'SELECT "Region", "Monto" FROM "Ventas" ORDER BY "ID"'}))
    assert res["rows"] == [["Norte", 10.5], ["Sur", 20]]
    bad = run_action(session, "base_query", {"sql": 'DELETE FROM "Ventas"'})
    assert not bad["ok"]
    bad = run_action(session, "base_query", {"sql": 'SELECT 1 FROM "Ventas"; DROP TABLE "Ventas"'})
    assert not bad["ok"]
    ok(run_action(session, "base_save_query", {"name": "PorRegion", "sql": 'SELECT "Region" FROM "Ventas"'}))
    assert "PorRegion" in ok(run_action(session, "base_list_tables", {}))["queries"]
    exp = ok(run_action(session, "base_export", {"sql": 'SELECT * FROM "Ventas"', "target": "calc"}))
    assert exp["rows"] == 2
    read = ok(run_action(session, "calc_read_range", {"doc": exp["doc"], "range": "A1:C3"}))
    assert read["values"][0] == ["ID", "Region", "Monto"]
    exp2 = ok(run_action(session, "base_export", {"doc": db, "sql": 'SELECT * FROM "Ventas"', "target": "writer", "title": "Informe"}))
    paragraphs = ok(run_action(session, "writer_read", {"doc": exp2["doc"]}))["paragraphs"]
    assert paragraphs[0]["text"] == "Informe"


def test_rejects_unknown_and_invalid(session):
    assert not run_action(session, "os_system", {})["ok"]
    assert not run_action(session, "email_send", {"to": [], "subject": "", "body": ""})["ok"]
    res = run_action(session, "calc_add_sheet", {"nombre": "x"})
    assert not res["ok"] and "Parámetros" in res["error"]


def test_allowed_folders(office, tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    (b / "notas.txt").write_text("hola")
    # Sin carpetas autorizadas: no se puede tocar ningún archivo.
    none = Session(office.ctx, roots=[], hidden=True)
    res = run_action(none, "files_list", {})
    assert not res["ok"] and "Carpetas autorizadas" in res["error"]
    assert not run_action(none, "document_open", {"path": str(b / "notas.txt")})["ok"]
    # Varias carpetas: se listan las carpetas y las rutas son completas.
    many = Session(office.ctx, roots=[str(a), str(b)], hidden=True)
    top = ok(run_action(many, "files_list", {}))
    assert top["subfolders"] == [os.path.realpath(str(a)), os.path.realpath(str(b))]
    inside = ok(run_action(many, "files_list", {"folder": str(b)}))
    assert inside["files"][0]["path"] == os.path.realpath(str(b / "notas.txt"))
    assert not run_action(many, "files_list", {"folder": str(tmp_path)})["ok"]
    # None = valor por defecto (Documentos).
    assert Session(office.ctx, roots=None, hidden=True).roots


def test_config_roots(tmp_path, monkeypatch):
    from ofiagente_core import config

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert config.allowed_roots() == __import__("ofiagente_core.session", fromlist=["x"]).default_roots()
    d = tmp_path / "Trabajo"
    d.mkdir()
    assert config.set_roots([str(d), str(d)]) == [os.path.realpath(str(d))]
    assert config.allowed_roots() == [os.path.realpath(str(d))]
    config.set_roots([])
    assert config.allowed_roots() == []
