#!/usr/bin/env python3
"""Prueba de banco del DAI LabVolt 9062-12 (hardware real).

Ejecuta tres pruebas encadenadas sobre el firmware de streaming:

  1. `E1`/`I1` en regimen: comprueba que la fuente de prueba entrega el
     voltaje/corriente esperados (por defecto 10.5 Vrms y 1.06 Arms) y 60 Hz.
  2. `AOut1 -> T` y `AOut1 -> AI3`: escalones 0, +5, -5 y +2.5 V; verifica que
     ambas entradas siguen la consigna y coinciden entre si.
  3. `AOut2 -> ENTRADA SINC. [TTL]`: tres pulsos; con `--guardado sinc3` el
     guardado debe arrancar en el tercer flanco, con `AOut1` ya en el valor
     programado por los flancos 1 y 2.

Cableado necesario para las pruebas 2 y 3:
  - SALIDA ANALOGICA 1 -> T y AI3
  - SALIDA ANALOGICA 2 -> ENTRADA SINC. [TTL]

Uso:
  ./probar_banco.py
  ./probar_banco.py --sin-e1i1          # si E1/I1 no estan en la fuente 10 V/1 A
  ./probar_banco.py --v-esperado 15 --i-esperado 1.5 --tol-e1i1 0.2
"""
from __future__ import annotations

import argparse
import sys

import numpy as np

from medir_transitorio import (
    CANALES,
    Captura,
    compute_timing,
    find_device,
    open_interface,
    parse_aout,
    reload_firmware,
)


def _captura(dev, canales, dur, fs, *, rango="bajo", guardado="inicio",
             aout1="", aout2="", debounce=100.0):
    codes = [CANALES[c][0] for c in canales]
    div, _fs_total, fs_ch, _nota = compute_timing(fs, len(codes))
    cap = Captura(
        dev=dev, codes=codes, div=div, rango=rango, fs_ch=fs_ch, dur=dur,
        guardado=guardado,
        aout_defs=[parse_aout(aout1, "--aout1"), parse_aout(aout2, "--aout2")],
        sinc_debounce_ms=debounce, mostrar_contador=False,
        mantener_aout=False,
    )
    cap.ejecutar()
    return cap, cap.datos(), fs_ch


def _media(res, canal, t1, t2):
    t = res["t"]
    m = (t >= t1) & (t < t2)
    if not m.any():
        return float("nan")
    return float(np.mean(res["series"][canal][m]))


def _rms(x):
    return float(np.sqrt(np.mean(x ** 2)))


def _frecuencia(x, fs):
    x = x - x.mean()
    if x.std() < 1e-12:
        return 0.0
    z = np.where((x[:-1] < 0) & (x[1:] >= 0))[0]
    if len(z) < 2:
        return 0.0
    return fs / float(np.mean(np.diff(z)))


def _ok(nombre, cond, detalle):
    print(f"  [{' OK ' if cond else 'FALLA'}] {nombre}: {detalle}")
    return bool(cond)


def prueba_e1_i1(dev, v_esp, i_esp, tol):
    print("\n[1] Regimen E1/I1")
    cap, res, fs = _captura(dev, ["E1", "I1"], dur=1.0, fs="2000")
    if res is None:
        return _ok("E1/I1", False, "sin datos")
    v, i = res["series"]["E1_V"], res["series"]["I1_A"]
    vr, ir, f = _rms(v), _rms(i), _frecuencia(v, fs)
    det = (f"V_rms={vr:.3f} V (esp {v_esp:.2f} +/-{tol*100:.0f}%), "
           f"I_rms={ir:.3f} A (esp {i_esp:.2f}), f={f:.2f} Hz")
    cond = (abs(vr - v_esp) <= tol * v_esp
            and abs(ir - i_esp) <= tol * i_esp
            and abs(f - 60.0) <= 5.0)
    return _ok("E1/I1", cond, det)


