"""Servidor central de OfiAgente."""

import os
import sys

# El núcleo compartido vive en ../../core (en Docker se copia a /app/core).
_HERE = os.path.dirname(os.path.abspath(__file__))
for _cand in (os.path.join(_HERE, "..", "..", "core"), os.path.join(_HERE, "..", "core")):
    _cand = os.path.abspath(_cand)
    if os.path.isdir(os.path.join(_cand, "ofiagente_core")) and _cand not in sys.path:
        sys.path.insert(0, _cand)
