"""Acciones de Calc."""

from __future__ import annotations

import uno
from com.sun.star.awt import Point, Rectangle, Size  # noqa: F401
from com.sun.star.lang import Locale
from com.sun.star.sheet.DataPilotFieldOrientation import COLUMN, DATA, ROW
from com.sun.star.table import CellAddress, CellRangeAddress  # noqa: F401

from .unoutil import ActionError, cell_name, col_to_index, color_to_int, parse_cell, range_name

BOLD = 150.0
NORMAL = 100.0


def _sheet(doc, name: str | None):
    sheets = doc.getSheets()
    if name:
        if not sheets.hasByName(name):
            raise ActionError(
                "No existe la hoja %r. Hojas: %s" % (name, ", ".join(sheets.getElementNames()))
            )
        return sheets.getByName(name)
    try:
        return doc.getCurrentController().getActiveSheet()
    except Exception:
        return sheets.getByIndex(0)


def _used_range(sheet):
    cursor = sheet.createCursor()
    cursor.gotoStartOfUsedArea(False)
    cursor.gotoEndOfUsedArea(True)
    return cursor


def _range(doc, sheet, ref: str):
    ref = (ref or "").strip()
    if ref.lower() == "used":
        return _used_range(sheet)
    if ref.lower() == "selection":
        sel = doc.getCurrentController().getSelection()
        if not hasattr(sel, "getRangeAddress"):
            raise ActionError("La selección no es un rango simple.")
        return sel
    try:
        return sheet.getCellRangeByName(ref.replace("$", ""))
    except Exception:
        raise ActionError("Rango no válido: %r (usa por ejemplo A1:D20)." % ref)


def info(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "calc")
    sheets = doc.getSheets()
    out = []
    for i in range(sheets.getCount()):
        sh = sheets.getByIndex(i)
        used = _used_range(sh).getRangeAddress()
        out.append({"name": sh.getName(), "used_range": range_name(used)})
    result = {"sheets": out}
    try:
        ctrl = doc.getCurrentController()
        result["active_sheet"] = ctrl.getActiveSheet().getName()
        sel = ctrl.getSelection()
        if hasattr(sel, "getRangeAddress"):
            result["selection"] = range_name(sel.getRangeAddress())
    except Exception:
        pass
    return result


def _cell_out(value, formula):
    if isinstance(formula, str) and formula.startswith("="):
        return {"f": formula, "v": value}
    return value


