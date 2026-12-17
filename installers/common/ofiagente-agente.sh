#!/bin/sh
# Lanzador del agente local en Linux y macOS: busca el Python que puede usar
# LibreOffice (módulo «uno») y ejecuta el agente con los argumentos recibidos.
set -e
HERE="$(cd "$(dirname "$0")" && pwd -P)"
for d in "$HERE" /opt/ofiagente "/Applications/OfiAgente.app/Contents/Resources" "/Library/Application Support/OfiAgente/app"; do
  if [ -d "$d/ofiagente_agent" ]; then APP="$d"; break; fi
done
[ -n "$APP" ] || { echo "No se encontró el agente de OfiAgente." >&2; exit 1; }

PY=""
if [ "$(uname)" = "Darwin" ]; then
  for c in "/Applications/LibreOffice.app/Contents/Resources/python" "$HOME/Applications/LibreOffice.app/Contents/Resources/python"; do
    [ -x "$c" ] && PY="$c" && break
  done
else
  # LibreOffice de la distribución usa python3 + python3-uno; el de
  # LibreOffice.org (en /opt) trae «program» con uno.py.
  for p in /usr/lib/libreoffice/program /usr/lib64/libreoffice/program /opt/libreoffice*/program; do
    [ -f "$p/uno.py" ] && LOPROG="$p" && break
  done
  PY="$(command -v python3 || true)"
fi
[ -n "$PY" ] || { echo "No se encontró el Python de LibreOffice. Instala LibreOffice 24.2 o superior." >&2; exit 1; }
PYTHONPATH="$APP${LOPROG:+:$LOPROG}${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH
export OFIAGENTE_BUNDLE_DIR="$APP"
exec "$PY" -m ofiagente_agent "$@"
