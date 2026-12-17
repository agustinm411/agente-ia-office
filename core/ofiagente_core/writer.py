"""Acciones de Writer."""

from __future__ import annotations

from com.sun.star.awt.FontSlant import ITALIC, NONE as SLANT_NONE
from com.sun.star.text.ControlCharacter import PARAGRAPH_BREAK

from .unoutil import ActionError, color_to_int, props, to_url

BOLD = 150.0
NORMAL = 100.0


def _elements(doc) -> list:
    """Elementos de primer nivel del cuerpo: párrafos y tablas, en orden."""
    out = []
    enum = doc.getText().createEnumeration()
    while enum.hasMoreElements():
        out.append(enum.nextElement())
    return out


def _is_table(el) -> bool:
    return el.supportsService("com.sun.star.text.TextTable")


def _table_text(el) -> str:
    try:
        rows = el.getDataArray()
        return "[Tabla %s: %s]" % (
            el.getName(),
            " | ".join(" ; ".join(str(c) for c in r) for r in rows[:20]),
        )
    except Exception:
        return "[Tabla]"


def read(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "writer")
    if inp.get("scope") == "selection":
        return {"selection": _selection_text(doc)}
    start = int(inp.get("start", 0))
    limit = int(inp.get("limit", 400))
    els = _elements(doc)
    items = []
    for i, el in enumerate(els[start:start + limit], start=start):
        if _is_table(el):
            items.append({"i": i, "table": _table_text(el)})
        else:
            items.append({"i": i, "style": el.ParaStyleName, "text": el.getString()})
    result = {"total_paragraphs": len(els), "paragraphs": items}
    if start + limit < len(els):
        result["note"] = "Hay más párrafos; usa start=%d para seguir." % (start + limit)
    return result


def _selection_text(doc) -> str:
    try:
        sel = doc.getCurrentController().getSelection()
        parts = []
        for i in range(sel.getCount()):
            parts.append(sel.getByIndex(i).getString())
        return "\n".join(parts)
    except Exception:
        return ""


def _check_style(doc, style: str) -> str:
    styles = doc.getStyleFamilies().getByName("ParagraphStyles")
    if styles.hasByName(style):
        return style
    low = style.lower()
    for name in styles.getElementNames():
        st = styles.getByName(name)
        if name.lower() == low or str(getattr(st, "DisplayName", "")).lower() == low:
            return name
    raise ActionError(
        "El estilo %r no existe. Consulta writer_list_styles." % style
    )


def insert_text(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "writer")
    text_obj = doc.getText()
    position = inp.get("position", "cursor")
    style = _check_style(doc, inp["paragraph_style"]) if inp.get("paragraph_style") else None
    anchor = None
    if position in ("cursor", "replace_selection"):
        try:
            ctrl = doc.getCurrentController()
            if position == "replace_selection":
                sel = ctrl.getSelection()
                if sel.getCount() and sel.getByIndex(0).getString():
                    rng = sel.getByIndex(0)
                    rng.setString("")
                    anchor = rng.getStart()
            if anchor is None:
                anchor = ctrl.getViewCursor().getStart()
        except Exception:
            anchor = None
    if position == "start":
        anchor = text_obj.getStart()
    if anchor is None:
        anchor = text_obj.getEnd()
    try:
        target_text = anchor.getText()
    except Exception:
        target_text = text_obj
    cursor = target_text.createTextCursorByRange(anchor)
    lines = inp["text"].split("\n")
    if position == "end" and doc.getText().getString():
        target_text.insertControlCharacter(cursor, PARAGRAPH_BREAK, False)
    for i, line in enumerate(lines):
        if i:
            target_text.insertControlCharacter(cursor, PARAGRAPH_BREAK, False)
        target_text.insertString(cursor, line, False)
        if style:
            cursor.ParaStyleName = style
    return {"inserted_paragraphs": len(lines), "chars": len(inp["text"])}


def replace_paragraphs(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "writer")
    els = _elements(doc)
    done = 0
    for change in inp["changes"]:
        idx = change["index"]
        if idx >= len(els) or _is_table(els[idx]):
            raise ActionError("El párrafo %d no existe o es una tabla." % idx)
        els[idx].setString(change["text"])
        done += 1
    return {"replaced": done}


