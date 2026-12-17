"""Ejecuta acciones del catálogo. Punto de entrada común para extensión y agente."""

from __future__ import annotations

import json
import traceback

from . import base, calc, files, impress, writer
from .catalog import ACTIONS_BY_NAME, validate_input
from .unoutil import ActionError

HANDLERS = {}
for _mod in (files, writer, calc, impress, base):
    HANDLERS.update(_mod.ACTIONS)

MAX_RESULT_CHARS = 60000


def run_action(session, name: str, inp: dict, allowed_apps=None) -> dict:
    """Ejecuta ``name`` y devuelve ``{"ok": bool, "output"|"error": ...}``.

    Nunca lanza excepciones: los errores vuelven como texto para el modelo.
    """
    action = ACTIONS_BY_NAME.get(name)
    if action is None or action["where"] != "client" or name not in HANDLERS:
        return {"ok": False, "error": "Acción no permitida en este equipo: %s" % name}
    if allowed_apps is not None and action["app"] != "files" and action["app"] not in allowed_apps:
        return {"ok": False, "error": "La app %s no está habilitada." % action["app"]}
    inp = inp or {}
    errors = validate_input(name, inp)
    if errors:
        return {"ok": False, "error": "Parámetros no válidos: " + "; ".join(errors)}
    undo = _undo_manager(session, inp, action)
    try:
        if undo is not None:
            undo.enterUndoContext("Asistente: %s" % name)
        try:
            output = HANDLERS[name](session, inp)
        finally:
            if undo is not None:
                try:
                    undo.leaveUndoContext()
                except Exception:
                    pass
        text = json.dumps(output, ensure_ascii=False, default=str)
        if len(text) > MAX_RESULT_CHARS:
            output = {
                "truncated": True,
                "note": "Resultado demasiado grande (%d caracteres); pide un rango "
                "o una parte más pequeña." % len(text),
                "preview": text[:MAX_RESULT_CHARS],
            }
        return {"ok": True, "output": output}
    except ActionError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # error UNO u otro
        msg = getattr(exc, "Message", "") or str(exc) or exc.__class__.__name__
        return {
            "ok": False,
            "error": "Error al ejecutar %s: %s" % (name, msg),
            "debug": traceback.format_exc(limit=3),
        }


def _undo_manager(session, inp, action):
    """Agrupa cada acción en un solo paso de Deshacer (Ctrl+Z)."""
    if action["app"] not in ("writer", "calc", "impress"):
        return None
    try:
        doc = session.get(inp.get("doc"))
        return doc.getUndoManager()
    except Exception:
        return None
