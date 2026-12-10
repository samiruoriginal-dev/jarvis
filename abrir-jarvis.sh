#!/usr/bin/env bash
# Abre o JARVIS no Linux (equivalente ao "Abrir Jarvis.bat" do Windows). Instale antes com ./instalar-linux.sh
cd "$(dirname "$(readlink -f "$0")")/jarvis"
PY=../.venv/bin/python
[ -x "$PY" ] || PY=python3
if [ "${XDG_SESSION_TYPE:-}" = "wayland" ]; then
    echo "Aviso: sessão Wayland. O controle de janelas só funciona em apps do XWayland (veja o LEIA-ME)." >&2
fi
exec "$PY" app.py "$@"