def find_replace(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "writer")
    desc = doc.createReplaceDescriptor()
    desc.SearchString = inp["search"]
    desc.ReplaceString = inp["replace"]
    desc.SearchRegularExpression = bool(inp.get("regex", False))
    desc.SearchCaseSensitive = bool(inp.get("match_case", False))
    return {"replacements": doc.replaceAll(desc)}


def _targets(doc, inp: dict) -> list:
    if inp.get("indexes"):
        els = _elements(doc)
        out = []
        for idx in inp["indexes"]:
            if idx >= len(els):
                raise ActionError("El párrafo %d no existe." % idx)
            out.append(els[idx])
        return out
    sel = doc.getCurrentController().getSelection()
    out = [sel.getByIndex(i) for i in range(sel.getCount())]
    if not out or not any(r.getString() for r in out if hasattr(r, "getString")):
        raise ActionError("No hay texto seleccionado. Indica párrafos con 'indexes'.")
    return out


def apply_style(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "writer")
    style = _check_style(doc, inp["style"])
    targets = _targets(doc, inp)
    for t in targets:
        t.ParaStyleName = style
    return {"styled": len(targets), "style": style}


def format_text(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "writer")
    targets = _targets(doc, inp)
    for t in targets:
        if "bold" in inp:
            t.CharWeight = BOLD if inp["bold"] else NORMAL
        if "italic" in inp:
            t.CharPosture = ITALIC if inp["italic"] else SLANT_NONE
        if "underline" in inp:
            t.CharUnderline = 1 if inp["underline"] else 0
        if "font_size" in inp:
            t.CharHeight = float(inp["font_size"])
        if "font_name" in inp:
            t.CharFontName = inp["font_name"]
        if "color" in inp:
            t.CharColor = color_to_int(inp["color"])
    return {"formatted": len(targets)}


def list_styles(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "writer")
    styles = doc.getStyleFamilies().getByName("ParagraphStyles")
    out = []
    for name in styles.getElementNames():
        st = styles.getByName(name)
        out.append({"name": name, "display": getattr(st, "DisplayName", name), "in_use": st.isInUse()})
    return {"styles": out}


def insert_table(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "writer")
    rows = inp["rows"]
    if not rows or not rows[0]:
        raise ActionError("La tabla no tiene filas.")
    ncols = max(len(r) for r in rows)
    text_obj = doc.getText()
    anchor = text_obj.getEnd()
    if inp.get("position") == "cursor":
        try:
            anchor = doc.getCurrentController().getViewCursor().getStart()
        except Exception:
            pass
    cursor = text_obj.createTextCursorByRange(anchor)
    if inp.get("caption"):
        text_obj.insertControlCharacter(cursor, PARAGRAPH_BREAK, False)
        text_obj.insertString(cursor, inp["caption"], False)
        try:
            cursor.ParaStyleName = _check_style(doc, "Table Contents")
        except ActionError:
            pass
    table = doc.createInstance("com.sun.star.text.TextTable")
    table.initialize(len(rows), ncols)
    text_obj.insertTextContent(cursor, table, False)
    for r, row in enumerate(rows):
        for c in range(ncols):
            value = row[c] if c < len(row) else ""
            cell = table.getCellByPosition(c, r)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cell.setValue(float(value))
            else:
                cell.setString("" if value is None else str(value))
    try:
        table.RepeatHeadline = True
        table.HeaderRowCount = 1
    except Exception:
        pass
    return {"table": table.getName(), "rows": len(rows), "columns": ncols}


def apply_template(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "writer")
    path = session.resolve(inp["template_path"], must_exist=True)
    doc.getStyleFamilies().loadStylesFromURL(
        to_url(path),
        props(
            LoadTextStyles=True,
            LoadPageStyles=True,
            LoadNumberingStyles=True,
            LoadFrameStyles=True,
            OverwriteStyles=True,
        ),
    )
    return {"template": session.relpath(path)}


ACTIONS = {
    "writer_read": read,
    "writer_insert_text": insert_text,
    "writer_replace_paragraphs": replace_paragraphs,
    "writer_find_replace": find_replace,
    "writer_apply_style": apply_style,
    "writer_format_text": format_text,
    "writer_list_styles": list_styles,
    "writer_insert_table": insert_table,
    "writer_apply_template": apply_template,
}
