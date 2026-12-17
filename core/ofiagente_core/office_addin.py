"""Complemento de Microsoft Office: manifiesto y registro en el equipo del usuario.

Sin permisos de administrador, igual que hace la herramienta oficial de Microsoft
(office-addin-dev-settings):

* Windows: valor en HKCU\\Software\\Microsoft\\Office\\16.0\\Wef\\Developer
  (nombre = id del complemento, dato = ruta del manifiesto). Vale para Microsoft 365
  y Office 2016/2019/2021/2024, que usan la versión 16.0.
* macOS: copia del manifiesto en la carpeta ``wef`` de Word, Excel y PowerPoint.

Solo biblioteca estándar.
"""

from __future__ import annotations

import logging
import os
import sys
from xml.sax.saxutils import escape

log = logging.getLogger("ofiagente.office")

# Identificador fijo del complemento (no cambiarlo: Office lo usa para reconocerlo).
ADDIN_ID = "6f6a3c2e-1b7d-4c55-9a43-0f1a2b3c4d5e"
ADDIN_VERSION = "0.1.0.0"
_HOST_TEMPLATE = """      <Host xsi:type="{host}">
        <DesktopFormFactor>
          <FunctionFile resid="Commands.Url"/>
          <ExtensionPoint xsi:type="PrimaryCommandSurface">
            <OfficeTab id="TabHome">
              <Group id="OfiAgente.Group.{host}">
                <Label resid="Group.Label"/>
                <Icon>
                  <bt:Image size="16" resid="Icon.16"/>
                  <bt:Image size="32" resid="Icon.32"/>
                  <bt:Image size="80" resid="Icon.80"/>
                </Icon>
                <Control xsi:type="Button" id="OfiAgente.Open.{host}">
                  <Label resid="Open.Label"/>
                  <Supertip>
                    <Title resid="Open.Label"/>
                    <Description resid="Open.Tip"/>
                  </Supertip>
                  <Icon>
                    <bt:Image size="16" resid="Icon.16"/>
                    <bt:Image size="32" resid="Icon.32"/>
                    <bt:Image size="80" resid="Icon.80"/>
                  </Icon>
                  <Action xsi:type="ShowTaskpane">
                    <TaskpaneId>OfiAgentePanel</TaskpaneId>
                    <SourceLocation resid="Panel.Url"/>
                  </Action>
                </Control>
              </Group>
            </OfficeTab>
          </ExtensionPoint>
        </DesktopFormFactor>
      </Host>
"""


def manifest_xml(base: str) -> str:
    """Manifiesto XML de complemento de panel (Word, Excel y PowerPoint en Windows y Mac)."""
    base = escape(base.rstrip("/"))
    hosts = "".join(_HOST_TEMPLATE.format(host=h) for h in ("Document", "Workbook", "Presentation"))
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1"
           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
           xmlns:bt="http://schemas.microsoft.com/office/officeappbasictypes/1.0"
           xmlns:ov="http://schemas.microsoft.com/office/taskpaneappversionoverrides"
           xsi:type="TaskPaneApp">
  <Id>{ADDIN_ID}</Id>
  <Version>{ADDIN_VERSION}</Version>
  <ProviderName>OfiAgente</ProviderName>
  <DefaultLocale>es-ES</DefaultLocale>
  <DisplayName DefaultValue="OfiAgente"/>
  <Description DefaultValue="Asistente de IA para Word, Excel y PowerPoint, accesible con teclado y lector de pantalla."/>
  <IconUrl DefaultValue="{base}/static/office/icon-32.png"/>
  <HighResolutionIconUrl DefaultValue="{base}/static/office/icon-80.png"/>
  <SupportUrl DefaultValue="{base}/ayuda"/>
  <AppDomains>
    <AppDomain>{base}</AppDomain>
  </AppDomains>
  <Hosts>
    <Host Name="Document"/>
    <Host Name="Workbook"/>
    <Host Name="Presentation"/>
  </Hosts>
  <DefaultSettings>
    <SourceLocation DefaultValue="{base}/office/panel"/>
  </DefaultSettings>
  <Permissions>ReadWriteDocument</Permissions>
  <VersionOverrides xmlns="http://schemas.microsoft.com/office/taskpaneappversionoverrides" xsi:type="VersionOverridesV1_0">
    <Hosts>
{hosts}    </Hosts>
    <Resources>
      <bt:Images>
        <bt:Image id="Icon.16" DefaultValue="{base}/static/office/icon-16.png"/>
        <bt:Image id="Icon.32" DefaultValue="{base}/static/office/icon-32.png"/>
        <bt:Image id="Icon.80" DefaultValue="{base}/static/office/icon-80.png"/>
      </bt:Images>
      <bt:Urls>
        <bt:Url id="Panel.Url" DefaultValue="{base}/office/panel"/>
        <bt:Url id="Commands.Url" DefaultValue="{base}/office/comandos"/>
      </bt:Urls>
      <bt:ShortStrings>
        <bt:String id="Group.Label" DefaultValue="OfiAgente"/>
        <bt:String id="Open.Label" DefaultValue="Asistente IA"/>
      </bt:ShortStrings>
      <bt:LongStrings>
        <bt:String id="Open.Tip" DefaultValue="Abre el panel del asistente de IA para trabajar con este documento."/>
      </bt:LongStrings>
    </Resources>
  </VersionOverrides>
</OfficeApp>
"""


MANIFEST_NAME = "ofiagente-office.xml"
WINDOWS_KEY = r"Software\Microsoft\Office\16.0\Wef\Developer"
MAC_APPS = ("com.microsoft.Word", "com.microsoft.Excel", "com.microsoft.Powerpoint")


def _write_if_changed(path: str, text: str) -> bool:
    try:
        with open(path, encoding="utf-8") as fh:
            if fh.read() == text:
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return True


def mac_targets(home: str | None = None) -> list:
    """Carpetas wef de las apps de Office instaladas (solo si ya existe su contenedor)."""
    home = home or os.path.expanduser("~")
    out = []
    for app in MAC_APPS:
        container = os.path.join(home, "Library", "Containers", app)
        if os.path.isdir(container):
            out.append(os.path.join(container, "Data", "Documents", "wef", "%s.%s" % (ADDIN_ID, MANIFEST_NAME)))
    return out


def install(server_url: str, folder: str, platform: str | None = None, home: str | None = None) -> dict:
    """Escribe el manifiesto con la dirección del servidor y lo registra en Office.

    Es idempotente: el agente lo llama al iniciar, así un cambio de servidor llega
    también al complemento.
    """
    platform = platform or sys.platform
    text = manifest_xml(server_url)
    path = os.path.join(folder, MANIFEST_NAME)
    result = {"manifest": path, "changed": _write_if_changed(path, text), "registered": []}
    if platform.startswith("win"):
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, WINDOWS_KEY) as key:
            winreg.SetValueEx(key, ADDIN_ID, 0, winreg.REG_SZ, path)
        result["registered"].append("HKCU\\" + WINDOWS_KEY)
    elif platform == "darwin":
        for target in mac_targets(home):
            _write_if_changed(target, text)
            result["registered"].append(target)
    return result


def uninstall(folder: str, platform: str | None = None, home: str | None = None) -> None:
    platform = platform or sys.platform
    try:
        os.remove(os.path.join(folder, MANIFEST_NAME))
    except OSError:
        pass
    if platform.startswith("win"):
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WINDOWS_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, ADDIN_ID)
        except OSError:
            pass
    elif platform == "darwin":
        for target in mac_targets(home):
            try:
                os.remove(target)
            except OSError:
                pass
