"""Catálogo único de acciones permitidas.

Cada acción es una herramienta que el modelo puede pedir. El servidor la declara
al modelo; la extensión y el agente local solo ejecutan acciones que aparecen
aquí (lista permitida). Nunca se ejecuta código recibido del servidor.

Campos de cada acción:

* ``name``: identificador.
* ``app``: writer, calc, impress, base, files o email. Sirve para filtrar por
  las apps habilitadas a cada usuario.
* ``where``: ``client`` (extensión o agente local) o ``server`` (correo).
* ``sensitive``: tipo de acción sensible (``send``, ``delete``, ``overwrite``)
  o ``None``. Las sensibles piden confirmación humana según la configuración.
* ``description`` e ``input_schema``: lo que ve el modelo.
"""

from __future__ import annotations

import copy

APPS = ("writer", "calc", "impress", "base", "files", "email")

# Apps que el usuario elige en el panel. "files" va siempre junto a cualquier app
# de documentos, y "email" depende de la app "correo".
USER_APPS = ("writer", "calc", "impress", "base", "email")

_DOC = {
    "type": "string",
    "description": (
        "Identificador del documento sobre el que actuar (lo devuelven "
        "documents_list, document_open y document_create). Si se omite, se usa "
        "el documento activo."
    ),
}


def _obj(props: dict, required: list | None = None) -> dict:
    return {
        "type": "object",
        "properties": props,
        "required": required or [],
        "additionalProperties": False,
    }


_CELL_VALUES = {
    "type": "array",
    "description": (
        "Filas de valores. Cada fila es una lista. Los textos que empiezan "
        "por '=' se escriben como fórmulas (sintaxis en inglés, separador ';' o ',')."
    ),
    "items": {"type": "array", "items": {"type": ["string", "number", "boolean", "null"]}},
}

