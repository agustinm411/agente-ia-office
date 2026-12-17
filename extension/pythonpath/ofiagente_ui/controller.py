"""Controlador del asistente dentro de LibreOffice (uno por proceso)."""

from __future__ import annotations

import logging
import os
import platform
import threading

from com.sun.star.awt.MessageBoxType import INFOBOX, QUERYBOX, WARNINGBOX

from ofiagente_core import config as cfgmod
from ofiagente_core.client import ApiClient, ApiError
from ofiagente_core.executor import run_action
from ofiagente_core.session import Session
from ofiagente_core.unoutil import doc_kind, doc_title

from .mainthread import run_in_background, run_on_main

log = logging.getLogger("ofiagente.ext")

from com.sun.star.awt.MessageBoxButtons import BUTTONS_OK, BUTTONS_YES_NO, DEFAULT_BUTTON_NO
from com.sun.star.awt.MessageBoxResults import YES as RESULT_YES

SHORTCUTS_HELP = """Atajos del asistente:

{keys}

Menú Asistente IA, Cambiar atajos de teclado: elige otras combinaciones.
Menú Asistente IA, Carpetas autorizadas: elige a qué carpetas de este
equipo puede acceder el asistente.

En la ventana del asistente: Enter envía, Escape cierra, Tab recorre los
controles y Alt+letra subrayada activa cada botón o campo.
Cada acción del asistente se deshace con Ctrl+Z en un solo paso."""

APP_NAMES = {"writer": "Writer", "calc": "Calc", "impress": "Impress", "base": "Base"}

_instance = None
_lock = threading.Lock()


def get_controller(ctx):
    global _instance
    with _lock:
        if _instance is None:
            _instance = Controller(ctx)
        return _instance


