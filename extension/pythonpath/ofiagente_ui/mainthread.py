"""Ejecutar código en el hilo principal de LibreOffice (interfaz) y en segundo plano."""

from __future__ import annotations

import logging
import threading

import unohelper
from com.sun.star.awt import XCallback

log = logging.getLogger("ofiagente.ext")


class _Callback(unohelper.Base, XCallback):
    def __init__(self, fn):
        self.fn = fn

    def notify(self, data):
        try:
            self.fn()
        except Exception:
            log.exception("Error en el hilo principal")


_pending = []  # mantiene vivos los callbacks hasta que se ejecutan


def run_on_main(ctx, fn) -> None:
    """Encola ``fn`` para el hilo principal (seguro para tocar la interfaz)."""
    cb = _Callback(fn)
    _pending.append(cb)

    def wrapped():
        try:
            fn()
        finally:
            try:
                _pending.remove(cb)
            except ValueError:
                pass

    cb.fn = wrapped
    async_cb = ctx.ServiceManager.createInstanceWithContext("com.sun.star.awt.AsyncCallback", ctx)
    async_cb.addCallback(cb, None)


def run_in_background(fn, on_done=None, on_error=None, ctx=None) -> threading.Thread:
    """Ejecuta ``fn`` en un hilo; el resultado vuelve al hilo principal."""

    def target():
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001
            log.warning("Error en segundo plano: %s", exc)
            if on_error is not None:
                run_on_main(ctx, lambda: on_error(exc))
            return
        if on_done is not None:
            run_on_main(ctx, lambda: on_done(result))

    t = threading.Thread(target=target, name="ofiagente-red", daemon=True)
    t.start()
    return t
