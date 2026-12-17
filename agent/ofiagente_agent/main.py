"""Bucle principal del agente local.

Uso::

    ofiagente-agente               # ejecuta el agente (lo usa el servicio)
    ofiagente-agente vincular      # vincula este equipo con tu cuenta
    ofiagente-agente desvincular   # borra el token local
    ofiagente-agente estado        # muestra la configuración y la conexión
    ofiagente-agente actualizar    # busca actualizaciones ahora
    ofiagente-agente office        # registra el complemento de Word, Excel y PowerPoint

Si no hay token, el agente inicia la vinculación por su cuenta y abre el
navegador en la página «Vincular equipo» con el código ya escrito.
"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import platform
import signal
import socket
import sys
import threading
import time
import webbrowser

from . import updater  # noqa: F401  (ajusta sys.path antes de importar el núcleo)
from ofiagente_core import VERSION, config, office_addin
from ofiagente_core.client import ApiClient, ApiError

log = logging.getLogger("ofiagente.agent")

POLL_WAIT = 25
HEARTBEAT_EVERY = 300
UPDATE_EVERY = 6 * 3600
SESSION_IDLE = 15 * 60  # segundos sin tareas de un turno antes de cerrar sus documentos
OFFICE_IDLE = 20 * 60  # LibreOffice sin interfaz se apaga si no hay trabajo


def setup_logging(verbose: bool = False) -> str:
    os.makedirs(config.config_dir(), exist_ok=True)
    path = os.path.join(config.config_dir(), "agent.log")
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger("ofiagente")
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    root.addHandler(handler)
    if sys.stderr is not None and sys.stderr.isatty():
        root.addHandler(logging.StreamHandler())
    return path


def lo_version(ctx=None) -> str:
    if ctx is None:
        return ""
    try:
        import uno
        from com.sun.star.beans import PropertyValue

        cp = ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.configuration.ConfigurationProvider", ctx)
        arg = PropertyValue()
        arg.Name, arg.Value = "nodepath", "/org.openoffice.Setup/Product"
        node = cp.createInstanceWithArguments("com.sun.star.configuration.ConfigurationAccess", (arg,))
        return node.getByName("ooSetupVersionAboutBox")
    except Exception:
        return ""


def device_name() -> str:
    return (socket.gethostname() or platform.node() or "Equipo")[:120]


# --------------------------------------------------------------- vinculación
def link(cfg: dict, open_browser: bool = True, should_stop=lambda: False) -> str:
    client = ApiClient(cfg["server_url"])
    start = client.device_start("agent", device_name(), agent_version=VERSION)
    msg = ("Para vincular este equipo abre %s e ingresa el código %s"
           % (start["verification_uri"], start["user_code"]))
    log.info(msg)
    print(msg, flush=True)
    if open_browser:
        try:
            webbrowser.open(start["verification_uri_complete"])
        except Exception:
            pass
    res = client.device_wait(start["device_code"], start.get("interval", 3),
                             start.get("expires_in", 900), should_stop)
    config.save({"agent_token": res["token"]})
    log.info("Equipo vinculado.")
    print("Equipo vinculado.", flush=True)
    return res["token"]


# ------------------------------------------------------------------ agente
class Agent:
    def __init__(self, cfg: dict, office_factory=None, fixed_roots=None):
        self.cfg = cfg
        self.fixed_roots = fixed_roots  # solo para pruebas
        self.client = ApiClient(cfg["server_url"], cfg.get("agent_token"))
        self.stop_event = threading.Event()
        self._office_factory = office_factory
        self.office = None
        self.sessions: dict[str, tuple] = {}  # turn_id -> (Session, last_used)
        self.last_work = 0.0
        self.last_heartbeat = 0.0
        self.last_update = time.time() - UPDATE_EVERY + 120  # primera revisión a los 2 min

    # ----------------------------------------------------------- LibreOffice
    def _ctx(self):
        if self.office is not None and self.office.alive():
            return self.office.ctx
        if self.office is not None:
            log.warning("LibreOffice sin interfaz dejó de responder; se reinicia.")
            self._drop_office()
        if self._office_factory is not None:
            self.office = self._office_factory()
        else:
            from ofiagente_core.office import HeadlessOffice

            self.office = HeadlessOffice(os.path.join(config.config_dir(), "lo-profile"))
        self.office.start()
        log.info("LibreOffice sin interfaz iniciado.")
        return self.office.ctx

    def _drop_office(self):
        self.sessions.clear()
        if self.office is not None:
            try:
                self.office.stop()
            except Exception:
                pass
        self.office = None

    def _session(self, turn_id: str):
        from ofiagente_core.session import Session

        ctx = self._ctx()
        entry = self.sessions.get(turn_id)
        if entry is None or entry[0].ctx is not ctx:
            # Se relee en cada sesión: la persona puede cambiar las carpetas sin reiniciar el agente.
            roots = self.fixed_roots if self.fixed_roots is not None else config.allowed_roots()
            sess = Session(ctx, roots=roots, hidden=True,
                           uploader=lambda n, d, m: self.client.upload(n, d, m))
            entry = (sess, time.time())
        self.sessions[turn_id] = (entry[0], time.time())
        return entry[0]

    def _expire(self):
        now = time.time()
        for turn_id, (sess, used) in list(self.sessions.items()):
            if now - used > SESSION_IDLE:
                try:
                    sess.close_all()
                except Exception:
                    pass
                del self.sessions[turn_id]
        if self.office is not None and not self.sessions and now - self.last_work > OFFICE_IDLE:
            log.info("Sin trabajo: se apaga LibreOffice sin interfaz.")
            self._drop_office()

    # ----------------------------------------------------------------- tareas
    def run_tasks(self, tasks: list, allowed_apps) -> list:
        from ofiagente_core.executor import run_action

        results = []
        for t in tasks:
            try:
                sess = self._session(t["turn_id"])
                res = run_action(sess, t["name"], t.get("input") or {}, allowed_apps)
            except Exception as exc:  # LibreOffice caído, etc.
                log.exception("Tarea %s falló", t.get("name"))
                res = {"ok": False, "error": "El agente local no pudo ejecutar la acción: %s" % exc}
            log.info("Tarea %s → %s", t["name"], "bien" if res.get("ok") else res.get("error"))
            results.append({"task_id": t["task_id"], "ok": bool(res.get("ok")),
                            "output": res.get("output"), "error": res.get("error")})
        self.last_work = time.time()
        return results

    def heartbeat(self):
        try:
            ctx = self.office.ctx if self.office is not None else None
            body = {"agent_version": VERSION, "os": None}
            v = lo_version(ctx)
            if v:
                body["lo_version"] = v
            self.client.call("POST", "/api/devices/heartbeat", body, timeout=30)
        except ApiError as exc:
            if exc.status == 401:
                raise
            log.warning("Latido fallido: %s", exc)
        self.last_heartbeat = time.time()

    def step(self) -> None:
        """Una vuelta del bucle: latido, espera de tareas, ejecución y entrega."""
        if time.time() - self.last_heartbeat > HEARTBEAT_EVERY:
            self.heartbeat()
        if time.time() - self.last_update > UPDATE_EVERY:
            self.last_update = time.time()
            updater.check_updates(self.client)
        res = self.client.call("GET", "/api/agent/poll?wait=%d" % POLL_WAIT, timeout=POLL_WAIT + 30)
        tasks = res.get("tasks") or []
        if tasks:
            results = self.run_tasks(tasks, res.get("allowed_apps"))
            self.client.call("POST", "/api/agent/results", {"results": results}, timeout=330)
        self._expire()

    def run(self) -> int:
        log.info("Agente %s conectado a %s", VERSION, self.cfg["server_url"])
        backoff = 2
        while not self.stop_event.is_set():
            try:
                self.step()
                backoff = 2
            except ApiError as exc:
                if exc.status == 401:
                    log.error("El servidor rechazó el token (equipo desvinculado).")
                    config.save({"agent_token": None})
                    self._drop_office()
                    return 3
                log.warning("Servidor no disponible: %s (reintento en %d s)", exc, backoff)
                self.stop_event.wait(backoff)
                backoff = min(backoff * 2, 120)
            except Exception:
                log.exception("Error inesperado")
                self.stop_event.wait(10)
        self._drop_office()
        return 0


def acquire_lock():
    """Evita dos agentes a la vez para la misma persona. Devuelve el archivo bloqueado o None."""
    os.makedirs(config.config_dir(), exist_ok=True)
    fh = open(os.path.join(config.config_dir(), "agent.lock"), "a+")
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


def office_folder() -> str:
    return os.path.join(config.config_dir(), "office")


# --------------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ofiagente-agente", description="Agente local de OfiAgente.")
    ap.add_argument("orden", nargs="?", default="ejecutar",
                    choices=["ejecutar", "vincular", "desvincular", "estado", "actualizar", "carpetas", "office"])
    ap.add_argument("accion", nargs="?", choices=["agregar", "quitar"], help="con «carpetas»: agregar o quitar; con «office»: quitar")
    ap.add_argument("ruta", nargs="?", help="con «carpetas agregar/quitar»: la carpeta")
    ap.add_argument("--sin-navegador", action="store_true", help="no abrir el navegador al vincular")
    ap.add_argument("--detallado", action="store_true", help="registro detallado")
    args = ap.parse_args(argv)
    logpath = setup_logging(args.detallado)
    cfg = config.load()

    if args.orden == "estado":
        print("Versión: %s" % VERSION)
        print("Servidor: %s" % cfg["server_url"])
        print("Vinculado: %s" % ("sí" if cfg.get("agent_token") else "no"))
        print("Configuración: %s" % config.config_path())
        print("Registro: %s" % logpath)
        return 0
    if args.orden == "carpetas":
        roots = config.allowed_roots(cfg)
        if args.accion and not args.ruta:
            print("Indica la carpeta. Ejemplo: ofiagente-agente carpetas agregar ~/Escritorio")
            return 2
        if args.accion == "agregar":
            path = os.path.realpath(os.path.expanduser(args.ruta))
            if not os.path.isdir(path):
                print("No existe la carpeta %s" % path)
                return 2
            roots = config.set_roots(roots + [path])
        elif args.accion == "quitar":
            path = os.path.realpath(os.path.expanduser(args.ruta))
            roots = config.set_roots([r for r in roots if os.path.realpath(r) != path])
        if roots:
            print("Carpetas autorizadas para el asistente:")
            for r in roots:
                print("  " + r)
        else:
            print("No hay carpetas autorizadas: el asistente no puede abrir ni guardar archivos.")
        return 0
    if args.orden == "office":
        folder = office_folder()
        if args.accion == "quitar":
            office_addin.uninstall(folder)
            print("Complemento de Microsoft Office quitado de este usuario.")
            return 0
        res = office_addin.install(cfg["server_url"], folder)
        print("Manifiesto del complemento de Office: %s" % res["manifest"])
        for where in res["registered"]:
            print("Registrado en: %s" % where)
        if not res["registered"]:
            print("No se encontró Microsoft Office para registrar el complemento en este sistema.")
        print("Reinicia Word, Excel o PowerPoint para ver el botón «Asistente IA» en la pestaña Inicio.")
        return 0
    if args.orden == "desvincular":
        config.save({"agent_token": None})
        print("Token borrado. Revoca también el equipo desde «Mi cuenta» en la web.")
        return 0
    if args.orden == "vincular":
        link(cfg, not args.sin_navegador)
        return 0
    if args.orden == "actualizar":
        updater.check_updates(ApiClient(cfg["server_url"], cfg.get("agent_token")))
        return 0

    # ejecutar
    lock = acquire_lock()
    if lock is None:
        log.info("Ya hay un agente en ejecución; se sale.")
        return 0
    agent_holder = {}

    def _stop(*_):
        a = agent_holder.get("agent")
        if a:
            a.stop_event.set()

    for sig in ("SIGTERM", "SIGINT"):
        if hasattr(signal, sig):
            try:
                signal.signal(getattr(signal, sig), _stop)
            except (ValueError, OSError):
                pass

    bundle = os.environ.get("OFIAGENTE_BUNDLE_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    try:
        updater.ensure_bundled_extension(bundle)
    except Exception:
        log.exception("No se pudo instalar la extensión incluida")
    if sys.platform.startswith("win") or sys.platform == "darwin":
        try:  # complemento de Word, Excel y PowerPoint, con el servidor configurado ahora
            office_addin.install(config.load()["server_url"], office_folder())
        except Exception:
            log.exception("No se pudo registrar el complemento de Microsoft Office")

    while True:
        cfg = config.load()
        if not cfg.get("agent_token"):
            try:
                link(cfg, not args.sin_navegador)
            except ApiError as exc:
                log.warning("Vinculación no completada: %s", exc)
                time.sleep(60)
                continue
            cfg = config.load()
        agent = Agent(cfg)
        agent_holder["agent"] = agent
        code = agent.run()
        if code != 3:
            return code
        time.sleep(30)  # token rechazado: se vuelve a vincular


if __name__ == "__main__":
    sys.exit(main())
