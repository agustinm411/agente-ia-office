#!/usr/bin/env python3
"""Construye los instaladores del agente local (incluyen la extensión).

    python3 installers/build.py --server-url https://oficina.example.com [--target all]

Objetivos:
  deb, rpm  con nfpm (https://nfpm.goreleaser.com)   → dist/
  msi       con wixl (paquete msitools) o WiX 3       → dist/
  pkg       solo en macOS (pkgbuild + productbuild)   → dist/
  manifest  escribe dist/manifest.json para la actualización automática

La dirección del servidor queda en ``ofiagente_core/defaults.json`` dentro
del paquete. Nunca se escribe una dirección real en el código fuente.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DIST = os.path.join(ROOT, "dist")
sys.path.insert(0, os.path.join(ROOT, "core"))
from ofiagente_core import VERSION  # noqa: E402
from ofiagente_core.config import DEFAULT_SERVER_URL  # noqa: E402
from ofiagente_core.office_addin import ADDIN_ID  # noqa: E402

IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "tests")


def run(cmd, **kw):
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True, **kw)


def build_oxt(server_url: str) -> str:
    sys.path.insert(0, os.path.join(ROOT, "extension"))
    import build as ext_build  # extension/build.py

    return ext_build.build(server_url, DIST)


def payload(server_url: str, oxt: str) -> str:
    """Carpeta con todo lo que se instala, igual en los tres sistemas."""
    dest = os.path.join(ROOT, "build", "payload")
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    shutil.copytree(os.path.join(ROOT, "agent", "ofiagente_agent"), os.path.join(dest, "ofiagente_agent"), ignore=IGNORE)
    shutil.copytree(os.path.join(ROOT, "core", "ofiagente_core"), os.path.join(dest, "ofiagente_core"), ignore=IGNORE)
    with open(os.path.join(dest, "ofiagente_core", "defaults.json"), "w", encoding="utf-8") as fh:
        json.dump({"server_url": server_url}, fh, indent=2)
    shutil.copy(oxt, dest)
    return dest


# ------------------------------------------------------------------- Linux
NFPM = """name: ofiagente
arch: all
platform: linux
version: {version}
maintainer: "OfiAgente <soporte@example.com>"
description: |
  Agente local del asistente de IA OfiAgente para LibreOffice.
  Incluye la extensión con panel de chat accesible y atajos de teclado.
homepage: {server_url}
license: Propietaria
depends:
{depends}
contents:
  - src: {payload}
    dst: /opt/ofiagente
    type: tree
  - src: {installers}/common/ofiagente-agente.sh
    dst: /opt/ofiagente/ofiagente-agente
    file_info: {{mode: 0755}}
  - src: /opt/ofiagente/ofiagente-agente
    dst: /usr/bin/ofiagente-agente
    type: symlink
  - src: {installers}/linux/ofiagente-agente.desktop
    dst: /etc/xdg/autostart/ofiagente-agente.desktop
  - src: {installers}/linux/ofiagente-vincular.desktop
    dst: /usr/share/applications/ofiagente-vincular.desktop
scripts:
  postinstall: {installers}/linux/postinstall.sh