def _setup_logging():
    try:
        os.makedirs(cfgmod.config_dir(), exist_ok=True)
        handler = logging.FileHandler(os.path.join(cfgmod.config_dir(), "extension.log"), encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        root = logging.getLogger("ofiagente")
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    except Exception:
        pass


class Controller:
    def __init__(self, ctx):
        _setup_logging()
        self.ctx = ctx
        smgr = ctx.ServiceManager
        self.desktop = smgr.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
        self.toolkit = smgr.createInstanceWithContext("com.sun.star.awt.Toolkit", ctx)
        self.cfg = cfgmod.load()
        self.views = []
        self.dialog_view = None
        self.busy = False
        self.turn_id = None
        self.conversation_id = None
        self.history = []  # (rol, texto)
        self.last_response = ""
        self.status = "Listo."
        self.quota = None
        self.session = None
        self.linking = False
        self._generation = 0  # invalida respuestas de peticiones canceladas

    # ------------------------------------------------------------- vistas
    def add_view(self, view):
        self.views.append(view)

    def remove_view(self, view):
        if view in self.views:
            self.views.remove(view)
        if view is self.dialog_view:
            self.dialog_view = None

    def refresh(self):
        for v in list(self.views):
            v.refresh()

    def active_view(self):
        if self.dialog_view is not None and self.dialog_view.is_visible():
            return self.dialog_view
        return self.views[0] if self.views else None

    def open_dialog(self, prefill=None):
        if self.dialog_view is None:
            from .view import ChatView

            self.dialog_view = ChatView(self.ctx, self, "dialog")
        self.dialog_view.show()
        self.dialog_view.focus_message(prefill)
        return self.dialog_view

    # --------------------------------------------------------- utilidades
    def token(self):
        return self.cfg.get("extension_token") or self.cfg.get("agent_token")

    def logged_in(self) -> bool:
        return bool(self.token())

    def client(self) -> ApiClient:
        return ApiClient(self.cfg["server_url"], self.token(), user_agent="OfiAgente-Extension")

    def history_text(self) -> str:
        parts = []
        for role, text in self.history[-40:]:
            parts.append(("Tú: " if role == "user" else "Asistente: ") + text)
        return "\n\n".join(parts)

    def status_text(self) -> str:
        text = self.status
        if self.quota:
            text += " Peticiones: %d de %d este mes." % (self.quota["used"], self.quota["limit"])
        if not self.logged_in():
            text = "Equipo sin vincular. Usa «Vincular este equipo». " + text
        return text

    def set_status(self, text: str):
        self.status = text
        self.refresh()

    def _parent_peer(self):
        view = self.active_view()
        if view is not None and view.mode == "dialog" and view.is_visible():
            return view.peer()
        try:
            return self.desktop.getCurrentFrame().getContainerWindow()
        except Exception:
            return None

    def message_box(self, text: str, title: str = "Asistente IA", kind=INFOBOX,
                    buttons=BUTTONS_OK) -> int:
        parent = self._parent_peer()
        if parent is None:
            log.info("Mensaje sin ventana: %s", text)
            return 0
        box = self.toolkit.createMessageBox(parent, kind, buttons, title, text)
        try:
            return box.execute()
        finally:
            box.dispose()

    def focus_document(self):
        try:
            self.desktop.getCurrentFrame().getContainerWindow().setFocus()
        except Exception:
            pass

    def current_document(self):
        comp = self.desktop.getCurrentComponent()
        return comp if doc_kind(comp) else None

    def ensure_session(self):
        if self.session is None:
            client = self.client()
            self.session = Session(self.ctx, roots=cfgmod.allowed_roots(self.cfg), hidden=False,
                                   uploader=lambda n, d, m: self.client().upload(n, d, m))
            del client
        doc = self.current_document()
        if doc is not None:
            self.session.set_current(doc)
        return self.session

    def build_context(self, doc) -> dict:
        context = {}
        kind = doc_kind(doc)
        if not kind:
            return {"app": "ninguna (no hay documento abierto)"}
        context["app"] = APP_NAMES.get(kind, kind)
        context["title"] = doc_title(doc)
        context["doc"] = self.session.doc_id(doc) if self.session else ""
        try:
            sel = doc.getCurrentController().getSelection()
            if kind == "writer" and hasattr(sel, "getCount") and sel.getCount():
                text = sel.getByIndex(0).getString()
                if text:
                    context["selection"] = text[:4000]
            elif kind == "calc" and hasattr(sel, "getRangeAddress"):
                from ofiagente_core.unoutil import range_name

                sheet = doc.getCurrentController().getActiveSheet().getName()
                context["selection"] = "hoja %s, rango %s" % (sheet, range_name(sel.getRangeAddress()))
            elif kind == "impress":
                page = doc.getCurrentController().getCurrentPage()
                pages = doc.getDrawPages()
                for i in range(pages.getCount()):
                    if pages.getByIndex(i) == page:
                        context["selection"] = "diapositiva actual: índice %d" % i
                        break
        except Exception:
            pass
        return context

    # ----------------------------------------------------------- comandos
    def command(self, cmd: str, view=None, frame=None):
        cmd = cmd.lower()
        if cmd == "open":
            self.open_dialog()
        elif cmd == "askselection":
            doc = self.current_document()
            prefill = "Sobre la selección: "
            if doc is None:
                prefill = ""
            self.open_dialog(prefill)
        elif cmd in ("readlast", "announce"):
            self.message_box(self.last_response or "Todavía no hay respuestas.", "Última respuesta")
        elif cmd == "cancel":
            self.cancel()
        elif cmd == "status":
            busy = "Hay una petición en curso. " if self.busy else "No hay peticiones en curso. "
            self.refresh_quota()
            self.message_box(busy + self.status_text(), "Estado del asistente")
        elif cmd == "new":
            self.new_conversation()
        elif cmd == "togglereader":
            on = not self.cfg.get("reader_mode", False)
            self.cfg = cfgmod.save({"reader_mode": on})
            self.message_box("Modo lector de pantalla %s. %s" % (
                "activado" if on else "desactivado",
                "Cada respuesta se mostrará en una ventana." if on else ""))
        elif cmd == "help":
            self.message_box(self.shortcuts_help(), "Atajos de teclado")
        elif cmd == "login":
            if self.logged_in():
                if self.message_box("¿Desvincular este equipo? Tendrás que autorizarlo de nuevo.",
                                    "Desvincular", QUERYBOX, BUTTONS_YES_NO | DEFAULT_BUTTON_NO) == RESULT_YES:
                    self.cfg = cfgmod.save({"extension_token": None})
                    if self.cfg.get("agent_token"):
                        self.message_box("Este equipo sigue vinculado mediante el agente local. "
                                         "Para quitarlo del todo, revócalo en la web (Mi cuenta).")
                    self.refresh()
            else:
                self.login()
        elif cmd == "settings":
            self.settings_dialog()
        elif cmd == "folders":
            self.folders_dialog()
        elif cmd == "shortcuts":
            self.shortcuts_dialog()
        else:
            log.warning("Comando desconocido: %s", cmd)

    def new_conversation(self):
        if self.busy:
            self.cancel()
        self.conversation_id = None
        self.history = []
        self.last_response = ""
        self.set_status("Nueva conversación.")
        view = self.active_view()
        if view is not None:
            view.focus_message()

    def refresh_quota(self):
        if not self.logged_in():
            return
        try:
            self.quota = self.client().call("GET", "/api/me/quota", timeout=10)
        except ApiError:
            pass

    # ------------------------------------------------------- vinculación
    def login(self):
        if self.linking:
            self.message_box("Ya hay una vinculación en curso. Revisa tu navegador.")
            return
        self.linking = True
        self.set_status("Pidiendo código de vinculación…")
        client = ApiClient(self.cfg["server_url"], None, user_agent="OfiAgente-Extension")
        lo_version = self._lo_version()

        def start():
            return client.device_start("extension", platform.node() or "Equipo", lo_version=lo_version)

        def started(info):
            self._open_browser(info["verification_uri_complete"])
            self.set_status("Autoriza en el navegador. Código: %s" % info["user_code"])
            self.message_box(
                "Se abrió el navegador. Inicia sesión si te lo pide y autoriza el equipo.\n\n"
                "Código: %s\n\nSi el navegador no se abrió, entra a %s y escribe el código."
                % (info["user_code"], info["verification_uri"]),
                "Vincular este equipo")
            run_in_background(lambda: client.device_wait(info["device_code"], info.get("interval", 3),
                                                         info.get("expires_in", 900)),
                              done, failed, self.ctx)

        def done(result):
            self.linking = False
            self.cfg = cfgmod.save({"extension_token": result["token"]})
            self.set_status("Equipo vinculado a %s." % result.get("email", "tu cuenta"))
            self.refresh_quota()
            self.refresh()
            self.message_box("Listo: este equipo quedó vinculado. Ya puedes usar el asistente.")

        def failed(exc):
            self.linking = False
            self.set_status("No se pudo vincular: %s" % exc)
            self.message_box("No se pudo vincular: %s" % exc, kind=WARNINGBOX)

        run_in_background(start, started, failed, self.ctx)

    def _open_browser(self, url):
        try:
            shell = self.ctx.ServiceManager.createInstanceWithContext(
                "com.sun.star.system.SystemShellExecute", self.ctx)
            shell.execute(url, "", 1)  # URIS_ONLY
        except Exception:
            log.exception("No se pudo abrir el navegador")

    def _lo_version(self) -> str:
        try:
            from ofiagente_core.unoutil import props

            cp = self.ctx.ServiceManager.createInstanceWithContext(
                "com.sun.star.configuration.ConfigurationProvider", self.ctx)
            node = cp.createInstanceWithArguments(
                "com.sun.star.configuration.ConfigurationAccess",
                props(nodepath="/org.openoffice.Setup/Product"))
            return node.getByName("ooSetupVersionAboutBox")
        except Exception:
            return ""

    # ----------------------------------------------------------- peticiones
    def send(self, text: str):
        if self.busy:
            self.message_box("Espera a que termine la petición en curso o cancélala con Ctrl+Alt+Mayús+X.")
            return
        if not self.logged_in():
            self.message_box("Primero vincula este equipo con tu cuenta.")
            self.login()
            return
        session = self.ensure_session()
        doc = self.current_document()
        context = self.build_context(doc)
        self.history.append(("user", text))
        self.busy = True
        self._generation += 1
        gen = self._generation
        self.set_status("Pensando…")
        body = {"message": text, "conversation_id": self.conversation_id, "context": context}
        run_in_background(lambda: self.client().call("POST", "/api/chat/turns", body),
                          lambda v: self._on_view(v, gen), lambda e: self._on_error(e, gen), self.ctx)
        del session

    def _on_error(self, exc, gen):
        if gen != self._generation:
            return
        msg = getattr(exc, "message", None) or str(exc)
        if getattr(exc, "status", None) == 401:
            msg = "Este equipo ya no está autorizado. Vuelve a vincularlo."
            self.cfg = cfgmod.save({"extension_token": None})
        self._finish(msg, error=True)

    def _on_view(self, view: dict, gen: int):
        if gen != self._generation:
            return
        self.turn_id = view.get("turn_id")
        self.conversation_id = view.get("conversation_id") or self.conversation_id
        self.quota = view.get("quota") or self.quota
        status = view.get("status")
        progress = view.get("progress") or []
        if progress:
            self.set_status(progress[-1] + "…")
        if status == "waiting_actions":
            self._run_actions(view, gen)
        elif status == "waiting_confirm":
            self._confirm(view, gen)
        elif status in ("done", "cancelled"):
            self._finish(view.get("text") or "Listo.")
        elif status == "error":
            self._finish(view.get("error") or "Ocurrió un error.", error=True)
        else:  # en curso en el servidor: volver a consultar
            def poll():
                import time

                time.sleep(1.5)
                return self.client().call("GET", "/api/chat/turns/%s" % self.turn_id)

            run_in_background(poll, lambda v: self._on_view(v, gen),
                              lambda e: self._on_error(e, gen), self.ctx)

    def _run_actions(self, view, gen):
        session = self.ensure_session()
        results = []
        for action in view.get("actions", []):
            self.set_status("Ejecutando: %s…" % action["name"])
            res = run_action(session, action["name"], action.get("input") or {})
            res.pop("debug", None)
            results.append({"id": action["id"], "ok": res["ok"], "output": res.get("output"),
                            "error": res.get("error")})
        self.set_status("Enviando resultados…")
        turn = view["turn_id"]
        run_in_background(
            lambda: self.client().call("POST", "/api/chat/turns/%s/results" % turn, {"results": results}),
            lambda v: self._on_view(v, gen), lambda e: self._on_error(e, gen), self.ctx)

    def _confirm(self, view, gen):
        c = view["confirm"]
        answer = self.message_box(
            c["description"] + "\n\n¿Autorizas esta acción?",
            "Confirmar acción", QUERYBOX, BUTTONS_YES_NO | DEFAULT_BUTTON_NO)
        approved = answer == RESULT_YES
        self.set_status("Autorizado. Continuando…" if approved else "Rechazado.")
        turn = view["turn_id"]
        run_in_background(
            lambda: self.client().call("POST", "/api/chat/turns/%s/confirm" % turn,
                                       {"id": c["id"], "approved": approved}),
            lambda v: self._on_view(v, gen), lambda e: self._on_error(e, gen), self.ctx)

    def _finish(self, text: str, error: bool = False):
        self.busy = False
        self.turn_id = None
        self.last_response = text
        self.history.append(("assistant", text))
        self.status = "Error." if error else "Respuesta lista."
        self.refresh()
        view = self.active_view()
        if view is not None:
            view.focus_response()
        if self.cfg.get("reader_mode") or error:
            self.message_box(text, "Error" if error else "Respuesta del asistente",
                             WARNINGBOX if error else INFOBOX)
            if view is not None:
                view.focus_message()

    def cancel(self):
        if not self.busy:
            self.set_status("No hay ninguna petición en curso.")
            return
        turn = self.turn_id
        self._generation += 1
        self.busy = False
        self.turn_id = None
        self.history.append(("assistant", "(Petición cancelada)"))
        self.set_status("Petición cancelada.")
        if turn:
            run_in_background(lambda: self.client().call("POST", "/api/chat/turns/%s/cancel" % turn),
                              None, None, self.ctx)

    # ------------------------------------------------- carpetas autorizadas
    def folders_dialog(self):
        """La persona elige en su equipo las carpetas que el asistente puede usar."""
        import unohelper
        from com.sun.star.awt import XActionListener

        smgr = self.ctx.ServiceManager
        model = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialogModel", self.ctx)
        model.Title = "Carpetas autorizadas para el asistente"
        model.Width, model.Height = 260, 150

        def add(kind, name, x, y, w, h, **props):
            m = model.createInstance("com.sun.star.awt.UnoControl%sModel" % kind)
            m.Name = name
            m.PositionX, m.PositionY, m.Width, m.Height = x, y, w, h
            for k, v in props.items():
                setattr(m, k, v)
            model.insertByName(name, m)

        add("FixedText", "lblInfo", 6, 4, 248, 20, MultiLine=True,
            Label="El asistente solo puede abrir, crear y guardar archivos dentro de estas carpetas.")
        add("FixedText", "lblList", 6, 26, 248, 10, Label="~Carpetas autorizadas")
        add("ListBox", "lstRoots", 6, 38, 248, 70, Border=1)
        add("Button", "btnAdd", 6, 114, 80, 16, Label="~Agregar carpeta…")
        add("Button", "btnRemove", 90, 114, 90, 16, Label="~Quitar la seleccionada")
        add("Button", "btnClose", 194, 114, 60, 16, Label="~Cerrar", PushButtonType=1, DefaultButton=True)
        add("FixedText", "lblStatus", 6, 134, 248, 12, Label="")
        dlg = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialog", self.ctx)
        dlg.setModel(model)
        dlg.createPeer(self.toolkit, None)
        lst = dlg.getControl("lstRoots")
        ctl = self

        def fill(select=None):
            roots = cfgmod.allowed_roots(ctl.cfg)
            lst.getModel().StringItemList = tuple(roots) if roots else ("(ninguna: el asistente no puede usar archivos)",)
            if roots:
                idx = roots.index(select) if select in roots else 0
                lst.selectItemPos(idx, True)
            dlg.getControl("btnRemove").getModel().Enabled = bool(roots)
            return roots

        def save(roots, status):
            ctl.cfg = cfgmod.load()
            cfgmod.set_roots(roots)
            ctl.cfg = cfgmod.load()
            ctl.session = None  # la próxima acción usa las carpetas nuevas
            dlg.getControl("lblStatus").getModel().Label = status

        class Buttons(unohelper.Base, XActionListener):
            def actionPerformed(self, ev):
                cmd = ev.ActionCommand
                roots = cfgmod.allowed_roots(ctl.cfg)
                if cmd == "add":
                    picker = smgr.createInstanceWithContext("com.sun.star.ui.dialogs.FolderPicker", ctl.ctx)
                    picker.setTitle("Elige una carpeta para el asistente")
                    if picker.execute() != 1 or not picker.getDirectory():
                        lst.setFocus()
                        return
                    import uno

                    path = os.path.realpath(uno.fileUrlToSystemPath(picker.getDirectory()))
                    if path in roots:
                        dlg.getControl("lblStatus").getModel().Label = "Esa carpeta ya estaba autorizada."
                    else:
                        save(roots + [path], "Carpeta agregada: %s" % path)
                    fill(path)
                    lst.setFocus()
                elif cmd == "remove":
                    pos = lst.getSelectedItemPos()
                    if 0 <= pos < len(roots):
                        gone = roots[pos]
                        if ctl.message_box("¿Quitar el acceso del asistente a %s?" % gone,
                                           kind=QUERYBOX, buttons=BUTTONS_YES_NO | DEFAULT_BUTTON_NO) == RESULT_YES:
                            save([r for r in roots if r != gone], "Carpeta quitada: %s" % gone)
                            fill()
                    lst.setFocus()

            def disposing(self, ev):
                pass

        listener = Buttons()
        for name, cmd in (("btnAdd", "add"), ("btnRemove", "remove")):
            b = dlg.getControl(name)
            b.setActionCommand(cmd)
            b.addActionListener(listener)
        fill()
        lst.setFocus()
        dlg.execute()
        dlg.dispose()
        self.refresh()

    # ------------------------------------------------------ atajos de teclado
    def shortcuts_help(self) -> str:
        from .shortcuts import Shortcuts

        try:
            keys = Shortcuts(self.ctx).help_lines()
        except Exception:
            log.exception("No se pudieron leer los atajos")
            keys = "(no se pudieron leer los atajos)"
        return SHORTCUTS_HELP.format(keys=keys)

    def shortcuts_dialog(self):
        """Cada persona cambia los atajos del asistente en su propio perfil."""
        import unohelper
        from com.sun.star.awt import XActionListener, XItemListener

        from . import shortcuts as sc

        sh = sc.Shortcuts(self.ctx)
        smgr = self.ctx.ServiceManager
        model = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialogModel", self.ctx)
        model.Title = "Atajos de teclado del asistente"
        model.Width, model.Height = 280, 196

        def add(kind, name, x, y, w, h, **props):
            m = model.createInstance("com.sun.star.awt.UnoControl%sModel" % kind)
            m.Name = name
            m.PositionX, m.PositionY, m.Width, m.Height = x, y, w, h
            for k, v in props.items():
                setattr(m, k, v)
            model.insertByName(name, m)

        cmd_key = "Cmd" if sc.MAC else "Ctrl"
        alt_key = "Opción" if sc.MAC else "Alt"
        add("FixedText", "lblList", 6, 4, 268, 10, Label="~Acciones y su atajo actual")
        add("ListBox", "lstActions", 6, 16, 268, 82, Border=1)
        add("FixedText", "lblKey", 6, 106, 40, 10, Label="~Tecla")
        add("ListBox", "lstKey", 48, 104, 50, 14, Border=1, Dropdown=True, LineCount=12,
            StringItemList=tuple(sc.KEYS))
        add("CheckBox", "chkMod1", 104, 106, 56, 10, Label="~" + cmd_key)
        add("CheckBox", "chkMod2", 162, 106, 56, 10, Label=("A~lt" if not sc.MAC else "Opció~n"))
        add("CheckBox", "chkShift", 220, 106, 54, 10, Label="~Mayús")
        add("Button", "btnAssign", 6, 126, 80, 16, Label="A~signar")
        add("Button", "btnReset", 90, 126, 110, 16, Label="~Restablecer los de fábrica")
        add("Button", "btnClose", 214, 126, 60, 16, Label="C~errar", PushButtonType=1, DefaultButton=True)
        add("FixedText", "lblStatus", 6, 148, 268, 44, MultiLine=True, Label="")
        dlg = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialog", self.ctx)
        dlg.setModel(model)
        dlg.createPeer(self.toolkit, None)
        lst = dlg.getControl("lstActions")
        keys = dlg.getControl("lstKey")
        chk = {n: dlg.getControl(n) for n in ("chkMod1", "chkMod2", "chkShift")}
        ctl = self

        def status(text, warn=False):
            dlg.getControl("lblStatus").getModel().Label = text
            if warn:  # un aviso en ventana lo leen todos los lectores de pantalla
                ctl.message_box(text, "Atajos de teclado", WARNINGBOX)

        def fill(select=0):
            lst.getModel().StringItemList = tuple(
                "%s: %s" % (desc[:1].upper() + desc[1:], sh.label(cmd)) for cmd, desc, _ in sc.ACTIONS)
            lst.selectItemPos(select, True)
            show(select)

        def show(pos):
            cur = sh.current(sc.ACTIONS[pos][0]) if 0 <= pos < len(sc.ACTIONS) else []
            code, mods = cur[0] if cur else (sc.key_code(sc.ACTIONS[pos][2]), sc.DEFAULT_MODS)
            name = sc.key_name(code)
            if name in sc.KEYS:
                keys.selectItemPos(sc.KEYS.index(name), True)
            chk["chkMod1"].setState(1 if mods & sc.KeyModifier.MOD1 else 0)
            chk["chkMod2"].setState(1 if mods & sc.KeyModifier.MOD2 else 0)
            chk["chkShift"].setState(1 if mods & sc.KeyModifier.SHIFT else 0)

        class Listener(unohelper.Base, XActionListener, XItemListener):
            def itemStateChanged(self, ev):
                show(lst.getSelectedItemPos())

            def actionPerformed(self, ev):
                pos = lst.getSelectedItemPos()
                if ev.ActionCommand == "reset":
                    if ctl.message_box("¿Volver a los atajos de fábrica ({0}+{1}+Mayús+letra)?".format(cmd_key, alt_key),
                                       kind=QUERYBOX, buttons=BUTTONS_YES_NO | DEFAULT_BUTTON_NO) != RESULT_YES:
                        lst.setFocus()
                        return
                    failed = sh.reset()
                    fill(max(pos, 0))
                    status("Atajos de fábrica restablecidos." if not failed else
                           "Restablecidos, salvo: %s (otro comando ya usa su atajo)." % ", ".join(failed))
                    lst.setFocus()
                    return
                if not 0 <= pos < len(sc.ACTIONS):
                    return
                cmd, desc, _ = sc.ACTIONS[pos]
                kpos = keys.getSelectedItemPos()
                mods = ((sc.KeyModifier.MOD1 if chk["chkMod1"].getState() else 0)
                        | (sc.KeyModifier.MOD2 if chk["chkMod2"].getState() else 0)
                        | (sc.KeyModifier.SHIFT if chk["chkShift"].getState() else 0))
                if kpos < 0:
                    status("Elige una tecla.", warn=True)
                    keys.setFocus()
                    return
                if not mods & (sc.KeyModifier.MOD1 | sc.KeyModifier.MOD2) and not sc.KEYS[kpos].startswith("F"):
                    status("Marca %s o %s: una letra o número solo se escribiría en el documento." % (cmd_key, alt_key), warn=True)
                    chk["chkMod1"].setFocus()
                    return
                ev2 = sc.make_event(sc.KEYS[kpos], mods)
                text = sc.describe(ev2.KeyCode, mods)
                clash = sh.conflict(cmd, ev2)
                if clash:
                    status("No se cambió: %s %s. Elige otra combinación." % (text, clash), warn=True)
                    keys.setFocus()
                    return
                try:
                    sh.assign(cmd, ev2)
                except Exception as exc:
                    log.exception("No se pudo guardar el atajo")
                    status("No se pudo guardar el atajo: %s" % exc, warn=True)
                    return
                fill(pos)
                status("Atajo cambiado: %s ahora es %s." % (desc, text))
                lst.setFocus()

            def disposing(self, ev):
                pass

        listener = Listener()
        lst.addItemListener(listener)
        for name, cmd in (("btnAssign", "assign"), ("btnReset", "reset")):
            b = dlg.getControl(name)
            b.setActionCommand(cmd)
            b.addActionListener(listener)
        fill()
        status("Elige una acción, luego la tecla y los modificadores, y pulsa Asignar. "
               "Se avisa si LibreOffice ya usa esa combinación.")
        lst.setFocus()
        dlg.execute()
        dlg.dispose()

    # ----------------------------------------------------------- ajustes
    def settings_dialog(self):
        smgr = self.ctx.ServiceManager
        model = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialogModel", self.ctx)
        model.Title = "Configuración del asistente"
        model.Width, model.Height = 220, 96

        def add(kind, name, x, y, w, h, **props):
            m = model.createInstance("com.sun.star.awt.UnoControl%sModel" % kind)
            m.Name = name
            m.PositionX, m.PositionY, m.Width, m.Height = x, y, w, h
            for k, v in props.items():
                setattr(m, k, v)
            model.insertByName(name, m)

        add("FixedText", "lblUrl", 6, 6, 208, 10, Label="~Dirección del servidor (https://…)")
        add("Edit", "txtUrl", 6, 18, 208, 14, Text=self.cfg["server_url"])
        add("CheckBox", "chkReader", 6, 38, 208, 12, Label="Modo ~lector de pantalla (anunciar cada respuesta)",
            State=1 if self.cfg.get("reader_mode") else 0)
        add("Button", "btnOk", 100, 74, 54, 16, Label="~Aceptar", PushButtonType=1, DefaultButton=True)
        add("Button", "btnCancel", 160, 74, 54, 16, Label="Cancelar", PushButtonType=2)
        dlg = smgr.createInstanceWithContext("com.sun.star.awt.UnoControlDialog", self.ctx)
        dlg.setModel(model)
        dlg.createPeer(self.toolkit, None)
        if dlg.execute() == 1:
            url = dlg.getControl("txtUrl").getModel().Text.strip().rstrip("/")
            if not url.startswith("https://"):
                self.message_box("La dirección debe empezar por https://", kind=WARNINGBOX)
            else:
                changes = {"reader_mode": dlg.getControl("chkReader").getModel().State == 1}
                if url != self.cfg["server_url"]:
                    changes.update(server_url=url, extension_token=None)
                self.cfg = cfgmod.save(changes)
                self.refresh()
        dlg.dispose()
