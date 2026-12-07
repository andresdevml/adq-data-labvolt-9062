#!/usr/bin/env bash
# Lanzador rapido para captura de transitorio de arranque de motor y estrella-triangulo.
#
# Uso:
#   bash medir_motor.sh                    # 10 s, fs auto, E1,I1,T,N, espera 3 s
#   bash medir_motor.sh 19                 # 19 s
#   bash medir_motor.sh 10 500             # 10 s a 500 Hz/canal
#   bash medir_motor.sh 16 auto 5          # 16 s, fs auto, espera 5 s
#   CANALES=E1,I1 bash medir_motor.sh 10   # elegir canales
#
# Variables de entorno:
#   CANALES  lista de canales (default: E1,I1,T,N)
#   RANGO    bajo|alto (default: alto, para red 120/208 V)
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DUR="${1:-10}"
FS="${2:-auto}"
ESPERA="${3:-3}"
CANALES="${CANALES:-E1,I1,T,N}"
RANGO="${RANGO:-alto}"

if ! lsusb | grep -qi '0bad:'; then
    echo "ERROR: el DAI LabVolt no aparece en USB."
    echo "Revisa el cable USB y la alimentacion de 24 V AC del DAI."
    echo "Comprueba con:  lsusb -d 0bad:"
    exit 1
fi

mkdir -p "${SCRIPT_DIR}/salidas"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT="${SCRIPT_DIR}/salidas/transitorio_${STAMP}"

echo "=================================================="
echo "  Captura continua de transitorio del motor"
echo "  Canales  : ${CANALES}"
echo "  Duracion : ${DUR} s"
echo "  fs/canal : ${FS}"
echo "  Rango    : ${RANGO}"
echo "  Espera   : ${ESPERA} s"
echo "=================================================="
echo

python3 "${SCRIPT_DIR}/medir_transitorio.py" \
    --canales "${CANALES}" --dur "$DUR" --fs "$FS" --range "$RANGO" \
    --guardado inicio --espera "$ESPERA" \
    --plot "${OUT}.png" --csv "${OUT}.csv"

echo
echo "Archivos generados:"
echo "  ${OUT}.png"
echo "  ${OUT}.csv"
