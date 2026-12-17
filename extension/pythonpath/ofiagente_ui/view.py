"""Vista del chat: la misma interfaz para la ventana flotante y la barra lateral.

Pensada para teclado y lector de pantalla:

* Orden de tabulación = orden visual (mensaje, botones, respuesta, historial).
* Cada campo tiene una etiqueta justo antes, con letra de acceso (Alt+letra).
* Enter envía; Escape cierra la ventana flotante.
* Al llegar una respuesta, el foco pasa al campo «Respuesta».
"""

from __future__ import annotations

import logging

import unohelper
from com.sun.star.awt import XActionListener, XKeyListener, XTopWindowListener, XWindowListener

log = logging.getLogger("ofiagente.ext")

RETURN = 1280
ESCAPE = 1281
POSSIZE = 15

# (tipo, nombre, propiedades). El orden define el orden de tabulación.
CONTROLS = [
    ("FixedText", "lblMessage", {"Label": "~Mensaje (Enter envía)"}),
    ("Edit", "txtMessage", {"HelpText": "Escribe tu petición y pulsa Enter."}),
    ("Button", "btnSend", {"Label": "~Enviar"}),
    ("Button", "btnCancel", {"Label": "Cance~lar petición", "Enabled": False}),
    ("FixedText", "lblResponse", {"Label": "~Respuesta"}),
    ("Edit", "txtResponse", {"MultiLine": True, "ReadOnly": True, "VScroll": True,
                             "HelpText": "Última respuesta del asistente."}),
    ("FixedText", "lblHistory", {"Label": "Con~versación"}),
    ("Edit", "txtHistory", {"MultiLine": True, "ReadOnly": True, "VScroll": True,
                            "HelpText": "Historial de esta conversación."}),
    ("FixedText", "lblStatus", {"Label": "Es~tado"}),
    ("Edit", "txtStatus", {"ReadOnly": True}),
    ("Button", "btnNew", {"Label": "~Nueva conversación"}),
    ("Button", "btnAnnounce", {"Label": "~Anunciar respuesta"}),
    ("Button", "btnLogin", {"Label": "~Vincular este equipo"}),
    ("Button", "btnHelp", {"Label": "Atajos de ~teclado"}),
    ("Button", "btnClose", {"Label": "~Cerrar"}),
]

BUTTON_COMMANDS = {
    "btnSend": "send",
    "btnCancel": "cancel",
    "btnNew": "new",
    "btnAnnounce": "announce",
    "btnLogin": "login",
    "btnHelp": "help",
    "btnClose": "close",
}


class _Actions(unohelper.Base, XActionListener):
    def __init__(self, view):
        self.view = view

    def actionPerformed(self, ev):
        self.view.on_command(ev.ActionCommand)

    def disposing(self, ev):
        pass


class _Keys(unohelper.Base, XKeyListener):
    def __init__(self, view, name):
        self.view = view
        self.name = name

    def keyPressed(self, ev):
        if ev.KeyCode == RETURN and self.name == "txtMessage" and ev.Modifiers == 0:
            self.view.on_command("send")
        elif ev.KeyCode == ESCAPE and self.view.mode == "dialog":
            self.view.on_command("close")

    def keyReleased(self, ev):
        pass

    def disposing(self, ev):
        pass


class _TopWindow(unohelper.Base, XTopWindowListener):
    def __init__(self, view):
        self.view = view

    def windowClosing(self, ev):
        self.view.hide()

    def windowOpened(self, ev): pass
    def windowClosed(self, ev): pass
    def windowMinimized(self, ev): pass
    def windowNormalized(self, ev): pass
    def windowActivated(self, ev): pass
    def windowDeactivated(self, ev): pass
    def disposing(self, ev): pass


class _Resize(unohelper.Base, XWindowListener):
    def __init__(self, view):
        self.view = view

    def windowResized(self, ev):
        size = ev.Source.getPosSize()
        self.view.layout(size.Width, size.Height)

    def windowMoved(self, ev): pass
    def windowShown(self, ev): pass
    def windowHidden(self, ev): pass
    def disposing(self, ev): pass


