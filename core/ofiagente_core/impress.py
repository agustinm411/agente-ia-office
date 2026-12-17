"""Acciones de Impress."""

from __future__ import annotations

from .unoutil import ActionError

# Valores de com.sun.star.presentation.AutoLayout
LAYOUTS = {"title": 0, "title_content": 1, "title_only": 19}

TITLE = "com.sun.star.presentation.TitleTextShape"
OUTLINE = "com.sun.star.presentation.OutlinerShape"
SUBTITLE = "com.sun.star.presentation.SubtitleShape"
NOTES = "com.sun.star.presentation.NotesShape"


def _shapes(page) -> list:
    return [page.getByIndex(i) for i in range(page.getCount())]


def _find(page, shape_type):
    for shape in _shapes(page):
        if shape.getShapeType() == shape_type:
            return shape
    return None


def _notes_shape(page):
    try:
        return _find(page.getNotesPage(), NOTES)
    except Exception:
        return None


def _slide_info(i, page) -> dict:
    info = {"index": i, "title": "", "texts": [], "notes": ""}
    for shape in _shapes(page):
        st = shape.getShapeType()
        text = shape.getString() if hasattr(shape, "getString") else ""
        if st == TITLE:
            info["title"] = text
        elif text:
            info["texts"].append(text)
    notes = _notes_shape(page)
    if notes is not None:
        info["notes"] = notes.getString()
    return info


def read(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "impress")
    pages = doc.getDrawPages()
    return {
        "slides": [_slide_info(i, pages.getByIndex(i)) for i in range(pages.getCount())]
    }


def _is_blank(page) -> bool:
    return all(not (s.getString() if hasattr(s, "getString") else "") for s in _shapes(page))


def _fill(doc, page, slide: dict) -> None:
    layout = slide.get("layout") or ("title_content" if slide.get("bullets") else "title")
    page.Layout = LAYOUTS[layout]
    title = _find(page, TITLE)
    if title is None:
        title = _add_text_shape(doc, page, TITLE, 1000, 800, 24000, 2500)
    title.setString(slide.get("title", ""))
    if layout == "title":
        sub = _find(page, SUBTITLE)
        if slide.get("subtitle") or slide.get("bullets"):
            if sub is None:
                sub = _add_text_shape(doc, page, SUBTITLE, 1000, 4000, 24000, 6000)
            sub.setString(slide.get("subtitle") or "\n".join(slide.get("bullets", [])))
    elif layout == "title_content":
        body = _find(page, OUTLINE)
        if body is None:
            body = _add_text_shape(doc, page, OUTLINE, 1000, 3800, 24000, 12000)
        body.setString("\n".join(slide.get("bullets", [])))
    if slide.get("notes"):
        notes = _notes_shape(page)
        if notes is not None:
            notes.setString(slide["notes"])


def _add_text_shape(doc, page, shape_type, x, y, w, h):
    from com.sun.star.awt import Point, Size

    shape = doc.createInstance(shape_type)
    page.add(shape)
    shape.setPosition(Point(x, y))
    shape.setSize(Size(w, h))
    return shape


def add_slides(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "impress")
    pages = doc.getDrawPages()
    slides = inp["slides"]
    if not slides:
        raise ActionError("No hay diapositivas para agregar.")
    position = inp.get("position")
    added = []
    queue = list(slides)
    # Presentación nueva: aprovecha la primera diapositiva vacía.
    if pages.getCount() == 1 and _is_blank(pages.getByIndex(0)) and position in (None, 0):
        _fill(doc, pages.getByIndex(0), queue.pop(0))
        added.append(0)
        position = None
    # La API solo inserta "después de"; la posición mínima es 1 (tras la portada).
    insert_at = pages.getCount() if position is None else max(1, min(position, pages.getCount()))
    for slide in queue:
        page = pages.insertNewByIndex(insert_at - 1)
        _fill(doc, page, slide)
        added.append(insert_at)
        insert_at += 1
    return {"added_indexes": added, "total_slides": pages.getCount()}


def update_slide(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "impress")
    pages = doc.getDrawPages()
    idx = inp["index"]
    if idx >= pages.getCount():
        raise ActionError("La diapositiva %d no existe (hay %d)." % (idx, pages.getCount()))
    page = pages.getByIndex(idx)
    if "title" in inp:
        shape = _find(page, TITLE) or _add_text_shape(doc, page, TITLE, 1000, 800, 24000, 2500)
        shape.setString(inp["title"])
    if "bullets" in inp:
        shape = _find(page, OUTLINE) or _find(page, SUBTITLE)
        if shape is None:
            shape = _add_text_shape(doc, page, OUTLINE, 1000, 3800, 24000, 12000)
        shape.setString("\n".join(inp["bullets"]))
    if "notes" in inp:
        notes = _notes_shape(page)
        if notes is None:
            raise ActionError("Esta diapositiva no tiene área de notas.")
        notes.setString(inp["notes"])
    return _slide_info(idx, page)


def delete_slides(session, inp: dict) -> dict:
    doc = session.get(inp.get("doc"), "impress")
    pages = doc.getDrawPages()
    indexes = sorted(set(inp["indexes"]), reverse=True)
    if len(indexes) >= pages.getCount():
        raise ActionError("No se pueden borrar todas las diapositivas.")
    for idx in indexes:
        if idx >= pages.getCount():
            raise ActionError("La diapositiva %d no existe." % idx)
    for idx in indexes:
        pages.remove(pages.getByIndex(idx))
    return {"deleted": sorted(indexes), "total_slides": pages.getCount()}


ACTIONS = {
    "impress_read": read,
    "impress_add_slides": add_slides,
    "impress_update_slide": update_slide,
    "impress_delete_slides": delete_slides,
}
