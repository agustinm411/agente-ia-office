"""Actualización automática del agente local y de la extensión.

El administrador deja los archivos en ``OFIAGENTE_RELEASES_DIR`` junto con un
``manifest.json``::

    {
      "agent": {"version": "0.1.1", "files": {
          "windows": {"file": "OfiAgente-0.1.1.msi", "sha256": "..."},
          "macos":   {"file": "OfiAgente-0.1.1.pkg", "sha256": "..."},
          "deb":     {"file": "ofiagente_0.1.1_all.deb", "sha256": "..."},
          "rpm":     {"file": "ofiagente-0.1.1-1.noarch.rpm", "sha256": "..."}}},
      "extension": {"version": "0.1.1", "files": {
          "any": {"file": "ofiagente-0.1.1.oxt", "sha256": "..."}}}
    }
"""

from __future__ import annotations

import json
import os

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ..config import settings

router = APIRouter(tags=["updates"])


def _manifest() -> dict:
    path = os.path.join(settings.releases_dir, "manifest.json")
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _vtuple(v: str) -> tuple:
    out = []
    for part in (v or "0").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits or 0))
    return tuple(out)


@router.get("/api/updates/{component}")
def latest(component: str, platform: str = "any", current: str = "0"):
    entry = _manifest().get(component)
    if not entry:
        return {"update": False}
    files = entry.get("files", {})
    f = files.get(platform) or files.get("any")
    if not f or _vtuple(entry.get("version", "0")) <= _vtuple(current):
        return {"update": False, "version": entry.get("version")}
    return {
        "update": True,
        "version": entry["version"],
        "url": settings.public_url.rstrip("/") + "/descargas/" + f["file"],
        "path": "/descargas/" + f["file"],
        "sha256": f["sha256"],
    }


@router.get("/api/downloads")
def downloads():
    m = _manifest()
    out = {}
    for comp, entry in m.items():
        out[comp] = {"version": entry.get("version"),
                     "files": {k: "/descargas/" + v["file"] for k, v in entry.get("files", {}).items()}}
    return out


@router.get("/descargas/{name}")
def download(name: str):
    if "/" in name or "\\" in name or name.startswith("."):
        raise HTTPException(404)
    path = os.path.join(settings.releases_dir, name)
    if not os.path.isfile(path):
        raise HTTPException(404, "Archivo no encontrado.")
    return FileResponse(path, filename=name)
