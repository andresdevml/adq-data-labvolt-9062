#!/usr/bin/env python3
"""Verificacion rapida en regimen estacionario (LabVolt 9062-12, Linux).

Adquiere `E1` e `I1` de forma continua con el firmware de streaming y muestra
tension/corriente RMS, pico, frecuencia, potencia, factor de potencia y
resistencia equivalente. Sirve para validar cableado y polaridad antes de un
ensayo de motor.

Uso:
  ./medir_e1_i1.py                        # 2 s a 2000 Hz/canal, rango bajo
  ./medir_e1_i1.py --range alto --dur 5   # motor / tensiones > 70 Vrms
  ./medir_e1_i1.py --fs 5000              # mas resolucion de forma de onda
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from medir_transitorio import (
    CANALES,
    Captura,
    compute_timing,
    find_device,
    open_interface,
    reload_firmware,
)

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUT = BASE_DIR / "salidas" / "grafica_e1_i1.png"


def detectar_frecuencia(x: np.ndarray, fs: float) -> float:
    x = x - x.mean()
    if x.std() < 1e-12:
        return 0.0
    z = np.where((x[:-1] < 0) & (x[1:] >= 0))[0]
    if len(z) < 2:
        return 0.0
    periodo = float(np.mean(np.diff(z)))
    return fs / periodo if periodo > 0 else 0.0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--dur", type=float, default=2.0,
                    help="duracion de la medicion en segundos (default 2)")
    ap.add_argument("--fs", default="2000",
                    help="muestras/s por canal o 'auto' (default 2000)")
    ap.add_argument("--range", choices=("bajo", "alto"), default="bajo",
                    help="rango de entrada (default bajo: +-100 V/+-3 A)")
    ap.add_argument("--espera", type=float, default=0.0,
                    help="cuenta atras antes de medir (default 0)")
    ap.add_argument("--sin-recarga", action="store_true",
                    help="no recargar el firmware 8051")
    ap.add_argument("--sin-contador", action="store_true",
                    help="no mostrar barra/contador en vivo")
    ap.add_argument("--plot", default=str(DEFAULT_OUT))
    a = ap.parse_args()

    if a.dur <= 0:
        raise SystemExit("--dur debe ser > 0")
    canales = ["E1", "I1"]
    codigos = [CANALES[c][0] for c in canales]
    div, fs_total, fs_ch, nota = compute_timing(a.fs, len(canales))
    print(f"E1=0x{codigos[0]:02X}  I1=0x{codigos[1]:02X}  "
          f"div={div}  fs={fs_ch:.1f} Hz/canal  rango={a.range}")
    if nota:
        print(f"NOTA: {nota}")

    if not a.sin_recarga:
        reload_firmware()
    dev = find_device()
    open_interface(dev)

    if a.espera > 0:
        import time
        for k in range(int(a.espera), 0, -1):
            print(f"  {k}...", end=" ", flush=True)
            time.sleep(1)
        print()

    cap = Captura(
        dev=dev, codes=codigos, div=div, rango=a.range, fs_ch=fs_ch,
        dur=a.dur, guardado="inicio", aout_defs=[{}, {}],
        sinc_debounce_ms=0.0, mostrar_contador=not a.sin_contador,
        mantener_aout=False,
    )
    cap.ejecutar()
    res = cap.datos()
    if res is None:
        raise SystemExit("Sin datos utiles: verifica conectividad y alimentacion del DAI.")

    t = res["t"]
    v = res["series"]["E1_V"]
    i = res["series"]["I1_A"]
    n = min(len(v), len(i))
    v, i, t = v[:n], i[:n], t[:n]

    v_rms = float(np.sqrt(np.mean(v ** 2)))
    i_rms = float(np.sqrt(np.mean(i ** 2)))
    p = float(np.mean(v * i))
    s = v_rms * i_rms
    pf = p / s if s > 1e-12 else 0.0
    r = v_rms / i_rms if i_rms > 1e-12 else float("inf")
    f = detectar_frecuencia(v, fs_ch)

    print("\n--- Medicion ---")
    print(f"  muestras   = {n}")
    print(f"  V_rms      = {v_rms:8.3f} V     V_pico = {np.max(v):8.3f} V     "
          f"V_dc = {np.mean(v):+7.3f} V")
    print(f"  I_rms      = {i_rms:8.3f} A     I_pico = {np.max(i):8.3f} A     "
          f"I_dc = {np.mean(i):+7.3f} A")
    print(f"  f          = {f:8.2f} Hz")
    print(f"  P          = {p:8.3f} W     S = {s:8.3f} VA     FP = {pf:6.3f}")
    if np.isfinite(r):
        print(f"  R          = {r:8.3f} ohm")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    Path(a.plot).parent.mkdir(parents=True, exist_ok=True)
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 6), sharex=True)
    ax1.plot(t, v, color="tab:blue", lw=0.8)
    ax1.set_ylabel("Voltaje E1 [V]")
    ax1.set_title(f"LabVolt 9062-12 - E1/I1  ({f:.1f} Hz, {fs_ch:.0f} Hz/canal)")
    ax1.grid(True, alpha=0.4)
    ax2.plot(t, i, color="tab:orange", lw=0.8)
    ax2.set_ylabel("Corriente I1 [A]")
    ax2.set_xlabel("Tiempo [s]")
    ax2.grid(True, alpha=0.4)
    fig.tight_layout()
    fig.savefig(a.plot, dpi=120)
    plt.close(fig)
    print(f"  grafico    = {a.plot}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
