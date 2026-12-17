"""Configuración local compartida entre la extensión y el agente local.

Se guarda por usuario en:

* Windows: ``%APPDATA%\\OfiAgente\\config.json``
* macOS: ``~/Library/Application Support/OfiAgente/config.json``
* Linux: ``~/.config/ofiagente/config.json`` (o ``$XDG_CONFIG_HOME``)

El instalador escribe ``server_url``. Los tokens de dispositivo se guardan aquí
con permisos 0600 (solo el usuario).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

# Valor de ejemplo. El instalador o la variable OFIAGENTE_SERVER_URL fijan el real.
DEFAULT_SERVER_URL = "https://oficina.example.com"


def config_dir() -> str:
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
        return os.path.join(base, "OfiAgente")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "OfiAgente")
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "ofiagente")


def config_path() -> str:
    return os.path.join(config_dir(), "config.json")


def _system_defaults() -> dict:
    """Valores que deja el instalador para todos los usuarios del equipo."""
    paths = []
    if os.name == "nt":
        paths.append(os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "OfiAgente", "defaults.json"))
    elif sys.platform == "darwin":
        paths.append("/Library/Application Support/OfiAgente/defaults.json")
    else:
        paths.append("/etc/ofiagente/defaults.json")
    paths.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "defaults.json"))
    for p in paths:
        try:
            with open(p, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            continue
    return {}


def load() -> dict:
    data = {"server_url": DEFAULT_SERVER_URL, "reader_mode": False}
    data.update(_system_defaults())
    try:
        with open(config_path(), encoding="utf-8") as fh:
            data.update(json.load(fh))
    except (OSError, ValueError):
        pass
    env = os.environ.get("OFIAGENTE_SERVER_URL")
    if env:
        data["server_url"] = env
    data["server_url"] = data["server_url"].rstrip("/")
    return data


def save(changes: dict) -> dict:
    """Guarda cambios de forma atómica y con permisos solo para el usuario."""
    os.makedirs(config_dir(), exist_ok=True)
    current = {}
    try:
        with open(config_path(), encoding="utf-8") as fh:
            current = json.load(fh)
    except (OSError, ValueError):
        pass
    for key, value in changes.items():
        if value is None:
            current.pop(key, None)
        else:
            current[key] = value
    fd, tmp = tempfile.mkstemp(dir=config_dir(), prefix=".config-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(current, fh, ensure_ascii=False, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, config_path())
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return load()


def allowed_roots(cfg: dict | None = None) -> list[str]:
    """Carpetas que la persona autorizó en este equipo (Documentos si nunca eligió)."""
    from .session import default_roots

    cfg = load() if cfg is None else cfg
    roots = cfg.get("roots")
    return default_roots() if roots is None else list(roots)


def set_roots(roots: list[str]) -> list[str]:
    clean = []
    for r in roots:
        r = os.path.realpath(os.path.expanduser(r))
        if r not in clean:
            clean.append(r)
    save({"roots": clean})
    return clean
