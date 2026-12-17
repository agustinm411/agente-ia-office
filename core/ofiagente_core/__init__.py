"""Núcleo compartido de OfiAgente.

Este paquete lo usan tres piezas:

* el servidor (solo importa ``catalog`` para declarar las herramientas al modelo);
* la extensión de LibreOffice (ejecuta acciones sobre el documento abierto);
* el agente local (ejecuta acciones con LibreOffice sin interfaz).

Solo usa la biblioteca estándar de Python (3.8 o superior) y ``uno``, que viene
con LibreOffice. Así funciona igual en Windows, macOS y Linux.
"""

VERSION = "0.1.0"
PRODUCT_NAME = "OfiAgente"  # Nombre provisional; ver docs/decisiones.md
