"""Cliente HTTPS del servidor (solo biblioteca estándar, Python 3.8+)."""

from __future__ import annotations

import json
import os
import platform
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from . import VERSION


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


_ssl_context = None


def ssl_context() -> ssl.SSLContext:
    """Contexto TLS que valida certificados en Windows, macOS y Linux.

    El Python que trae LibreOffice en macOS a veces no encuentra certificados
    raíz; en ese caso se leen del llavero del sistema.
    """
    global _ssl_context
    if _ssl_context is not None:
        return _ssl_context
    ctx = ssl.create_default_context()
    if sys.platform == "darwin" and not ctx.get_ca_certs():
        try:
            pem = subprocess.run(
                ["/usr/bin/security", "find-certificate", "-a", "-p",
                 "/System/Library/Keychains/SystemRootCertificates.keychain"],
                capture_output=True, timeout=20, check=True,
            ).stdout.decode("ascii", "ignore")
            if pem:
                ctx.load_verify_locations(cadata=pem)
        except Exception:
            pass
    _ssl_context = ctx
    return ctx


def os_description() -> str:
    if sys.platform == "darwin":
        return "macOS %s" % platform.mac_ver()[0]
    if os.name == "nt":
        return "Windows %s" % platform.release()
    try:
        info = platform.freedesktop_os_release()
        return info.get("PRETTY_NAME") or "Linux"
    except Exception:
        return "Linux %s" % platform.release()


class ApiClient:
    def __init__(self, server_url: str, token: str | None = None, user_agent: str = "OfiAgente"):
        self.server_url = server_url.rstrip("/")
        self.token = token
        self.user_agent = "%s/%s" % (user_agent, VERSION)

    def _request(self, method: str, path: str, body: bytes | None, headers: dict, timeout: float):
        url = self.server_url + path
        if not url.startswith("https://") and not url.startswith("http://127.0.0.1") \
                and not url.startswith("http://localhost"):
            raise ApiError(0, "La dirección del servidor debe usar HTTPS.")
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("User-Agent", self.user_agent)
        req.add_header("Accept", "application/json")
        for k, v in headers.items():
            req.add_header(k, v)
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        ctx = ssl_context() if url.startswith("https://") else None
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                raw = resp.read()
                return json.loads(raw.decode("utf-8")) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = json.loads(exc.read().decode("utf-8")).get("detail", "")
            except Exception:
                pass
            if isinstance(detail, list):
                detail = "; ".join(str(d.get("msg", d)) for d in detail)
            raise ApiError(exc.code, detail or "Error del servidor (%s)." % exc.code)
        except urllib.error.URLError as exc:
            raise ApiError(0, "No hay conexión con el servidor (%s)." % getattr(exc, "reason", exc))
        except (TimeoutError, OSError) as exc:
            raise ApiError(0, "No hay conexión con el servidor (%s)." % exc)

    def call(self, method: str, path: str, data=None, timeout: float = 330):
        body = None
        headers = {}
        if data is not None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        return self._request(method, path, body, headers, timeout)

    def upload(self, filename: str, data: bytes, mime: str) -> str:
        res = self._request("POST", "/api/chat/attachments", data,
                            {"Content-Type": mime, "X-Filename": quote(filename)}, 120)
        return res["id"]

    def download(self, path: str, dest: str, timeout: float = 600) -> None:
        url = self.server_url + path
        req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        ctx = ssl_context() if url.startswith("https://") else None
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp, open(dest, "wb") as fh:
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                fh.write(chunk)

    # ------------------------------------------------------------ vinculación
    def device_start(self, kind: str, name: str, lo_version: str = "", agent_version: str = "") -> dict:
        return self.call("POST", "/api/devices/start", {
            "kind": kind, "name": name[:120], "os": os_description()[:80],
            "lo_version": lo_version[:40], "agent_version": agent_version[:40],
        }, timeout=30)

    def device_wait(self, device_code: str, interval: float = 3, expires_in: float = 900,
                    should_stop=lambda: False) -> dict:
        """Espera a que la persona autorice en el navegador. Devuelve el token."""
        deadline = time.time() + expires_in
        while time.time() < deadline:
            if should_stop():
                raise ApiError(0, "Vinculación cancelada.")
            try:
                return self.call("POST", "/api/devices/token", {"device_code": device_code}, timeout=30)
            except ApiError as exc:
                if exc.status != 428 and exc.status != 0:
                    raise
            time.sleep(interval)
        raise ApiError(410, "Se acabó el tiempo para autorizar. Vuelve a intentarlo.")