class ChatView:
    """Construye la interfaz y la conecta con el controlador."""

    def __init__(self, ctx, controller, mode: str, parent_window=None):
        self.ctx = ctx
        self.controller = controller
        self.mode = mode  # "dialog" | "panel"
        smgr = ctx.ServiceManager
        # En la barra lateral se usa un contenedor (ventana hija del panel);
        # un UnoControlDialog crearía una ventana de nivel superior.
        kind_name = "UnoControlDialog" if mode == "dialog" else "UnoControlContainer"
        model = smgr.createInstanceWithContext("com.sun.star.awt.%sModel" % kind_name, ctx)
        if mode == "dialog":
            model.Width, model.Height = 230, 300
            model.Title = "Asistente IA"
            model.Closeable = True
            model.Moveable = True
            try:
                model.Sizeable = True
            except Exception:
                pass
        dialog = smgr.createInstanceWithContext("com.sun.star.awt.%s" % kind_name, ctx)
        dialog.setModel(model)
        for kind, name, props in CONTROLS:
            if mode == "panel" and name == "btnClose":
                continue
            svc = "com.sun.star.awt.UnoControl%sModel" % kind
            if mode == "dialog":
                m = model.createInstance(svc)
                m.Width, m.Height = 50, 12
            else:
                m = smgr.createInstanceWithContext(svc, ctx)
            for k, v in props.items():
                setattr(m, k, v)
            if kind == "FixedText":
                m.NoLabel = False
            if mode == "dialog":
                m.Name = name
                model.insertByName(name, m)  # el diálogo crea el control
            else:
                ctrl = smgr.createInstanceWithContext("com.sun.star.awt.UnoControl%s" % kind, ctx)
                ctrl.setModel(m)
                dialog.addControl(name, ctrl)
        self.dialog = dialog
        toolkit = smgr.createInstanceWithContext("com.sun.star.awt.Toolkit", ctx)
        dialog.createPeer(toolkit, parent_window)
        actions = _Actions(self)
        for name, cmd in BUTTON_COMMANDS.items():
            ctrl = dialog.getControl(name)
            if ctrl is not None:
                ctrl.setActionCommand(cmd)
                ctrl.addActionListener(actions)
        self._key_listeners = []
        for _, name, _ in CONTROLS:
            ctrl = dialog.getControl(name)
            if ctrl is not None and not name.startswith("lbl"):
                kl = _Keys(self, name)
                self._key_listeners.append(kl)
                ctrl.addKeyListener(kl)
        if mode == "dialog":
            dialog.addTopWindowListener(_TopWindow(self))
            dialog.setPosSize(80, 80, 480, 640, POSSIZE)
            dialog.addWindowListener(_Resize(self))
            self.layout(480, 640)
        else:
            dialog.setVisible(True)
            parent_window.addWindowListener(_Resize(self))
            size = parent_window.getPosSize()
            self.layout(max(size.Width, 220), max(size.Height, 420))
        controller.add_view(self)
        self.refresh()

    # ----------------------------------------------------------- disposición
    def layout(self, width: int, height: int) -> None:
        if self.mode == "panel":
            self.dialog.setPosSize(0, 0, width, height, POSSIZE)
        pad, gap, lab, line, btn = 8, 6, 18, 28, 30
        w = max(width - 2 * pad, 120)
        y = pad
        c = self.dialog.getControl

        def place(name, h, x=pad, ww=None):
            ctrl = c(name)
            if ctrl is not None:
                ctrl.setPosSize(x, y, ww if ww is not None else w, h, POSSIZE)

        place("lblMessage", lab)
        y += lab
        place("txtMessage", line)
        y += line + gap
        half = (w - gap) // 2
        place("btnSend", btn, pad, half)
        place("btnCancel", btn, pad + half + gap, half)
        y += btn + gap
        bottom = [n for n in ("btnNew", "btnAnnounce", "btnLogin", "btnHelp", "btnClose") if c(n) is not None]
        cols = 2 if half >= 150 else 1  # panel estrecho: un botón por fila
        rows = (len(bottom) + cols - 1) // cols
        fixed = y + 3 * lab + line + rows * (btn + gap) + 3 * gap + pad
        flexible = max(height - fixed, 120)
        resp_h = int(flexible * 0.45)
        hist_h = flexible - resp_h
        place("lblResponse", lab)
        y += lab
        place("txtResponse", resp_h)
        y += resp_h + gap
        place("lblHistory", lab)
        y += lab
        place("txtHistory", hist_h)
        y += hist_h + gap
        place("lblStatus", lab)
        y += lab
        place("txtStatus", line)
        y += line + gap
        bw = half if cols == 2 else w
        for i, name in enumerate(bottom):
            place(name, btn, pad + (i % cols) * (bw + gap), bw)
            if i % cols == cols - 1 or i == len(bottom) - 1:
                y += btn + gap
        self.min_height = y + pad

    # ----------------------------------------------------------------- estado
    def refresh(self) -> None:
        ctl = self.controller
        c = self.dialog.getControl
        try:
            c("txtHistory").getModel().Text = ctl.history_text()
            c("txtResponse").getModel().Text = ctl.last_response
            c("txtStatus").getModel().Text = ctl.status_text()
            c("btnSend").getModel().Enabled = not ctl.busy
            c("btnCancel").getModel().Enabled = ctl.busy
            c("btnLogin").getModel().Label = (
                "~Vincular este equipo" if not ctl.logged_in() else "Des~vincular este equipo"
            )
            self._scroll_to_end("txtHistory")
        except Exception:
            log.exception("No se pudo actualizar la vista")

    def _scroll_to_end(self, name):
        try:
            from com.sun.star.awt import Selection

            ctrl = self.dialog.getControl(name)
            n = len(ctrl.getModel().Text or "")
            ctrl.setSelection(Selection(n, n))
        except Exception:
            pass

    def focus_message(self, prefill: str | None = None) -> None:
        ctrl = self.dialog.getControl("txtMessage")
        if prefill is not None:
            ctrl.getModel().Text = prefill
        ctrl.setFocus()
        try:
            from com.sun.star.awt import Selection

            n = len(ctrl.getModel().Text or "")
            ctrl.setSelection(Selection(n, n))
        except Exception:
            pass

    def focus_response(self) -> None:
        ctrl = self.dialog.getControl("txtResponse")
        ctrl.setFocus()
        try:
            from com.sun.star.awt import Selection

            ctrl.setSelection(Selection(0, 0))
        except Exception:
            pass

    def message_text(self) -> str:
        return self.dialog.getControl("txtMessage").getModel().Text or ""

    def clear_message(self) -> None:
        self.dialog.getControl("txtMessage").getModel().Text = ""

    def peer(self):
        return self.dialog.getPeer()

    # ------------------------------------------------------------- comandos
    def on_command(self, cmd: str) -> None:
        if cmd == "send":
            text = self.message_text().strip()
            if text:
                self.clear_message()
                self.controller.send(text)
        elif cmd == "close":
            self.hide()
        else:
            self.controller.command(cmd, view=self)

    def show(self) -> None:
        if self.mode == "dialog":
            self.dialog.setVisible(True)
            try:
                self.dialog.toFront()
            except Exception:
                pass

    def hide(self) -> None:
        if self.mode == "dialog":
            self.dialog.setVisible(False)
            self.controller.focus_document()

    def is_visible(self) -> bool:
        try:
            return self.dialog.isVisible()
        except Exception:
            return False

    def dispose(self) -> None:
        self.controller.remove_view(self)
        try:
            self.dialog.dispose()
        except Exception:
            pass