ACTIONS: list[dict] = [
    # ------------------------------------------------------------------ files
    {
        "name": "documents_list",
        "app": "files",
        "where": "client",
        "sensitive": None,
        "description": (
            "Lista los documentos abiertos en esta sesión con su identificador, "
            "tipo (writer, calc, impress, base) y título. Indica cuál es el activo."
        ),
        "input_schema": _obj({}),
    },
    {
        "name": "files_list",
        "app": "files",
        "where": "client",
        "sensitive": None,
        "description": (
            "Lista archivos de oficina en las carpetas permitidas del usuario "
            "(por defecto, Documentos). Admite subcarpeta y filtro por extensión."
        ),
        "input_schema": _obj(
            {
                "folder": {"type": "string", "description": "Subcarpeta relativa o ruta completa de una carpeta autorizada. Vacío = raíz (o la lista de carpetas autorizadas si hay varias)."},
                "extensions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Por ejemplo ['odt','docx']. Vacío = todas las de oficina.",
                },
            }
        ),
    },
    {
        "name": "document_open",
        "app": "files",
        "where": "client",
        "sensitive": None,
        "description": "Abre un documento de las carpetas permitidas y lo deja como activo.",
        "input_schema": _obj(
            {"path": {"type": "string", "description": "Ruta relativa a la carpeta permitida."}},
            ["path"],
        ),
    },
    {
        "name": "document_create",
        "app": "files",
        "where": "client",
        "sensitive": None,
        "description": (
            "Crea un documento nuevo vacío (writer, calc o impress) y lo deja activo. "
            "Todavía no se guarda en disco: usa document_save para guardarlo."
        ),
        "input_schema": _obj(
            {
                "kind": {"type": "string", "enum": ["writer", "calc", "impress"]},
                "title": {"type": "string", "description": "Título del documento."},
            },
            ["kind"],
        ),
    },
    {
        "name": "document_activate",
        "app": "files",
        "where": "client",
        "sensitive": None,
        "description": "Cambia el documento activo.",
        "input_schema": _obj({"doc": _DOC}, ["doc"]),
    },
    {
        "name": "document_save",
        "app": "files",
        "where": "client",
        "sensitive": "overwrite",
        "description": (
            "Guarda el documento. Sin 'path' guarda en su archivo actual "
            "(sobrescribe). Con 'path' guarda una copia en ese archivo dentro de "
            "las carpetas permitidas; el formato se deduce de la extensión "
            "(.odt, .ods, .odp, .docx, .xlsx, .pptx)."
        ),
        "input_schema": _obj({"doc": _DOC, "path": {"type": "string"}}),
    },
    {
        "name": "document_export_pdf",
        "app": "files",
        "where": "client",
        "sensitive": "overwrite",
        "description": "Exporta el documento a PDF en las carpetas permitidas.",
        "input_schema": _obj({"doc": _DOC, "path": {"type": "string"}}, ["path"]),
    },
    {
        "name": "attachment_prepare",
        "app": "files",
        "where": "client",
        "sensitive": None,
        "description": (
            "Prepara un documento para enviarlo por correo: lo exporta en el "
            "formato pedido y lo sube al servidor. Devuelve attachment_id para "
            "usar en email_send."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "format": {
                    "type": "string",
                    "enum": ["pdf", "native", "docx", "xlsx", "pptx", "odt", "ods", "odp"],
                    "description": "native = formato del archivo tal cual.",
                },
                "filename": {"type": "string", "description": "Nombre del adjunto, sin carpeta."},
            },
            ["format"],
        ),
    },
    # ----------------------------------------------------------------- writer
    {
        "name": "writer_read",
        "app": "writer",
        "where": "client",
        "sensitive": None,
        "description": (
            "Lee texto del documento de Writer: todo o solo la selección. "
            "Devuelve párrafos numerados con su estilo. Para documentos largos usa "
            "start y limit (párrafos)."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "scope": {"type": "string", "enum": ["all", "selection"]},
                "start": {"type": "integer", "minimum": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": 2000},
            }
        ),
    },
    {
        "name": "writer_insert_text",
        "app": "writer",
        "where": "client",
        "sensitive": None,
        "description": (
            "Inserta texto. Cada línea separada por salto de línea es un párrafo. "
            "position: cursor (donde está el cursor), start, end o "
            "replace_selection. paragraph_style opcional (por ejemplo 'Heading 1', "
            "'Text Body', 'List Bullet')."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "text": {"type": "string"},
                "position": {
                    "type": "string",
                    "enum": ["cursor", "start", "end", "replace_selection"],
                },
                "paragraph_style": {"type": "string"},
            },
            ["text"],
        ),
    },
    {
        "name": "writer_replace_paragraphs",
        "app": "writer",
        "where": "client",
        "sensitive": None,
        "description": (
            "Reemplaza el texto de párrafos concretos (índices de writer_read). "
            "Útil para corregir o reformular sin tocar el resto."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "changes": {
                    "type": "array",
                    "items": _obj(
                        {"index": {"type": "integer", "minimum": 0}, "text": {"type": "string"}},
                        ["index", "text"],
                    ),
                },
            },
            ["changes"],
        ),
    },
    {
        "name": "writer_find_replace",
        "app": "writer",
        "where": "client",
        "sensitive": None,
        "description": "Busca y reemplaza en todo el documento. Devuelve cuántos cambios hizo.",
        "input_schema": _obj(
            {
                "doc": _DOC,
                "search": {"type": "string"},
                "replace": {"type": "string"},
                "regex": {"type": "boolean"},
                "match_case": {"type": "boolean"},
            },
            ["search", "replace"],
        ),
    },
    {
        "name": "writer_apply_style",
        "app": "writer",
        "where": "client",
        "sensitive": None,
        "description": "Aplica un estilo de párrafo a párrafos por índice o a la selección.",
        "input_schema": _obj(
            {
                "doc": _DOC,
                "style": {"type": "string"},
                "indexes": {"type": "array", "items": {"type": "integer", "minimum": 0}},
                "selection": {"type": "boolean"},
            },
            ["style"],
        ),
    },
    {
        "name": "writer_format_text",
        "app": "writer",
        "where": "client",
        "sensitive": None,
        "description": (
            "Formato de caracteres para la selección o párrafos por índice: "
            "negrita, cursiva, subrayado, tamaño, fuente y color (hex #RRGGBB)."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "indexes": {"type": "array", "items": {"type": "integer", "minimum": 0}},
                "selection": {"type": "boolean"},
                "bold": {"type": "boolean"},
                "italic": {"type": "boolean"},
                "underline": {"type": "boolean"},
                "font_size": {"type": "number", "minimum": 4, "maximum": 400},
                "font_name": {"type": "string"},
                "color": {"type": "string"},
            }
        ),
    },
    {
        "name": "writer_list_styles",
        "app": "writer",
        "where": "client",
        "sensitive": None,
        "description": "Lista los estilos de párrafo disponibles (nombre interno y visible).",
        "input_schema": _obj({"doc": _DOC}),
    },
    {
        "name": "writer_insert_table",
        "app": "writer",
        "where": "client",
        "sensitive": None,
        "description": "Inserta una tabla al final o en el cursor. La primera fila es el encabezado.",
        "input_schema": _obj(
            {
                "doc": _DOC,
                "rows": _CELL_VALUES,
                "position": {"type": "string", "enum": ["cursor", "end"]},
                "caption": {"type": "string"},
            },
            ["rows"],
        ),
    },
    {
        "name": "writer_apply_template",
        "app": "writer",
        "where": "client",
        "sensitive": None,
        "description": (
            "Carga los estilos de una plantilla (.ott/.odt de las carpetas "
            "permitidas) en el documento."
        ),
        "input_schema": _obj({"doc": _DOC, "template_path": {"type": "string"}}, ["template_path"]),
    },
    # ------------------------------------------------------------------- calc
    {
        "name": "calc_info",
        "app": "calc",
        "where": "client",
        "sensitive": None,
        "description": "Lista las hojas con su rango usado, y la hoja y selección activas.",
        "input_schema": _obj({"doc": _DOC}),
    },
    {
        "name": "calc_read_range",
        "app": "calc",
        "where": "client",
        "sensitive": None,
        "description": (
            "Lee celdas (valores y fórmulas). range en formato A1:D20; 'used' = "
            "rango usado; 'selection' = selección. Como máximo max_cells celdas; "
            "si hay más avisa y hay que leer por partes."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "sheet": {"type": "string", "description": "Nombre de hoja. Vacío = activa."},
                "range": {"type": "string"},
                "max_cells": {"type": "integer", "minimum": 1, "maximum": 20000},
            },
            ["range"],
        ),
    },
    {
        "name": "calc_write_range",
        "app": "calc",
        "where": "client",
        "sensitive": None,
        "description": "Escribe valores y fórmulas a partir de una celda (por ejemplo B2).",
        "input_schema": _obj(
            {
                "doc": _DOC,
                "sheet": {"type": "string"},
                "start_cell": {"type": "string"},
                "values": _CELL_VALUES,
            },
            ["start_cell", "values"],
        ),
    },
    {
        "name": "calc_add_sheet",
        "app": "calc",
        "where": "client",
        "sensitive": None,
        "description": "Agrega una hoja nueva.",
        "input_schema": _obj({"doc": _DOC, "name": {"type": "string"}}, ["name"]),
    },
    {
        "name": "calc_format_range",
        "app": "calc",
        "where": "client",
        "sensitive": None,
        "description": (
            "Formatea un rango: formato numérico (por ejemplo '#.##0', '0,00 %', "
            "'DD/MM/AAAA' o códigos en inglés), negrita, color de fondo #RRGGBB, "
            "ancho de columnas automático."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "sheet": {"type": "string"},
                "range": {"type": "string"},
                "number_format": {"type": "string"},
                "bold": {"type": "boolean"},
                "background": {"type": "string"},
                "autofit": {"type": "boolean"},
            },
            ["range"],
        ),
    },
    {
        "name": "calc_sort",
        "app": "calc",
        "where": "client",
        "sensitive": None,
        "description": "Ordena un rango por una columna (letra o número relativo desde 0).",
        "input_schema": _obj(
            {
                "doc": _DOC,
                "sheet": {"type": "string"},
                "range": {"type": "string"},
                "column": {"type": ["string", "integer"]},
                "descending": {"type": "boolean"},
                "has_header": {"type": "boolean"},
            },
            ["range", "column"],
        ),
    },
    {
        "name": "calc_clean_range",
        "app": "calc",
        "where": "client",
        "sensitive": None,
        "description": (
            "Limpia datos de un rango: quita espacios sobrantes, elimina filas "
            "vacías y, opcionalmente, filas duplicadas. Devuelve un resumen."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "sheet": {"type": "string"},
                "range": {"type": "string"},
                "trim": {"type": "boolean"},
                "remove_empty_rows": {"type": "boolean"},
                "remove_duplicates": {"type": "boolean"},
                "has_header": {"type": "boolean"},
            },
            ["range"],
        ),
    },
    {
        "name": "calc_create_chart",
        "app": "calc",
        "where": "client",
        "sensitive": None,
        "description": (
            "Crea un gráfico a partir de un rango con encabezados. chart_type: "
            "column, bar, line, pie, area, scatter."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "sheet": {"type": "string"},
                "data_range": {"type": "string"},
                "chart_type": {
                    "type": "string",
                    "enum": ["column", "bar", "line", "pie", "area", "scatter"],
                },
                "title": {"type": "string"},
                "anchor_cell": {"type": "string", "description": "Celda donde se coloca."},
                "name": {"type": "string"},
            },
            ["data_range", "chart_type"],
        ),
    },
    {
        "name": "calc_create_pivot",
        "app": "calc",
        "where": "client",
        "sensitive": None,
        "description": (
            "Crea una tabla dinámica. Los campos se nombran por su encabezado. "
            "function: sum, count, average, max, min."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "sheet": {"type": "string"},
                "source_range": {"type": "string"},
                "target_sheet": {"type": "string"},
                "target_cell": {"type": "string"},
                "row_fields": {"type": "array", "items": {"type": "string"}},
                "column_fields": {"type": "array", "items": {"type": "string"}},
                "data_field": {"type": "string"},
                "function": {"type": "string", "enum": ["sum", "count", "average", "max", "min"]},
                "name": {"type": "string"},
            },
            ["source_range", "target_cell", "row_fields", "data_field"],
        ),
    },
    # ---------------------------------------------------------------- impress
    {
        "name": "impress_read",
        "app": "impress",
        "where": "client",
        "sensitive": None,
        "description": "Lee las diapositivas: número, título, textos y notas.",
        "input_schema": _obj({"doc": _DOC}),
    },
    {
        "name": "impress_add_slides",
        "app": "impress",
        "where": "client",
        "sensitive": None,
        "description": (
            "Agrega diapositivas con título y viñetas (y notas opcionales). "
            "position: índice desde 0 donde insertar; omitido = al final. "
            "layout: title (portada), title_content (título y viñetas), title_only."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "slides": {
                    "type": "array",
                    "items": _obj(
                        {
                            "title": {"type": "string"},
                            "bullets": {"type": "array", "items": {"type": "string"}},
                            "subtitle": {"type": "string"},
                            "notes": {"type": "string"},
                            "layout": {
                                "type": "string",
                                "enum": ["title", "title_content", "title_only"],
                            },
                        },
                        ["title"],
                    ),
                },
                "position": {"type": "integer", "minimum": 0},
            },
            ["slides"],
        ),
    },
    {
        "name": "impress_update_slide",
        "app": "impress",
        "where": "client",
        "sensitive": None,
        "description": "Cambia título, viñetas o notas de una diapositiva (índice desde 0).",
        "input_schema": _obj(
            {
                "doc": _DOC,
                "index": {"type": "integer", "minimum": 0},
                "title": {"type": "string"},
                "bullets": {"type": "array", "items": {"type": "string"}},
                "notes": {"type": "string"},
            },
            ["index"],
        ),
    },
    {
        "name": "impress_delete_slides",
        "app": "impress",
        "where": "client",
        "sensitive": "delete",
        "description": "Borra diapositivas por índice (desde 0).",
        "input_schema": _obj(
            {"doc": _DOC, "indexes": {"type": "array", "items": {"type": "integer", "minimum": 0}}},
            ["indexes"],
        ),
    },
    # ------------------------------------------------------------------- base
    {
        "name": "base_list_tables",
        "app": "base",
        "where": "client",
        "sensitive": None,
        "description": "Lista tablas y consultas guardadas de la base de datos (.odb).",
        "input_schema": _obj({"doc": _DOC}),
    },
    {
        "name": "base_describe_table",
        "app": "base",
        "where": "client",
        "sensitive": None,
        "description": "Columnas de una tabla con su tipo, más 5 filas de ejemplo.",
        "input_schema": _obj({"doc": _DOC, "table": {"type": "string"}}, ["table"]),
    },
    {
        "name": "base_query",
        "app": "base",
        "where": "client",
        "sensitive": None,
        "description": (
            "Ejecuta una consulta SQL de solo lectura (SELECT) y devuelve filas. "
            "Usa comillas dobles para nombres de tablas y columnas."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "sql": {"type": "string"},
                "max_rows": {"type": "integer", "minimum": 1, "maximum": 5000},
            },
            ["sql"],
        ),
    },
    {
        "name": "base_save_query",
        "app": "base",
        "where": "client",
        "sensitive": "overwrite",
        "description": "Guarda una consulta SELECT con nombre dentro del archivo .odb.",
        "input_schema": _obj(
            {"doc": _DOC, "name": {"type": "string"}, "sql": {"type": "string"}},
            ["name", "sql"],
        ),
    },
    {
        "name": "base_export",
        "app": "base",
        "where": "client",
        "sensitive": None,
        "description": (
            "Ejecuta un SELECT y lleva el resultado a un documento nuevo: "
            "target calc (hoja) o writer (informe con tabla y título). El "
            "documento nuevo queda activo para seguir trabajando."
        ),
        "input_schema": _obj(
            {
                "doc": _DOC,
                "sql": {"type": "string"},
                "target": {"type": "string", "enum": ["calc", "writer"]},
                "title": {"type": "string"},
                "max_rows": {"type": "integer", "minimum": 1, "maximum": 20000},
            },
            ["sql", "target"],
        ),
    },
    # ------------------------------------------------------------------ email
    {
        "name": "email_send",
        "app": "email",
        "where": "server",
        "sensitive": "send",
        "description": (
            "Envía un correo desde la cuenta conectada del usuario, con adjuntos "
            "preparados con attachment_prepare."
        ),
        "input_schema": _obj(
            {
                "to": {"type": "array", "items": {"type": "string"}},
                "cc": {"type": "array", "items": {"type": "string"}},
                "subject": {"type": "string"},
                "body": {"type": "string"},
                "attachment_ids": {"type": "array", "items": {"type": "string"}},
            },
            ["to", "subject", "body"],
        ),
    },
]

