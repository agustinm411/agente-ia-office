"""Arranque de LibreOffice sin interfaz y conexión UNO (agente local y pruebas)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

import uno
from com.sun.star.connection import NoConnectException


def find_soffice() -> str:
    """Busca el ejecutable soffice en Windows, macOS y Linux."""
    env = os.environ.get("OFIAGENTE_SOFFICE")
    if env and os.path.exists(env):
        return env
    # Si corremos con el Python de LibreOffice, soffice está al lado.
    here = os.path.dirname(sys.executable)
    for name in ("soffice.exe", "soffice", "soffice.bin"):
        cand = os.path.join(here, name)
        if os.path.exists(cand) and not cand.endswith(".bin"):
            return cand
    candidates = []
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
            candidates.append(os.path.join(base, "LibreOffice", "program", "soffice.exe"))
    elif sys.platform == "darwin":
        candidates.append("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    else:
        candidates += ["/usr/bin/soffice", "/usr/lib/libreoffice/program/soffice",
                       "/opt/libreoffice/program/soffice", "/snap/bin/libreoffice"]
    for cand in candidates:
        if os.path.exists(cand):
            return cand
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    raise RuntimeError("No encontré LibreOffice (soffice). Defina OFIAGENTE_SOFFICE.")


class HeadlessOffice:
    """LibreOffice sin interfaz con perfil propio (no choca con el del usuario)."""

    def __init__(self, profile_dir: str | None = None, soffice: str | None = None):
        self.soffice = soffice or find_soffice()
        self.profile_dir = profile_dir or tempfile.mkdtemp(prefix="ofiagente-lo-")
        self.pipe = "ofiagente_%s" % uuid.uuid4().hex[:12]
        self.proc = None
        self.ctx = None

    def start(self, timeout: float = 60.0):
        os.makedirs(self.profile_dir, exist_ok=True)
        args = [
            self.soffice,
            "--headless",
            "--invisible",
            "--nologo",
            "--norestore",
            "--nodefault",
            "--nolockcheck",
            "-env:UserInstallation=%s" % uno.systemPathToFileUrl(os.path.abspath(self.profile_dir)),
            "--accept=pipe,name=%s;urp;StarOffice.ComponentContext" % self.pipe,
        ]
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        self.proc = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags
        )
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext(
            "com.sun.star.bridge.UnoUrlResolver", local
        )
        url = "uno:pipe,name=%s;urp;StarOffice.ComponentContext" % self.pipe
        deadline = time.time() + timeout
        while True:
            try:
                self.ctx = resolver.resolve(url)
                return self.ctx
            except NoConnectException:
                if self.proc.poll() is not None or time.time() > deadline:
                    raise RuntimeError("LibreOffice no arrancó (código %s)" % self.proc.poll())
                time.sleep(0.5)

    def alive(self) -> bool:
        if self.proc is None or self.proc.poll() is not None or self.ctx is None:
            return False
        try:
            self.ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", self.ctx)
            return True
        except Exception:
            return False

    def stop(self):
        try:
            if self.ctx is not None:
                desktop = self.ctx.ServiceManager.createInstanceWithContext(
                    "com.sun.star.frame.Desktop", self.ctx
                )
                desktop.terminate()
        except Exception:
            pass
        self.ctx = None
        if self.proc is not None:
            try:
                self.proc.wait(timeout=15)
            except Exception:
                self.proc.kill()
        self.proc = None
