"""Acciones sobre archivos y documentos (abrir, crear, guardar, exportar)."""

from __future__ import annotations

import os
import shutil
import tempfile

from .session import OFFICE_EXTENSIONS
from .unoutil import ActionError, doc_kind, doc_path, props, to_url

FILTERS = {
    ("writer", "odt"): "writer8",
    ("writer", "docx"): "MS Word 2007 XML",
    ("writer", "pdf"): "writer_pdf_Export",
    ("calc", "ods"): "calc8",
    ("calc", "xlsx"): "Calc MS Excel 2007 XML",
    ("calc", "pdf"): "calc_pdf_Export",
    ("impress", "odp"): "impress8",
    ("impress", "pptx"): "Impress MS PowerPoint 2007 XML",
    ("impress", "pdf"): "impress_pdf_Export",
}
NATIVE = {"writer": "odt", "calc": "ods", "impress": "odp", "base": "odb"}
MIME = {
    "pdf": "application/pdf",
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
    "odb": "application/vnd.oasis.opendocument.base",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
MAX_ATTACHMENT = 20 * 1024 * 1024


def documents_list(session, inp: dict) -> dict:
    return {"documents": session.describe()}


def files_list(session, inp: dict) -> dict:
    folder = inp.get("folder") or ""
    exts = {e.lower().lstrip(".") for e in (inp.get("extensions") or OFFICE_EXTENSIONS)}
    if not session.roots:
        from .session import NO_ROOTS

        raise ActionError(NO_ROOTS)
    if not folder and len(session.roots) > 1:
        # Varias carpetas autorizadas: se listan como carpetas de primer nivel.
        return {"folder": None, "subfolders": list(session.roots), "files": [],
                "note": "Hay varias carpetas autorizadas; vuelve a llamar con folder igual a una de ellas."}
    root = session.resolve(folder or ".", must_exist=True) if folder else session.roots[0]
    out = []
    folders = []
    try:
        entries = sorted(os.listdir(root))
    except OSError as exc:
        raise ActionError("No se pudo leer la carpeta: %s" % exc)
    for name in entries:
        if name.startswith("."):
            continue
        full = os.path.join(root, name)
        if os.path.isdir(full):
            folders.append(session.relpath(full))
        elif name.rsplit(".", 1)[-1].lower() in exts:
            out.append({"path": session.relpath(full), "size": os.path.getsize(full)})
        if len(out) >= 500:
            break
    return {"folder": session.relpath(root), "subfolders": folders[:200], "files": out}


def document_open(session, inp: dict) -> dict:
    key, comp = session.open(inp["path"])
    return {"doc": key, "kind": doc_kind(comp)}


def document_create(session, inp: dict) -> dict:
    key, _ = session.create(inp["kind"], inp.get("title", ""))
    return {"doc": key, "kind": inp["kind"]}


def document_activate(session, inp: dict) -> dict:
    comp = session.get(inp["doc"])
    session.active = inp["doc"]
    try:
        if not session.hidden:
            comp.getCurrentController().getFrame().getContainerWindow().setFocus()
    except Exception:
        pass
    return {"doc": inp["doc"], "kind": doc_kind(comp)}


def _filter_for(kind: str, ext: str) -> str:
    f = FILTERS.get((kind, ext))
    if not f:
        raise ActionError("No se puede guardar un documento %s como .%s." % (kind, ext))
    return f


def document_save(session, inp: dict) -> dict:
    comp = session.get(inp.get("doc"))
    kind = doc_kind(comp)
    if not inp.get("path"):
        if not comp.hasLocation():
            raise ActionError("El documento no tiene archivo aún: indica 'path'.")
        if comp.isReadonly():
            raise ActionError("El documento está abierto como solo lectura.")
        comp.store()
        return {"saved": session.relpath(doc_path(comp))}
    path = session.resolve(inp["path"])
    ext = path.rsplit(".", 1)[-1].lower() if "." in os.path.basename(path) else ""
    if not ext:
        ext = NATIVE[kind]
        path += "." + ext
    if ext == "pdf":
        raise ActionError("Para PDF usa document_export_pdf.")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    existed = os.path.exists(path)
    filt = _filter_for(kind, ext)
    if not comp.hasLocation() and ext == NATIVE.get(kind):
        comp.storeAsURL(to_url(path), props(FilterName=filt, Overwrite=True))
    else:
        comp.storeToURL(to_url(path), props(FilterName=filt, Overwrite=True))
    return {"saved": session.relpath(path), "overwritten": existed}


def document_export_pdf(session, inp: dict) -> dict:
    comp = session.get(inp.get("doc"))
    kind = doc_kind(comp)
    path = session.resolve(inp["path"])
    if not path.lower().endswith(".pdf"):
        path += ".pdf"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    existed = os.path.exists(path)
    comp.storeToURL(to_url(path), props(FilterName=_filter_for(kind, "pdf"), Overwrite=True))
    return {"exported": session.relpath(path), "overwritten": existed}


def attachment_prepare(session, inp: dict) -> dict:
    if session.uploader is None:
        raise ActionError("No hay conexión con el servidor para subir adjuntos.")
    comp = session.get(inp.get("doc"))
    kind = doc_kind(comp)
    fmt = inp.get("format", "pdf")
    if fmt == "native":
        fmt = NATIVE[kind]
    base_name = inp.get("filename") or _safe_title(comp)
    base_name = os.path.basename(base_name)
    if base_name.lower().endswith("." + fmt):
        base_name = base_name[: -(len(fmt) + 1)]
    filename = "%s.%s" % (base_name or "documento", fmt)
    tmpdir = tempfile.mkdtemp(prefix="ofiagente-")
    try:
        tmp = os.path.join(tmpdir, filename)
        if kind == "base":
            src = doc_path(comp)
            if fmt != "odb" or not src:
                raise ActionError("Una base de datos solo se puede adjuntar como .odb guardado.")
            shutil.copyfile(src, tmp)
        else:
            comp.storeToURL(to_url(tmp), props(FilterName=_filter_for(kind, fmt), Overwrite=True))
        size = os.path.getsize(tmp)
        if size > MAX_ATTACHMENT:
            raise ActionError("El adjunto pesa %.1f MB; el máximo es 20 MB." % (size / 1e6))
        with open(tmp, "rb") as fh:
            data = fh.read()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    attachment_id = session.uploader(filename, data, MIME.get(fmt, "application/octet-stream"))
    return {"attachment_id": attachment_id, "filename": filename, "size": len(data)}


def _safe_title(comp) -> str:
    from .unoutil import doc_title

    title = doc_title(comp)
    return "".join(ch for ch in title if ch not in '\\/:*?"<>|').strip() or "documento"


ACTIONS = {
    "documents_list": documents_list,
    "files_list": files_list,
    "document_open": document_open,
    "document_create": document_create,
    "document_activate": document_activate,
    "document_save": document_save,
    "document_export_pdf": document_export_pdf,
    "attachment_prepare": attachment_prepare,
}
