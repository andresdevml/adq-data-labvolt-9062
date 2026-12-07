#!/usr/bin/env bash
# Prueba completa: offline (sin hardware) + banco real (hardware conectado).
#
# Uso:
#   ./testear_todo.sh                  # todo
#   ./testear_todo.sh --sin-e1i1       # omite la comprobacion de la fuente 10 V/1 A
#
# El banco real requiere:
#   - DAI alimentado con 24 V AC y conectado por USB
#   - SALIDA ANALOGICA 1 -> T y AI3
#   - SALIDA ANALOGICA 2 -> ENTRADA SINC. [TTL]
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

echo "=================================================="
echo "  1/2  Pruebas offline (sin hardware)"
echo "=================================================="
if ! python3 test_medir_transitorio.py; then
    echo "FALLARON LAS PRUEBAS OFFLINE"
    exit 1
fi

echo
echo "=================================================="
echo "  2/2  Pruebas de banco (hardware real)"
echo "=================================================="
if ! python3 probar_banco.py "$@"; then
    echo "FALLARON LAS PRUEBAS DE BANCO"
    exit 1
fi

echo
echo "TODO OK"
