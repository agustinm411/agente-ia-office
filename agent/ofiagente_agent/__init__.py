"""Agente local de OfiAgente.

Se ejecuta con el Python que trae LibreOffice (o python3 + python3-uno en
Linux). Recibe tareas del servidor por HTTPS saliente (espera larga) y las
ejecuta en un LibreOffice sin interfaz con perfil propio, solo dentro de las
carpetas permitidas.
"""

import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))
# En el repositorio el núcleo está en ../../core; instalado, va junto al agente.
for _cand in (os.path.join(_here, "..", "..", "core"), os.path.join(_here, "..")):
    if os.path.isdir(os.path.join(_cand, "ofiagente_core")) and _cand not in sys.path:
        sys.path.insert(0, os.path.abspath(_cand))
        break