ACTIONS_BY_NAME = {a["name"]: a for a in ACTIONS}

SENSITIVE_KINDS = ("send", "delete", "overwrite")


HOSTS = ("libreoffice", "office")

# Acciones que el complemento de Microsoft Office (Word, Excel y PowerPoint)
# sabe ejecutar sobre el documento activo. El permiso sigue siendo el de la app
# equivalente del plan: writer = Word, calc = Excel, impress = PowerPoint.
OFFICE_ACTIONS = (
    "writer_read", "writer_insert_text", "writer_replace_paragraphs", "writer_find_replace",
    "writer_apply_style", "writer_format_text", "writer_list_styles", "writer_insert_table",
    "calc_info", "calc_read_range", "calc_write_range", "calc_add_sheet", "calc_format_range",
    "calc_sort", "calc_clean_range", "calc_create_chart",
    "impress_read", "impress_add_slides", "impress_update_slide", "impress_delete_slides",
    "email_send",
)

# Lo que cambia en la descripción cuando la acción corre en Microsoft Office.
OFFICE_DESCRIPTIONS = {
    "writer_insert_text": (
        "Inserta texto en el documento de Word. Cada línea separada por salto de línea es "
        "un párrafo. position: cursor (donde está el cursor), start, end o "
        "replace_selection. paragraph_style opcional: nombre de estilo de Word en inglés "
        "(por ejemplo 'Heading 1', 'Normal', 'List Bullet', 'Title')."
    ),
    "writer_apply_style": (
        "Aplica un estilo de párrafo de Word (nombre en inglés, por ejemplo 'Heading 1', "
        "'Normal', 'Title') a párrafos por índice o a la selección."
    ),
    "writer_list_styles": "Lista los estilos de párrafo disponibles en el documento de Word.",
    "calc_format_range": (
        "Formatea un rango de Excel: formato numérico (códigos de Excel, por ejemplo "
        "'#,##0', '0.00%', 'dd/mm/yyyy'), negrita, color de fondo #RRGGBB, ancho de "
        "columnas automático."
    ),
    "impress_read": "Lee las diapositivas de PowerPoint: número y textos de cada una.",
    "impress_add_slides": (
        "Agrega diapositivas a PowerPoint con título y viñetas. position: índice desde 0 "
        "donde insertar; omitido = al final. layout: title (portada), title_content "
        "(título y viñetas), title_only. Las notas del orador no se pueden escribir desde "
        "el complemento."
    ),
    "impress_update_slide": (
        "Cambia el título o las viñetas de una diapositiva de PowerPoint (índice desde 0). "
        "Las notas del orador no se pueden cambiar desde el complemento."
    ),
    "email_send": "Envía un correo (sin adjuntos) desde la cuenta conectada del usuario.",
}


