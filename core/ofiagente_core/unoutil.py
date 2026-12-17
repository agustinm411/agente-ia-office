"""Utilidades UNO comunes. Solo se importan dentro de LibreOffice o del agente."""

from __future__ import annotations

import os
import re

import uno  # noqa: F401  (disponible en el Python de LibreOffice)
from com.sun.star.beans import PropertyValue


class ActionError(Exception):
    """Error que se devuelve al modelo y al usuario como texto legible."""


def props(**kwargs) -> tuple:
    out = []
    for key, value in kwargs.items():
        pv = PropertyValue()
        pv.Name = key
        pv.Value = value
        out.append(pv)
    return tuple(out)


def to_url(path: str) -> str:
    return uno.systemPathToFileUrl(os.path.abspath(path))


def from_url(url: str) -> str:
    return uno.fileUrlToSystemPath(url)


KIND_SERVICES = (
    ("base", "com.sun.star.sdb.OfficeDatabaseDocument"),
    ("calc", "com.sun.star.sheet.SpreadsheetDocument"),
    ("impress", "com.sun.star.presentation.PresentationDocument"),
    ("writer", "com.sun.star.text.TextDocument"),
)

NEW_URLS = {
    "writer": "private:factory/swriter",
    "calc": "private:factory/scalc",
    "impress": "private:factory/simpress",
}


def doc_kind(component) -> str | None:
    if component is None or not hasattr(component, "supportsService"):
        return None
    for kind, service in KIND_SERVICES:
        try:
            if component.supportsService(service):
                return kind
        except Exception:  # documento cerrado
            return None
    return None


def doc_title(component) -> str:
    try:
        title = component.getTitle() if hasattr(component, "getTitle") else ""
    except Exception:
        title = ""
    if not title:
        try:
            url = component.getURL()
            title = os.path.basename(from_url(url)) if url else ""
        except Exception:
            title = ""
    return title or "(sin título)"


def doc_path(component) -> str:
    try:
        url = component.getURL()
    except Exception:
        return ""
    if not url or not url.startswith("file:"):
        return ""
    return from_url(url)


def color_to_int(value: str) -> int:
    value = (value or "").strip()
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", value):
        raise ActionError("Color no válido: %r. Usa el formato #RRGGBB." % value)
    return int(value.lstrip("#"), 16)


_COL_RE = re.compile(r"^([A-Za-z]{1,3})([0-9]+)$")


def col_to_index(col: str) -> int:
    idx = 0
    for ch in col.upper():
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def index_to_col(idx: int) -> str:
    out = ""
    idx += 1
    while idx:
        idx, rem = divmod(idx - 1, 26)
        out = chr(65 + rem) + out
    return out


def parse_cell(ref: str) -> tuple[int, int]:
    """'B3' -> (col 1, fila 2)."""
    ref = (ref or "").replace("$", "").strip()
    if "." in ref:  # Hoja.A1
        ref = ref.split(".", 1)[1]
    m = _COL_RE.match(ref)
    if not m:
        raise ActionError("Referencia de celda no válida: %r" % ref)
    return col_to_index(m.group(1)), int(m.group(2)) - 1


def cell_name(col: int, row: int) -> str:
    return "%s%d" % (index_to_col(col), row + 1)


def range_name(addr) -> str:
    return "%s:%s" % (
        cell_name(addr.StartColumn, addr.StartRow),
        cell_name(addr.EndColumn, addr.EndRow),
    )
