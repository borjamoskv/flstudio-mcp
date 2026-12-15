#!/bin/bash
# Usa un entorno aislado para validar el controlador de FL. Requiere uv o Python 3.12.
set -eu
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
export PYTHONDONTWRITEBYTECODE=1
echo "Comprobación de FL Studio y MCP 2. La primera ejecución prepara las dependencias de Python."
if command -v uv >/dev/null 2>&1; then
    exec uv run --no-project --python 3.12 --with mcp==2.3.0 --with mido==1.3.3 --with python-rtmidi==1.5.8 python -m fl_club.probar_mac "$@"
fi
if ! command -v python3.12 >/dev/null 2>&1; then
    echo "Instala Python 3.12 desde python.org o uv y vuelve a abrir este archivo."
    exit 2
fi
carpeta="$HOME/Library/Caches/FL-Club/validacion-2.3.0"
if [ ! -x "$carpeta/bin/python" ]; then
    python3.12 -m venv "$carpeta"
fi
"$carpeta/bin/python" -m pip install --disable-pip-version-check --quiet mcp==2.3.0 mido==1.3.3 python-rtmidi==1.5.8
exec "$carpeta/bin/python" -m fl_club.probar_mac "$@"
