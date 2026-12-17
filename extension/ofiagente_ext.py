"""Componentes UNO de la extensión.

* ``org.ofiagente.ProtocolHandler``: atiende los comandos
  ``org.ofiagente.asistente:<Comando>`` del menú y de los atajos de teclado.
* ``org.ofiagente.PanelFactory``: crea el panel de chat de la barra lateral.
"""

import logging

import uno
import unohelper
from com.sun.star.frame import XDispatch, XDispatchProvider
from com.sun.star.lang import XComponent, XInitialization, XServiceInfo
from com.sun.star.ui import XSidebarPanel, XToolPanel, XUIElement, XUIElementFactory
from com.sun.star.ui.UIElementType import TOOLPANEL

log = logging.getLogger("ofiagente.ext")

PROTOCOL = "org.ofiagente.asistente:"
HANDLER_IMPL = "org.ofiagente.ProtocolHandler"
FACTORY_IMPL = "org.ofiagente.PanelFactory"


def _controller(ctx):
    from ofiagente_ui.controller import get_controller

    return get_controller(ctx)


class ProtocolHandler(unohelper.Base, XDispatchProvider, XDispatch, XInitialization, XServiceInfo):
    def __init__(self, ctx, *args):
        self.ctx = ctx
        self.frame = None

    # XInitialization
    def initialize(self, args):
        if args:
            self.frame = args[0]

    # XDispatchProvider
    def queryDispatch(self, url, target, flags):
        if url.Protocol == PROTOCOL:
            return self
        return None

    def queryDispatches(self, requests):
        return tuple(self.queryDispatch(r.FeatureURL, r.FrameName, r.SearchFlags) for r in requests)

    # XDispatch
    def dispatch(self, url, args):
        try:
            _controller(self.ctx).command(url.Path, frame=self.frame)
        except Exception:
            log.exception("Error al ejecutar %s", url.Complete)

    def addStatusListener(self, listener, url):
        try:
            from com.sun.star.frame import FeatureStateEvent

            ev = FeatureStateEvent()
            ev.FeatureURL = url
            ev.IsEnabled = True
            ev.Source = self
            listener.statusChanged(ev)
        except Exception:
            pass

    def removeStatusListener(self, listener, url):
        pass

    # XServiceInfo
    def getImplementationName(self):
        return HANDLER_IMPL

    def supportsService(self, name):
        return name == "com.sun.star.frame.ProtocolHandler"

    def getSupportedServiceNames(self):
        return ("com.sun.star.frame.ProtocolHandler",)


class ChatPanel(unohelper.Base, XUIElement, XToolPanel, XSidebarPanel, XComponent):
    def __init__(self, ctx, frame, parent_window, url):
        from ofiagente_ui.view import ChatView

        self.ctx = ctx
        self.frame = frame
        self.url = url
        self.view = ChatView(ctx, _controller(ctx), "panel", parent_window)

    # XUIElement
    @property
    def Frame(self):
        return self.frame

    @property
    def ResourceURL(self):
        return self.url

    @property
    def Type(self):
        return TOOLPANEL

    def getRealInterface(self):
        return self

    # XToolPanel
    @property
    def Window(self):
        return self.view.dialog

    def getWindow(self):
        return self.view.dialog

    def createAccessible(self, parent):
        return self.view.dialog.getAccessibleContext()

    # XSidebarPanel
    def getHeightForWidth(self, width):
        size = uno.createUnoStruct("com.sun.star.ui.LayoutSize")
        size.Minimum, size.Maximum, size.Preferred = 420, -1, 620
        return size

    def getMinimalWidth(self):
        return 220

    # XComponent
    def dispose(self):
        self.view.dispose()

    def addEventListener(self, listener):
        pass

    def removeEventListener(self, listener):
        pass


class PanelFactory(unohelper.Base, XUIElementFactory, XServiceInfo):
    def __init__(self, ctx, *args):
        self.ctx = ctx

    def createUIElement(self, url, args):
        frame = parent = None
        for a in args:
            if a.Name == "Frame":
                frame = a.Value
            elif a.Name == "ParentWindow":
                parent = a.Value
        if parent is None:
            from com.sun.star.lang import IllegalArgumentException

            raise IllegalArgumentException("Falta ParentWindow", self, 1)
        return ChatPanel(self.ctx, frame, parent, url)

    def getImplementationName(self):
        return FACTORY_IMPL

    def supportsService(self, name):
        return name == "com.sun.star.ui.UIElementFactory"

    def getSupportedServiceNames(self):
        return ("com.sun.star.ui.UIElementFactory",)


g_ImplementationHelper = unohelper.ImplementationHelper()
g_ImplementationHelper.addImplementation(ProtocolHandler, HANDLER_IMPL, ("com.sun.star.frame.ProtocolHandler",))
g_ImplementationHelper.addImplementation(PanelFactory, FACTORY_IMPL, ("com.sun.star.ui.UIElementFactory",))