def _strip_doc(schema: dict) -> dict:
    schema = copy.deepcopy(schema)
    for key in ("doc", "attachment_ids"):  # sin documentos por id ni adjuntos en Office
        schema.get("properties", {}).pop(key, None)
    return schema


def tools_for(apps: list[str] | tuple[str, ...], host: str = "libreoffice") -> list[dict]:
    """Herramientas (formato API de Anthropic) para las apps indicadas.

    ``files`` se incluye si hay al menos una app de documentos. Con
    ``host="office"`` solo se ofrecen las acciones del complemento de Office,
    sobre el documento activo (sin parámetro ``doc``).
    """
    enabled = set(apps)
    if enabled & {"writer", "calc", "impress", "base"}:
        enabled.add("files")
    if "email" in enabled:
        enabled.add("files")  # attachment_prepare
    tools = []
    for action in ACTIONS:
        if action["app"] not in enabled:
            continue
        if host == "office":
            if action["name"] not in OFFICE_ACTIONS:
                continue
            tools.append(
                {
                    "name": action["name"],
                    "description": OFFICE_DESCRIPTIONS.get(action["name"], action["description"]),
                    "input_schema": _strip_doc(action["input_schema"]),
                }
            )
            continue
        tools.append(
            {
                "name": action["name"],
                "description": action["description"],
                "input_schema": copy.deepcopy(action["input_schema"]),
            }
        )
    return tools


