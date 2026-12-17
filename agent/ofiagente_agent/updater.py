"""Actualización automática: extensión (.oxt) y el propio agente.

* Extensión: se descarga, se verifica su SHA-256 y se instala para el usuario
  con ``unopkg add --force``. Funciona igual en los tres sistemas.
* Agente:
  - Windows: el MSI es por usuario, así que se instala en silencio con msiexec.
  - macOS: el .pkg necesita permiso de administrador; se abre el instalador y
    se avisa a la persona.
  - Linux: los paquetes .deb/.rpm los actualiza el gestor de paquetes; se deja
    un aviso en el registro.
"""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import sys
import tempfile

from ofiagente_core import VERSION
from ofiagente_core.office import find_soffice

log = logging.getLogger("ofiagente.agent")


def platform_key() -> str:
    if os.name == "nt":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    if os.path.exists("/etc/debian_version"):
        return "deb"
    return "rpm"


def find_unopkg() -> str:
    soffice = find_soffice()
    folder = os.path.dirname(soffice)
    for name in ("unopkg.exe", "unopkg.com", "unopkg"):
        cand = os.path.join(folder, name)
        if os.path.exists(cand):
            return cand
    return "unopkg"


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _run(args, timeout=300) -> subprocess.CompletedProcess:
    flags = 0x08000000 if os.name == "nt" else 0
    return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags)


def installed_extension_version() -> str | None:
    try:
        out = _run([find_unopkg(), "list"], 120).stdout.decode("utf-8", "ignore")
    except Exception:
        return None
    found = False
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("Identifier:"):
            found = line.split(":", 1)[1].strip() == "org.ofiagente.asistente"
        elif found and line.startswith("Version:"):
            return line.split(":", 1)[1].strip()
    return None


def install_extension(oxt_path: str) -> bool:
    res = _run([find_unopkg(), "add", "--force", "--suppress-license", oxt_path], 600)
    if res.returncode != 0:
        log.error("unopkg falló: %s", res.stderr.decode("utf-8", "ignore")[-500:])
        return False
    log.info("Extensión instalada desde %s", oxt_path)
    return True


def ensure_bundled_extension(bundle_dir: str) -> None:
    """Instala la extensión que acompaña al instalador si falta o es más vieja."""
    try:
        names = [n for n in os.listdir(bundle_dir) if n.endswith(".oxt")]
    except OSError:
        return
    if not names:
        return
    oxt = os.path.join(bundle_dir, sorted(names)[-1])
    bundled = oxt.rsplit("-", 1)[-1][:-4]
    current = installed_extension_version()
    if current is None or _vt(current) < _vt(bundled):
        install_extension(oxt)


def _vt(v: str) -> tuple:
    return tuple(int("".join(c for c in p if c.isdigit()) or 0) for p in (v or "0").split("."))


def _download(client, info: dict) -> str | None:
    fd, path = tempfile.mkstemp(suffix="-" + os.path.basename(info["path"]))
    os.close(fd)
    client.download(info["path"], path)
    if sha256_file(path).lower() != info["sha256"].lower():
        log.error("Suma SHA-256 incorrecta en %s; se descarta.", info["path"])
        os.remove(path)
        return None
    return path


def check_updates(client) -> None:
    # Extensión
    try:
        current = installed_extension_version() or "0"
        info = client.call("GET", "/api/updates/extension?platform=any&current=%s" % current, timeout=30)
        if info.get("update"):
            path = _download(client, info)
            if path:
                install_extension(path)
                os.remove(path)
    except Exception as exc:
        log.warning("No se pudo revisar la extensión: %s", exc)
    # Agente
    try:
        key = platform_key()
        info = client.call("GET", "/api/updates/agent?platform=%s&current=%s" % (key, VERSION), timeout=30)
        if not info.get("update"):
            return
        if key == "windows":
            path = _download(client, info)
            if path:
                log.info("Instalando agente %s", info["version"])
                # El MSI reinicia la tarea programada al terminar.
                subprocess.Popen(["msiexec", "/i", path, "/qn", "/norestart"], creationflags=0x08000000)
        elif key == "macos":
            path = _download(client, info)
            if path:
                subprocess.Popen(["/usr/bin/open", path])
                log.info("Hay una versión nueva del agente (%s); se abrió el instalador.", info["version"])
        else:
            log.info("Hay una versión nueva del agente (%s). Actualiza con el gestor de paquetes.",
                     info["version"])
    except Exception as exc:
        log.warning("No se pudo revisar el agente: %s", exc)
