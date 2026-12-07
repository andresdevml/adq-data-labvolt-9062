#!/usr/bin/env python3
"""adq_data.py - Adquisicion continua multicanal con el DAI LabVolt 9062-12 en Linux.

Lee por USB cualquiera de las 16 entradas analogicas del panel frontal
(`E1..E3`, `I1..I3`, `T`, `N`, `AI1..AI8`) de forma siempre continua, con
duracion (`--dur`) y frecuencia por canal (`--fs`) configurables, y gobierna
las salidas analogicas `AOut1`/`AOut2` y el inicio del guardado con secuencias
cronometradas disparadas al inicio o por flancos de `ENTRADA SINC. [TTL]`.

Escalas de fabrica:
  - E1/E2/E3 : +-100 V (rango bajo) o +-400 V (rango alto)
  - I1/I2/I3 : +-3 A   (rango bajo) o +-12 A  (rango alto)
  - T, N, AI1..AI8 : +-10 V directos

Sintaxis de las secuencias de salida (string por evento):
  "<evento>: t0:V0, t1:V1 ; <evento2>: ..."
donde <evento> es `inicio` o `sinc1`, `sinc2`, ... y los tiempos son relativos
al evento (segundos, crecientes) y las tensiones estan en [-10.0, +10.0] V.

Ejemplos:
  # E1 e I1 a 2 kHz/canal durante 10 s
  ./adq_data.py --canales E1,I1 --dur 10 --fs 2000

  # 9 canales, rango alto, escala maxima
  ./adq_data.py --canales E1,E2,E3,I1,I2,I3,T,N,AI1 --range alto

  # AOut1 hace una rampa en sinc1 y el guardado arranca en sinc3
  ./adq_data.py --guardado sinc3 \
      --aout1 "sinc1: 0:0.0, 1.0:5.0, 2.0:0.0" \
      --aout2 "sinc1: 0:2.0, 1.0:4.0"
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import time

import numpy as np
import usb.core
import usb.util

BASE_DIR = Path(__file__).resolve().parent
FW_PATH = BASE_DIR / "firmware_9062.hex"
LOADER_PATH = BASE_DIR / "load_firmware.py"
DEFAULT_OUT_DIR = BASE_DIR / "salidas"

VID, PID_RUN, PID_BOOT = 0x0BAD, 0x0001, 0x0000

# Reloj efectivo del Timer2 del EZ-USB AN21xx medido en hardware:
#   RCAP2    = 65536 - 2 * N_ch * div
#   fs_total = TIMER2_HZ / (2 * N_ch * div)
#   fs_canal = fs_total / N_ch
TIMER2_HZ = 4_000_000
FS_TOTAL_MAX = 50_000       # tope fisico del ADC/8051
FS_TOTAL_RECOMENDADO = 16_000  # por encima se avisa (ancho de banda USB)

RANGOS = {
    "bajo": {"V": 100.0, "A": 3.0},
    "alto": {"V": 400.0, "A": 12.0},
}

# nombre -> (codigo MUX 0x7845, magnitud, sufijo de columna)
CANALES = {
    "E1": (0x00, "V"), "I1": (0x01, "A"),
    "E2": (0x02, "V"), "I2": (0x03, "A"),
    "E3": (0x04, "V"), "I3": (0x05, "A"),
    "T":  (0x06, "V"), "N":  (0x07, "V"),
    "AI1": (0x08, "V"), "AI2": (0x09, "V"),
    "AI3": (0x0A, "V"), "AI4": (0x0B, "V"),
    "AI5": (0x0C, "V"), "AI6": (0x0D, "V"),
    "AI7": (0x0E, "V"), "AI8": (0x0F, "V"),
}
ORDEN_TODOS = ["E1", "I1", "E2", "I2", "E3", "I3", "T", "N",
               "AI1", "AI2", "AI3", "AI4", "AI5", "AI6", "AI7", "AI8"]
ALIAS = {f"AUX{k}": f"AI{k}" for k in range(1, 9)}


# ---------------------------------------------------------------------------
# Canales y escalado
# ---------------------------------------------------------------------------
def parse_canales(txt: str) -> list[str]:
    """Convierte 'E1, I1, aux3' en ['E1','I1','AI3'] validando 1..16 unicos."""
    txt = (txt or "").strip()
    if not txt:
        raise ValueError("--canales no puede estar vacio")
    if txt.lower() in ("all", "todos", "*"):
        return list(ORDEN_TODOS)
    out: list[str] = []
    for raw in txt.replace(";", ",").split(","):
        name = raw.strip().upper()
        if not name:
            continue
        name = ALIAS.get(name, name)
        if name not in CANALES:
            raise ValueError(
                f"canal desconocido: {raw.strip()!r} "
                f"(validos: {', '.join(ORDEN_TODOS)}; alias AUX1..AUX8)"
            )
        if name in out:
            raise ValueError(f"canal duplicado: {name}")
        out.append(name)
    if not 1 <= len(out) <= 16:
        raise ValueError("--canales debe tener entre 1 y 16 entradas")
    return out


def escala_canal(name: str, rango: str) -> float:
    """Factor counts -> unidad fisica para el canal y rango dados."""
    mag = CANALES[name][1]
    if mag == "A":
        return RANGOS[rango]["A"] / 2048.0
    if name.startswith("E"):
        return RANGOS[rango]["V"] / 2048.0
    return 10.0 / 2048.0  # T, N y AI1..AI8: +-10 V directos


def unidad_canal(name: str) -> str:
    return CANALES[name][1]


def columna_canal(name: str) -> str:
    return f"{name}_{unidad_canal(name)}"


# ---------------------------------------------------------------------------
# Temporizacion y bloque de configuracion
# ---------------------------------------------------------------------------
def compute_timing(fs_arg, n_ch: int):
    """Devuelve (div, fs_total, fs_ch, nota) para captura continua."""
    max_div = 65535 // (2 * n_ch)
    nota = None
    if fs_arg is None or str(fs_arg).lower() == "auto":
        div = math.ceil(TIMER2_HZ / (2 * n_ch * FS_TOTAL_RECOMENDADO))
        div = max(1, min(div, max_div))
    else:
        try:
            fs_req = float(fs_arg)
        except (TypeError, ValueError):
            raise ValueError("--fs debe ser un numero > 0 o 'auto'")
        if fs_req <= 0:
            raise ValueError("--fs debe ser > 0")
        div = int(round(TIMER2_HZ / (2 * n_ch * n_ch * fs_req)))
        div = max(1, min(div, max_div))

    fs_total = TIMER2_HZ / (2 * n_ch * div)
    if fs_total > FS_TOTAL_MAX:
        div = math.ceil(TIMER2_HZ / (2 * n_ch * FS_TOTAL_MAX))
        div = max(1, min(div, max_div))
        fs_total = TIMER2_HZ / (2 * n_ch * div)
        nota = (f"fs total limitada a {fs_total:.0f} Hz "
                f"({FS_TOTAL_MAX} Hz es el maximo fisico)")
    elif fs_total > FS_TOTAL_RECOMENDADO:
        nota = (f"fs total = {fs_total:.0f} Hz (> {FS_TOTAL_RECOMENDADO} Hz): "
                f"puede haber perdida de paquetes USB")
    fs_ch = fs_total / n_ch
    return div, fs_total, fs_ch, nota


def code12(volts: float) -> int:
    """-10..+10 V -> codigo 12 bits (2048 = 0 V)."""
    return int(round((float(volts) + 10.0) * 4096.0 / 20.0)) & 0x0FFF


def build_block(codes: list[int], div: int, rango: str,
                dac1: float = 0.0, dac2: float = 0.0,
                update_dac: bool = False) -> bytes:
    """Bloque de 29 B para EP 0x04 OUT (config o actualizacion de DAC)."""
    n_ch = len(codes)
    rcap2 = (65536 - 2 * n_ch * div) & 0xFFFF
    blk = bytearray(29)
    blk[0] = 0x00                 # PWM off
    blk[1] = 0xFF                 # TH1
    blk[2] = (rcap2 >> 8) & 0xFF  # RCAP2H
    blk[3] = rcap2 & 0xFF         # RCAP2L
    blk[4] = 0x00                 # T2CON.1 = 0 (reloj interno)
    blk[5] = 0xFF                 # N_blocks = 0xFF -> streaming continuo
    blk[6] = 0x00
    blk[7] = n_ch
    for i, c in enumerate(codes):
        blk[8 + i] = c & 0x0F
    c1 = 0x4000 | code12(dac1)
    c2 = 0xC000 | code12(dac2)
    blk[24], blk[25] = (c1 >> 8) & 0xFF, c1 & 0xFF
    blk[26], blk[27] = (c2 >> 8) & 0xFF, c2 & 0xFF
    blk[28] = (0x3F if rango == "bajo" else 0x00) | (0x80 if update_dac else 0x00)
    return bytes(blk)


# ---------------------------------------------------------------------------
# USB
# ---------------------------------------------------------------------------
def reload_firmware() -> None:
    if not FW_PATH.is_file():
        raise SystemExit(f"No se encontro el firmware: {FW_PATH}")
    if not LOADER_PATH.is_file():
        raise SystemExit(f"No se encontro el cargador: {LOADER_PATH}")
    r = subprocess.run(
        [sys.executable, str(LOADER_PATH), str(FW_PATH), "--no-verify"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise SystemExit(f"No se pudo cargar el firmware:\n{r.stdout}\n{r.stderr}")
    time.sleep(0.7)


def find_device():
    dev = usb.core.find(idVendor=VID, idProduct=PID_RUN)
    if dev is not None:
        return dev
    if usb.core.find(idVendor=VID, idProduct=PID_BOOT) is None:
        raise SystemExit("DAI no encontrado (0bad:0000 / 0bad:0001). Revisa el USB.")
    print("Cargando firmware 8051 en el DAI...")
    reload_firmware()
    for _ in range(10):
        time.sleep(0.5)
        dev = usb.core.find(idVendor=VID, idProduct=PID_RUN)
        if dev is not None:
            return dev
    raise SystemExit("El DAI no re-enumero como 0bad:0001 tras cargar el firmware.")


def open_interface(dev) -> None:
    dev.set_interface_altsetting(0, 1)
    try:
        usb.util.claim_interface(dev, 0)
    except usb.core.USBError:
        pass


# ---------------------------------------------------------------------------
# Decodificacion del stream EP 0x82
# ---------------------------------------------------------------------------
def decode_stream(raw: bytes, codes: list[int]) -> dict[int, np.ndarray]:
    """Decodifica muestras 16 bits -> {codigo MUX: cuentas firmadas}.

    Cada palabra es [ADC11..0 | eco_MUX]. Por la latencia de 1 ranura del
    pipeline, la muestra con eco `c_k` pertenece al canal anterior de la tabla
    ciclica. Para 1 canal se descarta la primera muestra (dummy).
    """
    words = np.frombuffer(raw[:len(raw) // 2 * 2], dtype=">u2")
    vals = ((words >> 4) & 0x0FFF).astype(np.int32) - 2048
    echo = (words & 0x000F).astype(np.int32)
    n = len(codes)
    if n == 1:
        return {codes[0]: vals[1:].copy()}
    out: dict[int, np.ndarray] = {}
    for k, c in enumerate(codes):
        prev = codes[(k - 1) % n]
        out[prev] = vals[echo == c].copy()
    return out


# ---------------------------------------------------------------------------
# Secuencias cronometradas de AOut1/AOut2
# ---------------------------------------------------------------------------
EVENT_RE = re.compile(r"^(inicio|sinc([1-9][0-9]*))$")


def parse_evento(txt: str) -> str:
    ev = txt.strip().lower()
    if not EVENT_RE.match(ev):
        raise ValueError(
            f"evento invalido: {txt.strip()!r} (usa 'inicio' o 'sincK', K>=1)"
        )
    return ev


def parse_aout(spec: str, nombre: str) -> dict[str, list[tuple[float, float]]]:
    """Parsea '<evento>: t:V, t:V ; ...' a {evento: [(t, V), ...]}."""
    if not spec or not spec.strip():
        return {}
    res: dict[str, list[tuple[float, float]]] = {}
    for parte in spec.split(";"):
        parte = parte.strip()
        if not parte:
            continue
        if ":" not in parte:
            raise ValueError(
                f"{nombre}: falta ':' en {parte!r}; usa '<evento>: t:V, t:V'"
            )
        ev_txt, pasos_txt = parte.split(":", 1)
        ev = parse_evento(ev_txt)
        if ev in res:
            raise ValueError(f"{nombre}: evento repetido '{ev}'")
        pasos: list[tuple[float, float]] = []
        for paso in pasos_txt.split(","):
            paso = paso.strip()
            if not paso:
                continue
            if ":" not in paso:
                raise ValueError(f"{nombre}: paso invalido {paso!r} (usa t:V)")
            t_txt, v_txt = paso.split(":", 1)
            try:
                t = float(t_txt)
                v = float(v_txt)
            except ValueError:
                raise ValueError(f"{nombre}: paso invalido {paso!r}")
            if not math.isfinite(t) or not math.isfinite(v):
                raise ValueError(f"{nombre}: valores no finitos en {paso!r}")
            if t < 0:
                raise ValueError(f"{nombre}: tiempo negativo en {paso!r}")
            if not -10.0 <= v <= 10.0:
                raise ValueError(f"{nombre}: tension fuera de [-10, +10] V en {paso!r}")
            if pasos and t <= pasos[-1][0]:
                raise ValueError(f"{nombre}: tiempos no crecientes en {paso!r}")
            pasos.append((t, v))
        if not pasos:
            raise ValueError(f"{nombre}: evento '{ev}' sin pasos")
        res[ev] = pasos
    return res


class SalidaCronometrada:
    """Estado de una salida AOut: string activo y valor actual."""

    def __init__(self, canal: int):
        self.canal = canal
        self.valor = 0.0
        self.activo: dict | None = None

    def ocupada(self, ahora: float) -> bool:
        if self.activo is None:
            return False
        return ahora < self.activo["t0"] + self.activo["ultimo_t"]

    def iniciar(self, pasos: list[tuple[float, float]], ahora: float) -> None:
        self.activo = {
            "t0": ahora,
            "pasos": pasos,
            "ultimo_t": pasos[-1][0],
            "idx": 0,
        }

    def pasos_vencidos(self, ahora: float) -> list[float]:
        """Tensiones cuyo instante ya llego (en orden), avanzando el indice."""
        st = self.activo
        if st is None:
            return []
        out: list[float] = []
        while st["idx"] < len(st["pasos"]):
            t_rel, valor = st["pasos"][st["idx"]]
            if st["t0"] + t_rel > ahora:
                break
            out.append(valor)
            st["idx"] += 1
        if st["idx"] >= len(st["pasos"]) and ahora >= st["t0"] + st["ultimo_t"]:
            self.activo = None
        return out


# ---------------------------------------------------------------------------
# Captura continua con maquina de estados de eventos
# ---------------------------------------------------------------------------
class Captura:
    def __init__(self, dev, codes, div, rango, fs_ch, dur, guardado,
                 aout_defs, sinc_debounce_ms, mostrar_contador=True,
                 mantener_aout=False):
        self.dev = dev
        self.codes = codes
        self.n_ch = len(codes)
        self.div = div
        self.rango = rango
        self.fs_ch = fs_ch
        self.dur = dur
        self.guardado_evt = guardado
        self.sinc_debounce = max(0.0, sinc_debounce_ms / 1000.0)
        self.mostrar_contador = mostrar_contador
        self.mantener_aout = mantener_aout

        self.n_want = max(1, int(round(dur * fs_ch)))
        self.salidas = [SalidaCronometrada(0), SalidaCronometrada(1)]
        self.aout_defs = aout_defs  # [dict evento->pasos, dict]

        self.packets: list[tuple[float, bytes]] = []   # (t_llegada, 64 B)
        self.pkt_counts: list[int] = []                # flancos aceptados por paquete
        self.perfiles: list[list[tuple[float, float]]] = [[], []]
        self.edge_times: list[float] = []
        self.edge_ks: list[int] = []

        self.prev_edges_byte: int | None = None
        self.last_edge_t: float | None = None
        self.low_since: float | None = None
        self.n_edges = 0

        self.started = False
        self.t_zero = 0.0
        self.start_packet = 0
        self.capture_samples = 0
        self.samples_in_packet = 0

        self.omitidos: list[str] = []
        self.eventos: list[str] = []
        self.err: str | None = None

    # -- DAC ---------------------------------------------------------------
    def _escribir_dac(self) -> None:
        blk = build_block(self.codes, self.div, self.rango,
                          dac1=self.salidas[0].valor,
                          dac2=self.salidas[1].valor,
                          update_dac=True)
        try:
            self.dev.write(0x04, blk, timeout=1000)
        except usb.core.USBError:
            pass

    def _fijar_salida(self, canal: int, valor: float, ahora: float) -> None:
        self.salidas[canal].valor = float(valor)
        self.perfiles[canal].append((ahora, float(valor)))
        self._escribir_dac()

    def _aplicar_pasos(self, ahora: float) -> None:
        for canal, sal in enumerate(self.salidas):
            for valor in sal.pasos_vencidos(ahora):
                self._fijar_salida(canal, valor, ahora)

    # -- eventos -----------------------------------------------------------
    def _disparar(self, evento: str, ahora: float) -> None:
        """Ejecuta las acciones asociadas a un evento (inicio o sincK)."""
        self.eventos.append(evento)
        for canal in (0, 1):
            pasos = self.aout_defs[canal].get(evento)
            if not pasos:
                continue
            sal = self.salidas[canal]
            if sal.ocupada(ahora):
                msg = (f"{'AOut1' if canal == 0 else 'AOut2'}: string '{evento}' "
                       f"omitido (salida ocupada)")
                self.omitidos.append(msg)
                print(f"\n  AVISO: {msg}")
                continue
            sal.iniciar(pasos, ahora)
            self._aplicar_pasos(ahora)

        if evento == self.guardado_evt and not self.started:
            self.started = True
            self.t_zero = ahora
            # incluir el paquete actual: el flanco pudo ocurrir dentro de el y
            # asi no se pierde ninguna muestra posterior al evento.
            self.start_packet = max(0, len(self.packets) - 1)
            self.capture_samples = 0
            print(f"\n  >>> GUARDADO INICIADO por '{evento}' <<<")

    def _procesar_flancos(self, edges_byte: int, nivel: int,
                          ahora: float) -> None:
        if self.prev_edges_byte is None:
            # el firmware reinicia el contador en cada arranque de adquisicion
            self.prev_edges_byte = 0
        delta = (edges_byte - self.prev_edges_byte) & 0xFF
        self.prev_edges_byte = edges_byte

        if nivel == 0 and self.low_since is None:
            self.low_since = ahora

        for _ in range(delta):
            if (self.sinc_debounce > 0 and self.last_edge_t is not None
                    and ahora - self.last_edge_t < self.sinc_debounce):
                continue
            # la linea debe haber estado en bajo al menos 20 ms antes del flanco
            if self.low_since is not None and ahora - self.low_since < 0.020:
                continue
            self.last_edge_t = ahora
            self.low_since = None
            self.n_edges += 1
            self.edge_times.append(ahora)
            self.edge_ks.append(self.n_edges)
            self._disparar(f"sinc{self.n_edges}", ahora)

    # -- bucle -------------------------------------------------------------
    def _vaciar_entrada(self) -> None:
        """Descarta paquetes residuales de una corrida anterior en EP 0x82."""
        vacios = 0
        for _ in range(100):
            try:
                self.dev.read(0x82, 64, timeout=1)
                vacios = 0
            except usb.core.USBError:
                vacios += 1
                if vacios >= 2:
                    break
            except Exception:  # noqa: BLE001
                break

    def ejecutar(self) -> None:
        """Arranca el streaming y consume paquetes hasta completar --dur."""
        self._vaciar_entrada()
        blk = build_block(self.codes, self.div, self.rango)
        try:
            self.dev.write(0x04, blk, timeout=1000)
            time.sleep(0.05)
            t_cmd = time.monotonic()
            self.dev.write(0x02, bytes([0x01]), timeout=1000)
        except usb.core.USBError as e:
            raise SystemExit(f"No se pudo iniciar la adquisicion USB: {e}")
        self.t_zero = t_cmd

        self._disparar("inicio", t_cmd)
        self._aplicar_pasos(t_cmd)

        ultimo_print = 0.0
        set_objetivo = None
        if self.started:  # partio en 'inicio'
            set_objetivo = self.n_want * self.n_ch + 6 * self.n_ch

        while True:
            ahora = time.monotonic()
            self._aplicar_pasos(ahora)

            try:
                raw = bytes(self.dev.read(0x82, 64, timeout=2))
            except usb.core.USBError as e:
                if getattr(e, "errno", None) == 19:
                    self.err = "DAI desconectado durante la captura"
                    print(f"\n  AVISO: {self.err}")
                    break
                raw = b""
            except Exception as e:  # noqa: BLE001
                self.err = f"error USB: {e}"
                break

            if raw and len(raw) >= 4:
                t_pkt = time.monotonic()
                n_samp = (len(raw) - 4) // 2
                self.packets.append((t_pkt, raw))
                self.samples_in_packet = n_samp
                self._procesar_flancos(raw[0], raw[1], t_pkt)
                self.pkt_counts.append(self.n_edges)
                if self.started and self.start_packet < len(self.packets):
                    self.capture_samples += n_samp
                if self.started and set_objetivo is None:
                    set_objetivo = self.n_want * self.n_ch + 6 * self.n_ch
            else:
                self.samples_in_packet = 0

            # fin normal del guardado
            if self.started and set_objetivo is not None:
                if self.capture_samples >= set_objetivo:
                    break
                if self.capture_samples >= self.n_want * self.n_ch + 8:
                    break

            if self.mostrar_contador and ahora - ultimo_print >= 0.2:
                ultimo_print = ahora
                if not self.started:
                    print(f"\r  Esperando '{self.guardado_evt}': "
                          f"t={ahora - t_cmd:6.1f} s  flancos={self.n_edges}   ",
                          end="", flush=True)
                else:
                    seg = self.capture_samples / self.n_ch / self.fs_ch
                    frac = min(1.0, seg / self.dur) if self.dur > 0 else 1.0
                    ancho = 24
                    bar = "#" * int(round(frac * ancho)) + "-" * (ancho - int(round(frac * ancho)))
                    print(f"\r  Grabando: {seg:6.2f} / {self.dur:5.2f} s  "
                          f"[{bar}] {frac * 100:5.1f}%  flancos={self.n_edges}   ",
                          end="", flush=True)

        # Cierre limpio (aunque no se haya completado --dur)
        if not self.mantener_aout:
            self.salidas[0].valor = 0.0
            self.salidas[1].valor = 0.0
            self.perfiles[0].append((time.monotonic(), 0.0))
            self.perfiles[1].append((time.monotonic(), 0.0))
            self._escribir_dac()
        try:
            self.dev.write(0x06, bytes([0x01]), timeout=1000)
        except usb.core.USBError:
            pass
        if self.started and self.mostrar_contador:
            seg = min(self.capture_samples / self.n_ch / self.fs_ch, self.dur)
            print(f"\r  Grabando: {seg:6.2f} / {self.dur:5.2f} s  "
                  f"[########################] 100.0%  OK")
        print()

    # -- resultados --------------------------------------------------------
    def datos(self):
        """Decodifica el tramo guardado y devuelve (t, series, metadatos)."""
        if not self.started:
            return None
        paquetes = self.packets[self.start_packet:]
        if not paquetes:
            return None
        raw = b"".join(p[4:] for _, p in paquetes)
        dec = decode_stream(raw, self.codes)
        n = min([len(a) for a in dec.values()] + [self.n_want])
        if n <= 0:
            return None
        t = np.arange(n, dtype=np.float64) / self.fs_ch

        code_to_name = {code: name for name, (code, _u) in CANALES.items()}
        series: dict[str, np.ndarray] = {}
        for code in self.codes:
            name = code_to_name[code]
            if code in dec:
                series[columna_canal(name)] = (
                    dec[code][:n].astype(np.float64) * escala_canal(name, self.rango)
                )

        # perfiles de salidas relativos al inicio del guardado
        aouts = {}
        for canal, key in ((0, "AOut1_V"), (1, "AOut2_V")):
            prof = self.perfiles[canal]
            if not prof:
                prof = [(self.t_zero, 0.0)]
            tiempos = np.array([t_abs - self.t_zero for t_abs, _ in prof])
            valores = np.array([v for _, v in prof])
            orden = np.argsort(tiempos)
            tiempos, valores = tiempos[orden], valores[orden]
            idx = np.searchsorted(tiempos, t, side="right") - 1
            idx = np.clip(idx, 0, len(valores) - 1)
            aouts[key] = valores[idx]

        # marcas SINC por muestra (conteo aceptado al inicio de cada paquete)
        counts = np.repeat(np.asarray(self.pkt_counts[self.start_packet:], dtype=np.int32),
                           30)
        sinc_flancos = counts[:n] if len(counts) >= n else np.pad(counts, (0, n - len(counts)))

        sinc_t = np.array([t_abs - self.t_zero for t_abs in self.edge_times
                           if 0.0 <= t_abs - self.t_zero <= self.dur + 1.0],
                          dtype=np.float64)
        return {
            "t": t,
            "series": series,
            "aout1": aouts["AOut1_V"],
            "aout2": aouts["AOut2_V"],
            "sinc_flancos": sinc_flancos,
            "sinc_t": sinc_t,
            "omitidos": list(self.omitidos),
            "eventos": list(self.eventos),
        }


# ---------------------------------------------------------------------------
# Analisis y salidas
# ---------------------------------------------------------------------------
def moving_rms(x: np.ndarray, w: int) -> np.ndarray:
    w = max(1, int(round(w)))
    k = np.ones(w) / w
    return np.sqrt(np.convolve(x * x, k, mode="same"))


def analizar_motor(t, i_env):
    valid = np.isfinite(t) & np.isfinite(i_env)
    if valid.sum() < 4:
        return None, None
    tv, iv = t[valid], i_env[valid]
    imax = float(np.max(iv))
    if imax <= 0:
        return None, None
    # sin pico claro de arranque (p.ej. regimen permanente) no inventar eventos
    p10 = float(np.percentile(iv, 10))
    if imax < 1.8 * max(p10, 0.01):
        return None, None
    idx = np.where(iv > 0.10 * imax)[0]
    if len(idx) < 2:
        return None, None
    t_start = float(tv[int(idx[0])])
    mask = tv > (t_start + 0.15)
    if mask.sum() > 10:
        tt, ii = tv[mask], iv[mask]
        di = np.abs(np.gradient(ii, tt))
        return t_start, float(tt[int(np.argmax(di))])
    return t_start, None


def guardar_salidas(res, meta, csv_path, plot_path, rango):
    for p in (csv_path, plot_path):
        Path(p).parent.mkdir(parents=True, exist_ok=True)

    t = res["t"]
    series = res["series"]
    aout1, aout2 = res["aout1"], res["aout2"]

    # CSV ------------------------------------------------------------------
    cols = [t] + [series[k] for k in series] + [aout1, aout2,
                                                res["sinc_flancos"].astype(np.float64)]
    header = ",".join(["tiempo_s"] + list(series.keys())
                      + ["AOut1_V", "AOut2_V", "SINC_flancos"])
    data = np.column_stack(cols)
    np.savetxt(csv_path, data, delimiter=",", header=header, comments="", fmt="%.6f")

    # PNG ------------------------------------------------------------------
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    n_ch = len(series)
    ncols = 2 if n_ch > 1 else 1
    nrows_ch = math.ceil(n_ch / ncols)
    fig = plt.figure(figsize=(13, 2.1 * nrows_ch + 3.2))
    gs = fig.add_gridspec(nrows_ch + 1, ncols, height_ratios=[1] * nrows_ch + [1.6])

    t_start = meta.get("t_start")
    t_trans = meta.get("t_trans")
    i_name = meta.get("canal_corriente")
    w_rms = max(3, int(round(meta["fs_ch"] / 60.0)))

    for k, (name, y) in enumerate(series.items()):
        r, c = divmod(k, ncols)
        ax = fig.add_subplot(gs[r, c])
        ax.plot(t, y, color="tab:blue", lw=0.7, alpha=0.75)
        base = name.rsplit("_", 1)[0]
        if CANALES.get(base, ("", ""))[1] == "A" or base.startswith("E"):
            ax.plot(t, moving_rms(y, w_rms), color="tab:red", lw=1.0,
                    label=f"RMS ({60:.0f} Hz)")
            ax.legend(loc="upper right", fontsize=7)
        if base == i_name and t_start is not None and np.isfinite(t_start):
            ax.axvline(t_start, color="green", ls="--", lw=0.9)
        if base == i_name and t_trans is not None and np.isfinite(t_trans):
            ax.axvline(t_trans, color="red", ls=":", lw=1.0)
        ax.set_title(name.replace("_", " "), fontsize=9)
        ax.set_ylabel(name.rsplit("_", 1)[1])
        ax.grid(True, alpha=0.3)
        ax.tick_params(labelsize=7)

    ax_out = fig.add_subplot(gs[nrows_ch, :])
    ax_out.step(t, aout1, where="post", color="tab:purple", lw=1.2, label="AOut1")
    ax_out.step(t, aout2, where="post", color="tab:green", lw=1.2, label="AOut2")
    for i, ts in enumerate(res["sinc_t"]):
        ax_out.axvline(ts, color="orange", ls="--", lw=0.8, alpha=0.7,
                       label="SINC" if i == 0 else None)
    ax_out.set_ylabel("Salidas [V]")
    ax_out.set_xlabel("Tiempo desde el inicio del guardado [s]")
    ax_out.grid(True, alpha=0.3)
    ax_out.legend(loc="best", fontsize=8)
    ax_out.set_title(f"Perfil de salidas y {len(res['sinc_t'])} flanco(s) SINC",
                     fontsize=9)

    fig.suptitle(
        f"LabVolt 9062-12 - {n_ch} canal(es), {meta['dur']:.2f} s, "
        f"fs={meta['fs_ch']:.1f} Hz/canal, rango={rango}",
        fontsize=11,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.98))
    fig.savefig(plot_path, dpi=120)
    plt.close(fig)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--canales", default="E1,I1",
                    help="lista separada por comas (E1..E3, I1..I3, T, N, "
                         "AI1..AI8/AUX1..AUX8) o 'all' (default E1,I1)")
    ap.add_argument("--dur", type=float, default=10.0,
                    help="duracion del guardado en segundos (default 10)")
    ap.add_argument("--fs", default="auto",
                    help="muestras/s por canal o 'auto' (default auto)")
    ap.add_argument("--range", choices=("bajo", "alto"), default="alto",
                    help="rango de entradas aisladas (default alto: +-400 V/+-12 A)")
    ap.add_argument("--guardado", default="inicio",
                    help="evento que inicia el guardado: 'inicio' o 'sincK' (default inicio)")
    ap.add_argument("--aout1", default="",
                    help="secuencia de SALIDA ANALOGICA 1, p.ej. "
                         "'sinc1: 0:0.0, 1.0:5.0'")
    ap.add_argument("--aout2", default="",
                    help="secuencia de SALIDA ANALOGICA 2 (misma sintaxis)")
    ap.add_argument("--mantener-aout", choices=("off", "on"), default="off",
                    help="no volver AOut1/AOut2 a 0 V al terminar (default off)")
    ap.add_argument("--sinc-debounce", type=float, default=150.0,
                    help="antirrebote de ENTRADA SINC. [TTL] en ms (default 150)")
    ap.add_argument("--espera", type=float, default=3.0,
                    help="cuenta atras antes de arrancar, en segundos (default 3)")
    ap.add_argument("--sin-recarga", action="store_true",
                    help="no recargar el firmware 8051 al iniciar")
    ap.add_argument("--sin-contador", action="store_true",
                    help="no mostrar barra/contador en vivo")
    ap.add_argument("--csv", default=str(DEFAULT_OUT_DIR / "transitorio.csv"))
    ap.add_argument("--plot", default=str(DEFAULT_OUT_DIR / "transitorio.png"))
    a = ap.parse_args()

    if a.dur <= 0:
        raise SystemExit("--dur debe ser > 0")
    try:
        canales = parse_canales(a.canales)
        guardado = parse_evento(a.guardado)
        aout1_def = parse_aout(a.aout1, "--aout1")
        aout2_def = parse_aout(a.aout2, "--aout2")
        n_ch = len(canales)
        div, fs_total, fs_ch, nota = compute_timing(a.fs, n_ch)
    except ValueError as e:
        raise SystemExit(str(e))

    codes = [CANALES[c][0] for c in canales]
    rcap2 = (65536 - 2 * n_ch * div) & 0xFFFF
    print(f"Canales ({n_ch}): {', '.join(canales)}")
    print(f"Configuracion: RCAP2=0x{rcap2:04X}  div={div}  "
          f"fs_canal={fs_ch:.1f} Hz  fs_total={fs_total:.0f} Hz")
    print(f"Captura continua: {a.dur:.2f} s -> "
          f"{int(round(a.dur * fs_ch))} muestras/canal")
    print(f"Guardado: {guardado}   antirrebote SINC: {a.sinc_debounce:.0f} ms")
    if nota:
        print(f"NOTA: {nota}")
    if aout1_def or aout2_def:
        for nombre, d in (("AOut1", aout1_def), ("AOut2", aout2_def)):
            for ev, pasos in d.items():
                txt = ", ".join(f"{t:g}s:{v:+g}V" for t, v in pasos)
                print(f"  {nombre} <- {ev}: {txt}")
    if guardado.startswith("sinc"):
        print(f"  El guardado espera '{guardado}'; puedes pulsar ENTRADA SINC. [TTL].")
    if fs_ch < 500:
        print("AVISO: fs_canal < 500 Hz; forma de onda con pocas muestras por ciclo.")

    if not a.sin_recarga:
        print("Recargando firmware 8051 para partir de estado limpio...")
        reload_firmware()
    dev = find_device()
    open_interface(dev)

    if a.espera > 0:
        print("Preparando inicio:")
        for k in range(int(a.espera), 0, -1):
            print(f"  {k}...", end=" ", flush=True)
            time.sleep(1)
        print()

    cap = Captura(
        dev=dev, codes=codes, div=div, rango=a.range, fs_ch=fs_ch,
        dur=a.dur, guardado=guardado,
        aout_defs=[aout1_def, aout2_def],
        sinc_debounce_ms=a.sinc_debounce,
        mostrar_contador=not a.sin_contador,
        mantener_aout=(a.mantener_aout == "on"),
    )

    try:
        cap.ejecutar()
    except KeyboardInterrupt:
        print("\n  Interrumpido por el usuario; cerrando y guardando lo capturado...")
        if not cap.mantener_aout:
            cap.salidas[0].valor = 0.0
            cap.salidas[1].valor = 0.0
            cap.perfiles[0].append((time.monotonic(), 0.0))
            cap.perfiles[1].append((time.monotonic(), 0.0))
        try:
            cap.dev.write(0x04, build_block(codes, div, a.range,
                                            dac1=0.0, dac2=0.0,
                                            update_dac=True), timeout=1000)
            cap.dev.write(0x06, bytes([0x01]), timeout=1000)
        except usb.core.USBError:
            pass

    if cap.err:
        print(f"AVISO: {cap.err}")
    if not cap.started:
        print(f"No llego el evento de guardado '{guardado}': no se generan archivos.")
        return 0

    res = cap.datos()
    if res is None:
        print("No se capturaron muestras utiles.")
        return 1

    t = res["t"]
    series = res["series"]
    if len(t) < cap.n_want:
        print(f"AVISO: se esperaban {cap.n_want} muestras/canal y se "
              f"obtuvieron {len(t)} (posible perdida de paquetes USB).")

    # Analisis del transitorio de motor si hay un canal de corriente
    canal_i = next((k for k in series if k.endswith("_A")), None)
    t_start = t_trans = None
    if canal_i is not None:
        i_env = moving_rms(series[canal_i], fs_ch / 60.0)
        t_start, t_trans = analizar_motor(t, i_env)
        if float(np.sqrt(np.nanmean(series[canal_i] ** 2))) < 0.05:
            t_start = t_trans = None

    print("\n--- Resumen del registro ---")
    print(f"  muestras/canal   = {len(t)}")
    print(f"  duracion real    = {len(t) / fs_ch:.3f} s")
    print(f"  fs efectiva      = {fs_ch:.1f} Hz/canal")
    for name, y in series.items():
        rms = float(np.sqrt(np.nanmean(y ** 2)))
        print(f"  {name:8s}: media={np.nanmean(y):+9.4f}  rms={rms:9.4f}  "
              f"min={np.nanmin(y):+9.3f}  max={np.nanmax(y):+9.3f}")
    if t_start is not None:
        print(f"  t_arranque       = {t_start:.3f} s")
    if t_trans is not None:
        print(f"  t_conmutacion    = {t_trans:.3f} s (candidato)")
    print(f"  flancos SINC     = {len(res['sinc_t'])}")
    if res["omitidos"]:
        print("  strings omitidos:")
        for m in res["omitidos"]:
            print(f"    - {m}")

    meta = dict(
        fs_ch=fs_ch, fs_total=fs_total, div=div, rango=a.range,
        dur=a.dur, n_muestras=len(t), canales_txt=",".join(canales),
        guardado=guardado, sinc_debounce_ms=a.sinc_debounce,
        aout1_txt=a.aout1, aout2_txt=a.aout2,
        mantener_aout=a.mantener_aout,
        t_start=(np.nan if t_start is None else t_start),
        t_trans=(np.nan if t_trans is None else t_trans),
        canal_corriente=(canal_i or ""),
        eventos_json=json.dumps(res["eventos"]),
    )
    guardar_salidas(res, meta, a.csv, a.plot, a.range)
    print(f"  csv:     {a.csv}")
    print(f"  grafico: {a.plot}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