def read_range(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "calc")
    sheet = _sheet(doc, inp.get("sheet"))
    rng = _range(doc, sheet, inp["range"])
    addr = rng.getRangeAddress()
    rows = addr.EndRow - addr.StartRow + 1
    cols = addr.EndColumn - addr.StartColumn + 1
    max_cells = int(inp.get("max_cells", 2000))
    note = None
    if rows * cols > max_cells:
        rows = max(1, max_cells // cols)
        rng = sheet.getCellRangeByPosition(
            addr.StartColumn, addr.StartRow, addr.EndColumn, addr.StartRow + rows - 1
        )
        note = "Rango recortado a %d filas; lee el resto desde la fila %d." % (
            rows, addr.StartRow + rows + 1
        )
    data = rng.getDataArray()
    formulas = rng.getFormulaArray()
    values = [
        [_cell_out(v, f) for v, f in zip(drow, frow)] for drow, frow in zip(data, formulas)
    ]
    out = {
        "sheet": sheet.getName(),
        "range": range_name(rng.getRangeAddress()),
        "values": values,
    }
    if note:
        out["note"] = note
    return out


def _set_cell(cell, value) -> None:
    if value is None:
        cell.setString("")
    elif isinstance(value, bool):
        cell.setValue(1.0 if value else 0.0)
    elif isinstance(value, (int, float)):
        cell.setValue(float(value))
    elif isinstance(value, str) and value.startswith("="):
        cell.setFormula(value)
    else:
        cell.setString(str(value))


def write_range(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "calc")
    sheet = _sheet(doc, inp.get("sheet"))
    col0, row0 = parse_cell(inp["start_cell"])
    count = 0
    width = 0
    for r, row in enumerate(inp["values"]):
        width = max(width, len(row))
        for c, value in enumerate(row):
            _set_cell(sheet.getCellByPosition(col0 + c, row0 + r), value)
            count += 1
    end = cell_name(col0 + max(width, 1) - 1, row0 + max(len(inp["values"]), 1) - 1)
    errors = []
    for r, row in enumerate(inp["values"]):
        for c, value in enumerate(row):
            if isinstance(value, str) and value.startswith("="):
                cell = sheet.getCellByPosition(col0 + c, row0 + r)
                if cell.getError():
                    errors.append("%s: error %d" % (cell_name(col0 + c, row0 + r), cell.getError()))
    out = {"written_cells": count, "range": "%s:%s" % (cell_name(col0, row0), end)}
    if errors:
        out["formula_errors"] = errors
    return out


def add_sheet(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "calc")
    sheets = doc.getSheets()
    if sheets.hasByName(inp["name"]):
        raise ActionError("Ya existe una hoja llamada %r." % inp["name"])
    sheets.insertNewByName(inp["name"], sheets.getCount())
    return {"sheet": inp["name"]}


def format_range(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "calc")
    sheet = _sheet(doc, inp.get("sheet"))
    rng = _range(doc, sheet, inp["range"])
    if inp.get("number_format"):
        fmts = doc.getNumberFormats()
        locale = rng.CharLocale if rng.CharLocale.Language else Locale("en", "US", "")
        code = inp["number_format"]
        key = fmts.queryKey(code, locale, False)
        if key == -1:
            try:
                key = fmts.addNew(code, locale)
            except Exception:
                key = fmts.queryKey(code, Locale("en", "US", ""), False)
                if key == -1:
                    key = fmts.addNew(code, Locale("en", "US", ""))
        rng.NumberFormat = key
    if "bold" in inp:
        rng.CharWeight = BOLD if inp["bold"] else NORMAL
    if inp.get("background"):
        rng.CellBackColor = color_to_int(inp["background"])
    if inp.get("autofit"):
        cols = rng.getColumns()
        for i in range(cols.getCount()):
            cols.getByIndex(i).OptimalWidth = True
    return {"formatted": range_name(rng.getRangeAddress())}


def sort(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "calc")
    sheet = _sheet(doc, inp.get("sheet"))
    rng = _range(doc, sheet, inp["range"])
    column = inp["column"]
    if isinstance(column, str) and not column.isdigit():
        col_idx = col_to_index(column) - rng.getRangeAddress().StartColumn
    else:
        col_idx = int(column)
    field = uno.createUnoStruct("com.sun.star.table.TableSortField")
    field.Field = col_idx
    field.IsAscending = not inp.get("descending", False)
    desc = rng.createSortDescriptor()
    for pv in desc:
        if pv.Name == "SortFields":
            pv.Value = uno.Any("[]com.sun.star.table.TableSortField", (field,))
        elif pv.Name == "ContainsHeader":
            pv.Value = bool(inp.get("has_header", True))
    uno.invoke(rng, "sort", (desc,))
    return {"sorted": range_name(rng.getRangeAddress())}


def clean_range(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "calc")
    sheet = _sheet(doc, inp.get("sheet"))
    rng = _range(doc, sheet, inp["range"])
    addr = rng.getRangeAddress()
    data = [list(r) for r in rng.getDataArray()]
    formulas = rng.getFormulaArray()
    rows = []
    for drow, frow in zip(data, formulas):
        row = []
        for v, f in zip(drow, frow):
            if isinstance(f, str) and f.startswith("="):
                row.append(f)
            elif isinstance(v, str) and inp.get("trim", True):
                row.append(" ".join(v.split()))
            else:
                row.append(v)
        rows.append(row)
    header = []
    if inp.get("has_header", True) and rows:
        header, rows = [rows[0]], rows[1:]
    original = len(rows)
    removed_empty = removed_dup = 0
    if inp.get("remove_empty_rows", True):
        kept = [r for r in rows if any(c not in ("", None) for c in r)]
        removed_empty = len(rows) - len(kept)
        rows = kept
    if inp.get("remove_duplicates", False):
        seen, kept = set(), []
        for r in rows:
            key = tuple(r)
            if key in seen:
                continue
            seen.add(key)
            kept.append(r)
        removed_dup = len(rows) - len(kept)
        rows = kept
    final = header + rows
    from com.sun.star.sheet.CellFlags import VALUE, DATETIME, STRING, FORMULA

    rng.clearContents(VALUE | DATETIME | STRING | FORMULA)
    for r, row in enumerate(final):
        for c, value in enumerate(row):
            if value == "":
                continue
            _set_cell(sheet.getCellByPosition(addr.StartColumn + c, addr.StartRow + r), value)
    return {
        "rows_before": original,
        "rows_after": len(rows),
        "removed_empty": removed_empty,
        "removed_duplicates": removed_dup,
    }


_CHART_TYPES = {
    "column": ("com.sun.star.chart.BarDiagram", False),
    "bar": ("com.sun.star.chart.BarDiagram", True),
    "line": ("com.sun.star.chart.LineDiagram", None),
    "pie": ("com.sun.star.chart.PieDiagram", None),
    "area": ("com.sun.star.chart.AreaDiagram", None),
    "scatter": ("com.sun.star.chart.XYDiagram", None),
}


def create_chart(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "calc")
    sheet = _sheet(doc, inp.get("sheet"))
    rng = _range(doc, sheet, inp["data_range"])
    addr = rng.getRangeAddress()
    charts = sheet.getCharts()
    name = inp.get("name") or "Grafico%d" % (charts.getCount() + 1)
    base, i = name, 1
    while charts.hasByName(name):
        i += 1
        name = "%s_%d" % (base, i)
    if inp.get("anchor_cell"):
        col, row = parse_cell(inp["anchor_cell"])
    else:
        col, row = addr.EndColumn + 2, addr.StartRow
    pos = sheet.getCellByPosition(col, row).Position
    rect = Rectangle(pos.X, pos.Y, 16000, 9000)
    charts.addNewByName(name, rect, (addr,), True, True)
    chart = charts.getByName(name).getEmbeddedObject()
    service, vertical = _CHART_TYPES[inp["chart_type"]]
    diagram = chart.createInstance(service)
    chart.setDiagram(diagram)
    if vertical is not None:
        chart.getDiagram().Vertical = vertical
    if inp.get("title"):
        chart.HasMainTitle = True
        chart.getTitle().String = inp["title"]
    return {"chart": name, "anchor": cell_name(col, row)}


_FUNCS = {"sum": "SUM", "count": "COUNT", "average": "AVERAGE", "max": "MAX", "min": "MIN"}


def create_pivot(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "calc")
    src_sheet = _sheet(doc, inp.get("sheet"))
    rng = _range(doc, src_sheet, inp["source_range"])
    target_sheet = _sheet(doc, inp.get("target_sheet")) if inp.get("target_sheet") else src_sheet
    tables = target_sheet.getDataPilotTables()
    desc = tables.createDataPilotDescriptor()
    desc.setSourceRange(rng.getRangeAddress())
    fields = desc.getDataPilotFields()
    names = [fields.getByIndex(i).getName() for i in range(fields.getCount())]

    def field(name):
        for i, n in enumerate(names):
            if n == name or n.strip().lower() == name.strip().lower():
                return fields.getByIndex(i)
        raise ActionError("No existe el campo %r. Campos: %s" % (name, ", ".join(names)))

    for n in inp["row_fields"]:
        field(n).Orientation = ROW
    for n in inp.get("column_fields", []):
        field(n).Orientation = COLUMN
    df = field(inp["data_field"])
    df.Orientation = DATA
    df.Function = uno.Enum("com.sun.star.sheet.GeneralFunction", _FUNCS[inp.get("function", "sum")])
    col, row = parse_cell(inp["target_cell"])
    target = CellAddress(target_sheet.getRangeAddress().Sheet, col, row)
    name = inp.get("name") or "TablaDinamica%d" % (tables.getCount() + 1)
    tables.insertNewByName(name, target, desc)
    return {"pivot": name, "sheet": target_sheet.getName(), "at": cell_name(col, row)}


ACTIONS = {
    "calc_info": info,
    "calc_read_range": read_range,
    "calc_write_range": write_range,
    "calc_add_sheet": add_sheet,
    "calc_format_range": format_range,
    "calc_sort": sort,
    "calc_clean_range": clean_range,
    "calc_create_chart": create_chart,
    "calc_create_pivot": create_pivot,
}