"""

DEPENDS = {
    "deb": ["libreoffice-core (>= 4:24.2)", "python3-uno", "python3"],
    "rpm": ["libreoffice-core >= 24.2", "libreoffice-pyuno", "python3"],
}


def build_linux(kind: str, server_url: str, pay: str) -> str:
    nfpm = shutil.which("nfpm") or os.environ.get("NFPM")
    if not nfpm:
        raise SystemExit("Falta nfpm (https://nfpm.goreleaser.com).")
    cfg = os.path.join(ROOT, "build", "nfpm-%s.yaml" % kind)
    with open(cfg, "w", encoding="utf-8") as fh:
        fh.write(NFPM.format(version=VERSION, server_url=server_url, payload=pay, installers=HERE,
                             depends="\n".join("  - %s" % d for d in DEPENDS[kind])))
    run([nfpm, "package", "-f", cfg, "-p", kind, "-t", DIST])
    name = ("ofiagente_%s_all.deb" if kind == "deb" else "ofiagente-%s-1.noarch.rpm") % VERSION
    return os.path.join(DIST, name)


# ----------------------------------------------------------------- Windows
UPGRADE_CODE = "6F1C9C5E-2B7A-4E0B-9C1D-0F1A6A2E9B31"  # fijo: permite actualizar


def _wid(prefix: str, rel: str) -> str:
    return prefix + hashlib.sha1(rel.encode()).hexdigest()[:20]


def build_msi(pay: str) -> str:
    """MSI por usuario (no pide administrador): carpeta en LocalAppData,
    arranque con la sesión (clave Run) y accesos en el menú Inicio."""
    shutil.copy(os.path.join(HERE, "windows", "launch.vbs"), pay)
    dirs, comps = [], []

    def walk(path, rel):
        out = []
        for name in sorted(os.listdir(path)):
            full = os.path.join(path, name)
            r = (rel + "/" + name).lstrip("/")
            if os.path.isdir(full):
                out.append('<Directory Id="%s" Name="%s">%s</Directory>' % (_wid("D", r), name, walk(full, r)))
            else:
                cid = _wid("C", r)
                comps.append(cid)
                out.append(
                    '<Component Id="%s" Guid="%s"><RegistryValue Root="HKCU" Key="Software\\OfiAgente\\Files" '
                    'Name="%s" Type="integer" Value="1" KeyPath="yes"/><File Id="%s" Source="%s"/></Component>'
                    % (cid, uuid.uuid5(uuid.NAMESPACE_URL, "ofiagente:" + r), cid, _wid("F", r), full))
        return "".join(out)

    tree = walk(pay, "")
    launch = "[INSTALLDIR]launch.vbs"
    wxs = """<?xml version="1.0" encoding="utf-8"?>
<Wix xmlns="http://schemas.microsoft.com/wix/2006/wi">
  <Product Id="*" Name="OfiAgente" Language="3082" Codepage="1252" Version="{version}"
           Manufacturer="OfiAgente" UpgradeCode="{upgrade}">
    <Package InstallerVersion="200" Compressed="yes" InstallScope="perUser"
             Description="Asistente de IA para LibreOffice" Comments="Agente local y extensión" />
    <Property Id="ALLUSERS" Value="2"/>
    <Property Id="MSIINSTALLPERUSER" Value="1"/>
    <MajorUpgrade DowngradeErrorMessage="Ya hay una versión más nueva de OfiAgente instalada." />
    <Media Id="1" Cabinet="ofiagente.cab" EmbedCab="yes"/>
    <Directory Id="TARGETDIR" Name="SourceDir">
      <Directory Id="LocalAppDataFolder">
        <Directory Id="ProgramsDir" Name="Programs">
          <Directory Id="INSTALLDIR" Name="OfiAgente">{tree}</Directory>
        </Directory>
      </Directory>
      <Directory Id="ProgramMenuFolder">
        <Directory Id="MenuDir" Name="OfiAgente">
          <Component Id="Shortcuts" Guid="{sc_guid}">
            <Shortcut Id="ScStart" Name="OfiAgente (iniciar agente)" Target="[SystemFolder]wscript.exe"
                      Arguments="&quot;{launch}&quot;" WorkingDirectory="INSTALLDIR"/>
            <Shortcut Id="ScLink" Name="Vincular OfiAgente con mi cuenta" Target="[SystemFolder]wscript.exe"
                      Arguments="&quot;{launch}&quot; vincular" WorkingDirectory="INSTALLDIR"/>
            <Shortcut Id="ScStatus" Name="Estado de OfiAgente" Target="[SystemFolder]wscript.exe"
                      Arguments="&quot;{launch}&quot; estado" WorkingDirectory="INSTALLDIR"/>
            <RemoveFolder Id="RmMenu" On="uninstall"/>
            <!-- Complemento de Word, Excel y PowerPoint: el agente escribe el manifiesto ahí al iniciar.
                 Al desinstalar, Windows Installer quita este valor. -->
            <RegistryValue Root="HKCU" Key="Software\\Microsoft\\Office\\16.0\\Wef\\Developer" Name="{addin_id}"
                           Type="string" Value="[AppDataFolder]OfiAgente\\office\\ofiagente-office.xml"/>
            <RegistryValue Root="HKCU" Key="Software\\Microsoft\\Windows\\CurrentVersion\\Run" Name="OfiAgente"
                           Type="string" Value="wscript.exe &quot;{launch}&quot;" KeyPath="yes"/>
          </Component>
        </Directory>
      </Directory>
    </Directory>
    <Feature Id="Main" Title="OfiAgente" Level="1">
      {refs}
      <ComponentRef Id="Shortcuts"/>
    </Feature>
    <Property Id="WSCRIPT" Value="wscript.exe"/>
    <CustomAction Id="StartAgent" Property="WSCRIPT" ExeCommand="&quot;{launch}&quot;" Return="asyncNoWait"/>
    <InstallExecuteSequence>
      <Custom Action="StartAgent" After="InstallFinalize">NOT REMOVE</Custom>
    </InstallExecuteSequence>
  </Product>