def prueba_aout1(dev, tol_v):
    print("\n[2] AOut1 -> T / AI3")
    pasos = [(0.0, 0.0), (0.4, 5.0), (1.2, -5.0), (2.0, 2.5), (2.8, 0.0)]
    aout1 = "inicio: " + ", ".join(f"{t}:{v}" for t, v in pasos)
    cap, res, _fs = _captura(dev, ["T", "AI3", "E1", "I1"], dur=3.2,
                             fs="1000", aout1=aout1)
    if res is None:
        return _ok("AOut1", False, "sin datos")
    todo_ok = True
    for k in range(len(pasos) - 1):
        t1 = pasos[k][0] + 0.25
        t2 = pasos[k + 1][0] - 0.10
        vt = _media(res, "T_V", t1, t2)
        va = _media(res, "AI3_V", t1, t2)
        consigna = pasos[k][1]
        cond = (abs(vt - consigna) <= tol_v
                and abs(va - consigna) <= tol_v
                and abs(vt - va) <= 0.08)
        todo_ok &= _ok(f"paso {consigna:+.1f} V", cond,
                       f"T={vt:+.3f} V  AI3={va:+.3f} V  "
                       f"(err={vt - consigna:+.3f} V)")
    return todo_ok


def prueba_sinc(dev, tol_v):
    print("\n[3] AOut2 -> SINC y guardado en sinc3")
    aout1 = "sinc1: 0:2.0 ; sinc2: 0:3.0"
    aout2 = ("inicio: 0:0.0, 0.2:5.0, 0.35:0.0, 0.7:5.0, 0.85:0.0, "
             "1.2:5.0, 1.35:0.0")
    cap, res, _fs = _captura(
        dev, ["T", "AI3", "E1", "I1"], dur=0.5, fs="1000",
        guardado="sinc3", aout1=aout1, aout2=aout2, debounce=100.0,
    )
    if res is None:
        return _ok("SINC", False, "no arranco el guardado en sinc3")
    n_ok = _ok("flancos detectados", cap.n_edges == 3,
               f"{cap.n_edges} (esperados 3)")
    t_ok = _ok("muestras capturadas", len(res["t"]) == 500,
               f"{len(res['t'])} (esperadas 500)")
    s_ok = _ok("marca SINC en t=0", len(res["sinc_t"]) == 1
               and abs(float(res["sinc_t"][0])) < 0.02,
               f"{len(res['sinc_t'])} marca(s)")
    vt = float(np.mean(res["series"]["T_V"]))
    va = float(np.mean(res["series"]["AI3_V"]))
    a_ok = _ok("AOut1 programado antes del guardado",
               abs(vt - 3.0) <= tol_v and abs(va - 3.0) <= tol_v,
               f"T={vt:+.3f} V  AI3={va:+.3f} V  (esperado +3.0 V)")
    e_ok = _ok("E1/I1 siguen adquiriendo",
               _rms(res["series"]["E1_V"]) > 1.0
               and _rms(res["series"]["I1_A"]) > 0.1,
               f"E1={_rms(res['series']['E1_V']):.2f} Vrms  "
               f"I1={_rms(res['series']['I1_A']):.3f} Arms")
    return n_ok and t_ok and s_ok and a_ok and e_ok


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--sin-e1i1", action="store_true",
                    help="omite la comprobacion E1/I1 (fuente 10 V / 1 A)")
    ap.add_argument("--v-esperado", type=float, default=10.5,
                    help="Vrms esperada en E1 (default 10.5)")
    ap.add_argument("--i-esperado", type=float, default=1.06,
                    help="Arms esperada en I1 (default 1.06)")
    ap.add_argument("--tol-e1i1", type=float, default=0.30,
                    help="tolerancia relativa para E1/I1 (default 0.30)")
    ap.add_argument("--tol-aout", type=float, default=0.35,
                    help="tolerancia absoluta de los escalones AOut [V] (default 0.35)")
    ap.add_argument("--sin-recarga", action="store_true",
                    help="no recargar el firmware 8051")
    a = ap.parse_args()

    if not a.sin_recarga:
        print("Recargando firmware 8051...")
        reload_firmware()
    dev = find_device()
    open_interface(dev)

    resultados = []
    if not a.sin_e1i1:
        resultados.append(prueba_e1_i1(dev, a.v_esperado, a.i_esperado,
                                       a.tol_e1i1))
    resultados.append(prueba_aout1(dev, a.tol_aout))
    resultados.append(prueba_sinc(dev, a.tol_aout))

    print("\n" + "=" * 60)
    if all(resultados):
        print("RESULTADO: TODAS LAS PRUEBAS PASARON")
        return 0
    print("RESULTADO: HAY FALLOS (revisa cableado, firmware o calibracion)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
