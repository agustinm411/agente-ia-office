"""Sesión de trabajo: documentos abiertos y carpetas permitidas.

La extensión crea una sesión sobre el LibreOffice visible del usuario. El agente
local crea una sesión sobre un LibreOffice sin interfaz (headless) y los
documentos se abren ocultos.
"""

from __future__ import annotations

import os

from .unoutil import NEW_URLS, ActionError, doc_kind, doc_path, doc_title, props, to_url

OFFICE_EXTENSIONS = (
    "odt", "ott", "ods", "ots", "odp", "otp", "odb",
    "docx", "doc", "xlsx", "xls", "pptx", "ppt", "rtf", "txt", "csv", "pdf",
)


NO_ROOTS = ("No hay carpetas autorizadas en este equipo. La persona debe autorizar alguna en "
            "LibreOffice: menú Asistente IA, Carpetas autorizadas.")


def default_roots() -> list[str]:
    """Carpeta Documentos del usuario en Windows, macOS y Linux."""
    home = os.path.expanduser("~")
    candidates = []
    if os.name == "nt":
        candidates.append(os.path.join(os.environ.get("USERPROFILE", home), "Documents"))
    else:
        try:  # Linux: respeta xdg-user-dirs si existe
            cfg = os.path.join(home, ".config", "user-dirs.dirs")
            with open(cfg, encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("XDG_DOCUMENTS_DIR="):
                        value = line.split("=", 1)[1].strip().strip('"')
                        candidates.append(value.replace("$HOME", home))
        except OSError:
            pass
        candidates.append(os.path.join(home, "Documents"))
        candidates.append(os.path.join(home, "Documentos"))
    for c in candidates:
        if os.path.isdir(c):
            return [c]
    return [candidates[0]]


class Session:
    def __init__(self, ctx, roots=None, hidden=False, uploader=None, current=None):
        self.ctx = ctx
        smgr = ctx.ServiceManager
        self.desktop = smgr.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
        # None = sin configurar (Documentos); [] = la persona quitó todas las carpetas.
        self.roots = [os.path.realpath(r) for r in (default_roots() if roots is None else roots)]
        self.hidden = hidden
        self.uploader = uploader
        self._docs: dict[str, object] = {}
        self._counter = 0
        self.active: str | None = None
        self.created: list[str] = []  # documentos creados por el agente (para cerrar luego)
        if current is not None:
            self.active = self.register(current)

    # --------------------------------------------------------------- docs
    def register(self, component) -> str:
        for key, comp in self._docs.items():
            if comp is component or _same(comp, component):
                return key
        self._counter += 1
        key = "d%d" % self._counter
        self._docs[key] = component
        return key

    def set_current(self, component) -> str:
        """La extensión llama a esto con el documento en primer plano."""
        self.active = self.register(component)
        return self.active

    def get(self, doc_id: str | None = None, kind: str | None = None):
        self._prune()
        key = doc_id or self.active
        if not key or key not in self._docs:
            if doc_id:
                raise ActionError("No existe el documento %r. Usa documents_list." % doc_id)
            raise ActionError("No hay documento activo. Abre o crea uno primero.")
        comp = self._docs[key]
        if kind and doc_kind(comp) != kind:
            raise ActionError(
                "El documento %s es de tipo %s, no %s." % (key, doc_kind(comp), kind)
            )
        return comp

    def doc_id(self, component) -> str:
        return self.register(component)

    def _prune(self) -> None:
        for key in list(self._docs):
            if doc_kind(self._docs[key]) is None:
                del self._docs[key]
                if self.active == key:
                    self.active = None

    def describe(self) -> list[dict]:
        if not self.hidden:  # extensión: incluye todo lo abierto en LibreOffice
            try:
                enum = self.desktop.getComponents().createEnumeration()
                while enum.hasMoreElements():
                    comp = enum.nextElement()
                    if doc_kind(comp):
                        self.register(comp)
            except Exception:
                pass
        self._prune()
        return [
            {
                "doc": key,
                "kind": doc_kind(comp),
                "title": doc_title(comp),
                "file": self.relpath(doc_path(comp)) if doc_path(comp) else "",
                "active": key == self.active,
            }
            for key, comp in self._docs.items()
        ]

    def create(self, kind: str, title: str = ""):
        if kind not in NEW_URLS:
            raise ActionError("Tipo de documento no válido: %s" % kind)
        comp = self.desktop.loadComponentFromURL(
            NEW_URLS[kind], "_blank", 0, props(Hidden=self.hidden)
        )
        if title:
            try:
                comp.getDocumentProperties().Title = title
            except Exception:
                pass
        key = self.register(comp)
        self.created.append(key)
        self.active = key
        return key, comp

    def open(self, rel: str):
        path = self.resolve(rel, must_exist=True)
        url = to_url(path)
        # ¿ya está abierto?
        for key, comp in list(self._docs.items()):
            try:
                if comp.getURL() == url:
                    self.active = key
                    return key, comp
            except Exception:
                continue
        comp = self.desktop.loadComponentFromURL(
            url, "_blank", 0, props(Hidden=self.hidden, MacroExecutionMode=0, ReadOnly=False)
        )
        if comp is None:
            raise ActionError("LibreOffice no pudo abrir %s" % rel)
        key = self.register(comp)
        self.created.append(key)
        self.active = key
        return key, comp

    def close_created(self) -> None:
        """El agente cierra lo que abrió al terminar una tarea."""
        for key in self.created:
            comp = self._docs.pop(key, None)
            if comp is None:
                continue
            try:
                comp.close(True)
            except Exception:
                try:
                    comp.dispose()
                except Exception:
                    pass
        self.created = []
        if self.active not in self._docs:
            self.active = None

    def close_all(self) -> None:
        """Cierra todos los documentos de la sesión (solo para el agente sin interfaz)."""
        self.created = list(self._docs)
        self.close_created()

    # -------------------------------------------------------------- paths
    def resolve(self, rel: str, must_exist: bool = False) -> str:
        """Ruta segura dentro de las carpetas permitidas."""
        if not self.roots:
            raise ActionError(NO_ROOTS)
        if not rel or not rel.strip():
            raise ActionError("Falta la ruta del archivo.")
        rel = rel.strip()
        candidates = []
        if os.path.isabs(rel):
            candidates.append(os.path.realpath(rel))
        else:
            for root in self.roots:
                candidates.append(os.path.realpath(os.path.join(root, rel)))
        for cand in candidates:
            if any(_inside(cand, root) for root in self.roots):
                if must_exist and not os.path.exists(cand):
                    continue
                return cand
        if must_exist:
            raise ActionError("No encontré %r en las carpetas permitidas." % rel)
        raise ActionError("La ruta %r está fuera de las carpetas permitidas." % rel)

    def relpath(self, path: str) -> str:
        real = os.path.realpath(path)
        if len(self.roots) > 1:
            return real  # con varias carpetas, la ruta completa evita ambigüedades
        for root in self.roots:
            if _inside(real, root):
                return os.path.relpath(real, root)
        return path


def _inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(root)]) == os.path.normcase(root)
    except ValueError:  # unidades distintas en Windows
        return False


def _same(a, b) -> bool:
    try:
        return a == b
    except Exception:
        return False