</Wix>
""".format(version=VERSION, upgrade=UPGRADE_CODE, tree=tree, launch=launch, addin_id=ADDIN_ID,
           sc_guid=uuid.uuid5(uuid.NAMESPACE_URL, "ofiagente:shortcuts"),
           refs="".join('<ComponentRef Id="%s"/>' % c for c in comps))
    path = os.path.join(ROOT, "build", "OfiAgente.wxs")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(wxs)
    out = os.path.join(DIST, "OfiAgente-%s.msi" % VERSION)
    if shutil.which("wixl"):
        run(["wixl", "-o", out, path])
    elif shutil.which("candle"):
        obj = path[:-4] + ".wixobj"
        run(["candle", "-o", obj, path])
        run(["light", "-o", out, obj])
    else:
        raise SystemExit("Falta wixl (msitools) o WiX 3.")
    return out


# ------------------------------------------------------------------- macOS
def build_pkg(pay: str) -> str:
    if sys.platform != "darwin":
        raise SystemExit("El paquete de macOS se construye en macOS (pkgbuild).")
    root = os.path.join(ROOT, "build", "pkgroot")
    shutil.rmtree(root, ignore_errors=True)
    app = os.path.join(root, "Library", "Application Support", "OfiAgente", "app")
    shutil.copytree(pay, app)
    shutil.copy(os.path.join(HERE, "common", "ofiagente-agente.sh"), os.path.join(app, "ofiagente-agente"))
    os.chmod(os.path.join(app, "ofiagente-agente"), 0o755)
    la = os.path.join(root, "Library", "LaunchAgents")
    os.makedirs(la)
    shutil.copy(os.path.join(HERE, "macos", "org.ofiagente.agente.plist"), la)
    out = os.path.join(DIST, "OfiAgente-%s.pkg" % VERSION)
    run(["pkgbuild", "--root", root, "--identifier", "org.ofiagente.agente", "--version", VERSION,
         "--scripts", os.path.join(HERE, "macos", "scripts"), "--install-location", "/", out])
    return out


# --------------------------------------------------------------- manifiesto
def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def write_manifest(files: dict, oxt: str) -> str:
    def entry(p):
        return {"file": os.path.basename(p), "sha256": sha256(p)}

    m = {"agent": {"version": VERSION, "files": {k: entry(v) for k, v in files.items()}},
         "extension": {"version": VERSION, "files": {"any": entry(oxt)}}}
    path = os.path.join(DIST, "manifest.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(m, fh, indent=2)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server-url", default=DEFAULT_SERVER_URL)
    ap.add_argument("--target", default="all", help="deb, rpm, msi, pkg o all (separados por comas)")
    a = ap.parse_args()
    targets = {"deb", "rpm", "msi"} | ({"pkg"} if sys.platform == "darwin" else set()) \
        if a.target == "all" else set(a.target.split(","))
    os.makedirs(DIST, exist_ok=True)
    oxt = build_oxt(a.server_url)
    pay = payload(a.server_url, oxt)
    built = {}
    for t in ("deb", "rpm"):
        if t in targets:
            built[t] = build_linux(t, a.server_url, pay)
    if "msi" in targets:
        built["windows"] = build_msi(pay)
    if "pkg" in targets:
        built["macos"] = build_pkg(pay)
    print(write_manifest(built, oxt))
    for p in built.values():
        print(p)


if __name__ == "__main__":
    main()
