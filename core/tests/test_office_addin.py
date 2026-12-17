"""Registro del complemento de Microsoft Office en el equipo (sin administrador)."""

import os
import sys
import types
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ofiagente_core import office_addin as oa  # noqa: E402


def test_manifest_uses_server_url():
    xml = oa.manifest_xml("https://oficina.example.com/")
    root = ET.fromstring(xml)
    assert "https://oficina.example.com/office/panel" in xml
    assert "https://oficina.example.com//" not in xml
    assert root.find("{http://schemas.microsoft.com/office/appforoffice/1.1}Id").text == oa.ADDIN_ID


def test_install_mac(tmp_path):
    home = tmp_path / "home"
    for app in ("com.microsoft.Word", "com.microsoft.Excel"):
        (home / "Library" / "Containers" / app).mkdir(parents=True)
    folder = tmp_path / "cfg"
    res = oa.install("https://oficina.example.com", str(folder), platform="darwin", home=str(home))
    assert res["changed"] and len(res["registered"]) == 2  # PowerPoint no está instalado
    word = home / "Library/Containers/com.microsoft.Word/Data/Documents/wef" / ("%s.ofiagente-office.xml" % oa.ADDIN_ID)
    assert "oficina.example.com" in word.read_text(encoding="utf-8")
    again = oa.install("https://oficina.example.com", str(folder), platform="darwin", home=str(home))
    assert not again["changed"]
    oa.install("https://otro.example.com", str(folder), platform="darwin", home=str(home))
    assert "otro.example.com" in word.read_text(encoding="utf-8")
    oa.uninstall(str(folder), platform="darwin", home=str(home))
    assert not word.exists() and not (folder / oa.MANIFEST_NAME).exists()


def test_install_windows(tmp_path, monkeypatch):
    store = {}

    class Key:
        def __init__(self, path):
            self.path = path

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake = types.SimpleNamespace(
        HKEY_CURRENT_USER="HKCU", REG_SZ=1, KEY_SET_VALUE=2,
        CreateKey=lambda root, path: Key(path),
        OpenKey=lambda root, path, res, access: Key(path),
        SetValueEx=lambda key, name, res, typ, value: store.__setitem__((key.path, name), value),
        DeleteValue=lambda key, name: store.pop((key.path, name)),
    )
    monkeypatch.setitem(sys.modules, "winreg", fake)
    res = oa.install("https://oficina.example.com", str(tmp_path), platform="win32")
    assert store == {(oa.WINDOWS_KEY, oa.ADDIN_ID): os.path.join(str(tmp_path), oa.MANIFEST_NAME)}
    assert res["registered"]
    oa.uninstall(str(tmp_path), platform="win32")
    assert store == {}


def test_install_linux_only_writes_file(tmp_path):
    res = oa.install("https://oficina.example.com", str(tmp_path), platform="linux")
    assert res["registered"] == [] and os.path.exists(res["manifest"])