def allowed_on(name: str, host: str = "libreoffice") -> bool:
    return name in ACTIONS_BY_NAME and (host != "office" or name in OFFICE_ACTIONS)


def is_allowed(name: str) -> bool:
    return name in ACTIONS_BY_NAME


def validate_input(name: str, data: object) -> list[str]:
    """Validación sencilla (tipos y campos obligatorios) sin dependencias."""
    action = ACTIONS_BY_NAME.get(name)
    if action is None:
        return ["acción no permitida: %s" % name]
    errors: list[str] = []
    _validate(action["input_schema"], data, "input", errors)
    return errors


_TYPES = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
    "null": type(None),
}


def _type_ok(expected, value) -> bool:
    names = expected if isinstance(expected, list) else [expected]
    for t in names:
        py = _TYPES[t]
        if t in ("integer", "number") and isinstance(value, bool):
            continue
        if isinstance(value, py):
            return True
    return False


def _validate(schema: dict, value, path: str, errors: list[str]) -> None:
    if "type" in schema and not _type_ok(schema["type"], value):
        errors.append("%s: tipo esperado %s" % (path, schema["type"]))
        return
    if "enum" in schema and value not in schema["enum"]:
        errors.append("%s: valor no permitido (%s)" % (path, ", ".join(map(str, schema["enum"]))))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append("%s: mínimo %s" % (path, schema["minimum"]))
        if "maximum" in schema and value > schema["maximum"]:
            errors.append("%s: máximo %s" % (path, schema["maximum"]))
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in value:
                errors.append("%s.%s: obligatorio" % (path, req))
        for key, sub in value.items():
            if key not in props:
                if schema.get("additionalProperties") is False:
                    errors.append("%s.%s: campo desconocido" % (path, key))
                continue
            _validate(props[key], sub, "%s.%s" % (path, key), errors)
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            _validate(schema["items"], item, "%s[%d]" % (path, i), errors)
