"""Atajos de teclado del asistente: leerlos, cambiarlos y detectar choques.

Los atajos viven en la configuración global de teclado de LibreOffice del
perfil de cada persona, así que cada usuario los cambia sin afectar a otros.
"""

from __future__ import annotations

import platform

import uno
from com.sun.star.awt import Key, KeyModifier

PREFIX = "org.ofiagente.asistente:"

# (comando, descripción, tecla por defecto). Debe coincidir con Accelerators.xcu.
ACTIONS = [
    ("Open", "abrir el asistente y escribir", "A"),
    ("AskSelection", "preguntar sobre la selección", "S"),
    ("ReadLast", "leer la última respuesta", "L"),
    ("Cancel", "cancelar la petición en curso", "X"),
    ("Status", "decir el estado y las peticiones restantes", "E"),
    ("New", "nueva conversación", "N"),
    ("ToggleReader", "activar o desactivar el modo lector de pantalla", "M"),
    ("Help", "ayuda de atajos", "H"),
]
DEFAULT_MODS = KeyModifier.SHIFT | KeyModifier.MOD1 | KeyModifier.MOD2

# Teclas que se pueden elegir: letras, números y F2-F12 (F1 es la ayuda).
KEYS = ([chr(c) for c in range(ord("A"), ord("Z") + 1)]
        + [str(n) for n in range(10)]
        + ["F%d" % n for n in range(2, 13)])

# Módulos cuyos atajos propios tienen prioridad sobre los globales.
MODULES = [
    ("com.sun.star.text.TextDocument", "Writer"),
    ("com.sun.star.sheet.SpreadsheetDocument", "Calc"),
    ("com.sun.star.presentation.PresentationDocument", "Impress"),
    ("com.sun.star.drawing.DrawingDocument", "Draw"),
    ("com.sun.star.sdb.OfficeDatabaseDocument", "Base"),
]

MAC = platform.system() == "Darwin"


def key_code(name: str) -> int:
    if len(name) == 1 and name.isalpha():
        return getattr(Key, name)
    if len(name) == 1 and name.isdigit():
        return getattr(Key, "NUM" + name)
    return getattr(Key, name)


def key_name(code: int) -> str | None:
    for name in KEYS + ["F1"]:
        if key_code(name) == code:
            return name
    return None


def make_event(name: str, mods: int):
    ev = uno.createUnoStruct("com.sun.star.awt.KeyEvent")
    ev.KeyCode = key_code(name)
    ev.Modifiers = mods
    return ev


def describe(code: int, mods: int) -> str:
    parts = []
    if mods & KeyModifier.MOD1:
        parts.append("Cmd" if MAC else "Ctrl")
    if mods & KeyModifier.MOD3:
        parts.append("Ctrl")
    if mods & KeyModifier.MOD2:
        parts.append("Opción" if MAC else "Alt")
    if mods & KeyModifier.SHIFT:
        parts.append("Mayús")
    parts.append(key_name(code) or "tecla %d" % code)
    return "+".join(parts)


class Shortcuts:
    def __init__(self, ctx):
        smgr = ctx.ServiceManager
        self.glob = smgr.createInstanceWithContext("com.sun.star.ui.GlobalAcceleratorConfiguration", ctx)
        self.modules = []
        sup = smgr.createInstanceWithContext("com.sun.star.ui.ModuleUIConfigurationManagerSupplier", ctx)
        for ident, label in MODULES:
            try:
                self.modules.append((label, sup.getUIConfigurationManager(ident).getShortCutManager()))
            except Exception:
                pass  # módulo no instalado

    def current(self, cmd: str):
        """Lista de (KeyCode, Modifiers) asignados a un comando del asistente."""
        # getKeyEventsByCommand no siempre ve los atajos de la extensión
        # (capa compartida), así que se recorren todos.
        out = []
        for e in self.glob.getAllKeyEvents():
            if self._owner(self.glob, e) == PREFIX + cmd:
                out.append((e.KeyCode, e.Modifiers))
        return out

    def label(self, cmd: str) -> str:
        keys = self.current(cmd)
        return ", ".join(describe(c, m) for c, m in keys) if keys else "sin atajo"

    @staticmethod
    def _owner(cfg, ev):
        try:
            return cfg.getCommandByKeyEvent(ev)
        except Exception:
            return None

    def conflict(self, cmd: str, ev) -> str | None:
        """Texto con el choque si otro comando ya usa ese atajo, o None."""
        owner = self._owner(self.glob, ev)
        if owner and owner != PREFIX + cmd:
            return "ya lo usa %s en todo LibreOffice" % _cmd_text(owner)
        for label, mgr in self.modules:
            owner = self._owner(mgr, ev)
            if owner and owner != PREFIX + cmd:
                return "ya lo usa %s en %s" % (_cmd_text(owner), label)
        return None

    def assign(self, cmd: str, ev):
        for code, mods in self.current(cmd):
            old = uno.createUnoStruct("com.sun.star.awt.KeyEvent")
            old.KeyCode, old.Modifiers = code, mods
            self.glob.removeKeyEvent(old)
        self.glob.setKeyEvent(ev, PREFIX + cmd)
        self.glob.store()

    def reset(self) -> list:
        """Vuelve a los atajos de fábrica. Devuelve los que no se pudieron poner."""
        failed = []
        for cmd, _desc, letter in ACTIONS:
            ev = make_event(letter, DEFAULT_MODS)
            for code, mods in self.current(cmd):
                old = uno.createUnoStruct("com.sun.star.awt.KeyEvent")
                old.KeyCode, old.Modifiers = code, mods
                self.glob.removeKeyEvent(old)
            if self.conflict(cmd, ev):
                failed.append(cmd)
                continue
            self.glob.setKeyEvent(ev, PREFIX + cmd)
        self.glob.store()
        return failed

    def help_lines(self) -> str:
        return "\n".join("%s: %s." % (self.label(cmd), desc) for cmd, desc, _ in ACTIONS)


def _cmd_text(command: str) -> str:
    if command.startswith(PREFIX):
        for cmd, desc, _ in ACTIONS:
            if PREFIX + cmd == command:
                return "el asistente («%s»)" % desc
    return "el comando %s" % command
