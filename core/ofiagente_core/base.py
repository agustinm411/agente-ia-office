"""Acciones de Base (.odb con Firebird embebido, HSQLDB o MySQL/PostgreSQL)."""

from __future__ import annotations

import re

from . import calc as calc_mod
from . import writer as writer_mod
from .unoutil import ActionError

# Tipos de com.sun.star.sdbc.DataType
_NUMERIC = {-7, -6, 5, 4, -5, 6, 7, 8, 2, 3, 16}
_DATES = {91, 92, 93}


def _connection(doc):
    ds = doc.DataSource
    try:
        return ds.getConnection("", "")
    except Exception as exc:  # p. ej. HSQLDB sin Java
        raise ActionError(
            "No se pudo conectar a la base de datos (%s). Las bases antiguas con "
            "HSQLDB necesitan Java o migrarse a Firebird." % _msg(exc)
        )


def _msg(exc) -> str:
    return getattr(exc, "Message", "") or str(exc)


def list_tables(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "base")
    conn = _connection(doc)
    try:
        tables = list(conn.getTables().getElementNames())
        queries = list(doc.DataSource.getQueryDefinitions().getElementNames())
    finally:
        conn.close()
    return {"tables": tables, "queries": queries}


_SELECT_RE = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|merge|call|execute)\b",
    re.IGNORECASE,
)


def check_select(sql: str) -> str:
    sql = (sql or "").strip().rstrip(";").strip()
    if not _SELECT_RE.match(sql):
        raise ActionError("Solo se permiten consultas SELECT.")
    # quita literales de texto antes de buscar palabras prohibidas o ';'
    bare = re.sub(r"'(?:[^']|'')*'", "''", sql)
    bare = re.sub(r'"(?:[^"]|"")*"', '""', bare)
    if ";" in bare or _FORBIDDEN.search(bare):
        raise ActionError("La consulta debe ser un único SELECT de solo lectura.")
    return sql


def _run(doc, sql: str, max_rows: int):
    sql = check_select(sql)
    conn = _connection(doc)
    try:
        stmt = conn.createStatement()
        try:
            stmt.MaxRows = max_rows + 1
        except Exception:
            pass
        try:
            rs = stmt.executeQuery(sql)
        except Exception as exc:
            raise ActionError("Error SQL: %s" % _msg(exc))
        meta = rs.getMetaData()
        ncols = meta.getColumnCount()
        columns = [meta.getColumnLabel(i) for i in range(1, ncols + 1)]
        types = [meta.getColumnType(i) for i in range(1, ncols + 1)]
        rows = []
        truncated = False
        while rs.next():
            if len(rows) >= max_rows:
                truncated = True
                break
            row = []
            for i in range(1, ncols + 1):
                t = types[i - 1]
                if t in _NUMERIC:
                    v = rs.getDouble(i)
                    v = None if rs.wasNull() else (int(v) if float(v).is_integer() else v)
                else:
                    v = rs.getString(i)
                    if rs.wasNull():
                        v = None
                row.append(v)
            rows.append(row)
        return columns, rows, truncated
    finally:
        conn.close()


def describe_table(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "base")
    conn = _connection(doc)
    try:
        tables = conn.getTables()
        if not tables.hasByName(inp["table"]):
            raise ActionError(
                "No existe la tabla %r. Tablas: %s"
                % (inp["table"], ", ".join(tables.getElementNames()))
            )
        cols = tables.getByName(inp["table"]).getColumns()
        columns = []
        for name in cols.getElementNames():
            col = cols.getByName(name)
            columns.append(
                {"name": name, "type": col.TypeName, "nullable": col.IsNullable != 0}
            )
    finally:
        conn.close()
    _, sample, _ = _run(doc, 'SELECT * FROM "%s"' % inp["table"].replace('"', '""'), 5)
    return {"table": inp["table"], "columns": columns, "sample_rows": sample}


def query(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "base")
    columns, rows, truncated = _run(doc, inp["sql"], int(inp.get("max_rows", 200)))
    out = {"columns": columns, "rows": rows, "row_count": len(rows)}
    if truncated:
        out["note"] = "Resultado recortado; hay más filas. Usa filtros o max_rows."
    return out


def save_query(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "base")
    sql = check_select(inp["sql"])
    _run(doc, sql, 1)  # valida que funciona
    qdefs = doc.DataSource.getQueryDefinitions()
    q = qdefs.createInstance()
    q.Command = sql
    q.EscapeProcessing = True
    if qdefs.hasByName(inp["name"]):
        qdefs.replaceByName(inp["name"], q)
        replaced = True
    else:
        qdefs.insertByName(inp["name"], q)
        replaced = False
    doc.store()
    return {"query": inp["name"], "replaced": replaced}


def export(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "base")
    columns, rows, truncated = _run(doc, inp["sql"], int(inp.get("max_rows", 5000)))
    title = inp.get("title") or "Resultado de consulta"
    table = [columns] + rows
    if inp["target"] == "calc":
        new_id, _ = session.create("calc", title)
        calc_mod.write_range(session, {"doc": new_id, "start_cell": "A1", "values": table})
        calc_mod.format_range(
            session,
            {"doc": new_id, "range": "A1:%s1" % _col(len(columns)), "bold": True, "autofit": True},
        )
    else:
        new_id, _ = session.create("writer", title)
        writer_mod.insert_text(
            session,
            {"doc": new_id, "text": title, "position": "start", "paragraph_style": "Heading 1"},
        )
        writer_mod.insert_table(session, {"doc": new_id, "rows": table, "position": "end"})
    out = {"doc": new_id, "kind": inp["target"], "rows": len(rows)}
    if truncated:
        out["note"] = "Se exportaron solo las primeras %d filas." % len(rows)
    return out


def _col(n: int) -> str:
    from .unoutil import index_to_col

    return index_to_col(max(n, 1) - 1)


ACTIONS = {
    "base_list_tables": list_tables,
    "base_describe_table": describe_table,
    "base_query": query,
    "base_save_query": save_query,
    "base_export": export,
}
