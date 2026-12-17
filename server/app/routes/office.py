"""Complemento para Microsoft Office (Word, Excel y PowerPoint de Microsoft 365 y Office 2024).

El servidor publica el manifiesto del complemento y su panel. El panel usa la
misma vinculación por código y el mismo token de equipo que la extensión de
LibreOffice; no hay otra forma de autenticación.
"""

from __future__ import annotations

import os

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

from ofiagente_core.office_addin import manifest_xml

from ..config import settings

router = APIRouter(tags=["office"])

STATIC = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")

OFFICE_JS = "https://appsforoffice.microsoft.com"

# Las páginas del complemento cargan Office.js desde la CDN de Microsoft (requisito de Office).
OFFICE_CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self' %(cdn)s; connect-src 'self' %(cdn)s; frame-src 'self' %(cdn)s; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'self' https://*.officeapps.live.com "
    "https://*.office.com https://*.microsoft365.com https://*.sharepoint.com" % {"cdn": OFFICE_JS}
)


@router.get("/office/manifest.xml", include_in_schema=False)
def manifest():
    return Response(
        manifest_xml(settings.public_url),
        media_type="application/xml",
        headers={"Content-Disposition": 'attachment; filename="ofiagente-office.xml"'},
    )


def _page(name: str) -> FileResponse:
    return FileResponse(os.path.join(STATIC, "office", name), media_type="text/html",
                        headers={"Content-Security-Policy": OFFICE_CSP, "Cache-Control": "no-cache"})


@router.get("/office/panel", include_in_schema=False)
def panel():
    return _page("panel.html")


@router.get("/office/comandos", include_in_schema=False)
def commands():
    return _page("comandos.html")
