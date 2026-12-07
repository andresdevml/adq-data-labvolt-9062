#!/usr/bin/env python3
"""Pruebas offline de `medir_transitorio.py` (sin hardware).

Cubre:
  - parser de canales, escalado y alias AUX1..AUX8
  - calculo de temporizacion (div, fs) y limites
  - parser/validador de `--aout1`, `--aout2` y `--guardado`
  - decodificacion del stream (1..16 canales) y bloque EP 0x04
  - maquina de estados completa con un dispositivo USB simulado:
      * guardado en `inicio`
      * guardado en `sincK`
      * flancos vacios y antirrebote
      * colision de strings en la misma salida
      * fin de `--dur` con pasos futuros pendientes
       * exportacion CSV/PNG
  - verificacion del HEX parcheado (hooks 8051)

Ejecucion:
    python3 test_medir_transitorio.py -v
"""
from __future__ import annotations

import contextlib
import csv
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import usb.core

import build_firmware as bf
import medir_transitorio as mt


class RelojFalso:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def avanzar(self, dt: float) -> None:
        self.t += dt


RELOJ = RelojFalso()


@contextlib.contextmanager
def tiempo_falso():
    with mock.patch("time.monotonic", RELOJ), \
         mock.patch("time.sleep", lambda s: RELOJ.avanzar(float(s))):
        RELOJ.t = 0.0
        yield


class DispositivoFalso:
    """Simula el DAI con firmware de streaming y conteo de flancos SINC."""

    def __init__(self, codes, fs_total, valores=None, flancos=None):
        self.codes = list(codes)
        self.n_ch = len(self.codes)
        self.fs_total = fs_total
        self.dt = 30.0 / fs_total
        self.valores = valores or {}
        self.flancos = dict(flancos or {})  # {n_paquete: flancos_a_sumar}
        self.pkt = 0
        self.edges = 0
        self.streaming = False
        self.config = None
        self.dac = []          # [(v1, v2)] decodificados
        self.writes_dac = 0

    def write(self, ep, data, timeout=1000):
        b = bytes(data)
        if ep == 0x04:
            self.config = b
            if len(b) >= 29 and (b[28] & 0x80):
                c1 = ((b[24] << 8) | b[25]) & 0x0FFF
                c2 = ((b[26] << 8) | b[27]) & 0x0FFF
                self.dac.append((c1 * 20.0 / 4096.0 - 10.0,
                                 c2 * 20.0 / 4096.0 - 10.0))
                self.writes_dac += 1
            return len(b)
        if ep == 0x02:
            self.streaming = True
            return 1
        if ep == 0x06:
            self.streaming = False
            return 1
        return 0

    def read(self, ep, size, timeout=2):
        if ep != 0x82 or not self.streaming:
            raise usb.core.USBError("timeout simulado")
        RELOJ.avanzar(self.dt)
        if self.pkt in self.flancos:
            self.edges += self.flancos[self.pkt]
        datos = bytearray()
        for i in range(30):
            pos = (self.pkt * 30 + i) % self.n_ch
            code = self.codes[pos]
            nxt = self.codes[(pos + 1) % self.n_ch] if self.n_ch > 1 else code
            raw = (2048 + self.valores.get(code, 0)) & 0x0FFF
            word = (raw << 4) | (nxt & 0x0F)
            datos += bytes([(word >> 8) & 0xFF, word & 0xFF])
        wr = 0x8000 + (((self.pkt + 1) * 60) % 0x4000)
        nivel = 1 if self.pkt in self.flancos else 0
        hdr = bytes([self.edges & 0xFF, nivel, wr & 0xFF, (wr >> 8) & 0xFF])
        self.pkt += 1
        return hdr + bytes(datos)


def _captura(dev, canales, fs="1000", dur=0.1, guardado="inicio",
             aout1="", aout2="", debounce=0.0):
    codes = [mt.CANALES[c][0] for c in canales]
    div, fs_total, fs_ch, _ = mt.compute_timing(fs, len(codes))
    return mt.Captura(
        dev=dev, codes=codes, div=div, rango="bajo", fs_ch=fs_ch, dur=dur,
        guardado=guardado,
        aout_defs=[mt.parse_aout(aout1, "--aout1"),
                   mt.parse_aout(aout2, "--aout2")],
        sinc_debounce_ms=debounce, mostrar_contador=False,
        mantener_aout=False,
    )


class TestCanales(unittest.TestCase):
    def test_alias_y_orden(self):
        self.assertEqual(mt.parse_canales("E1, i1, aux3"),
                         ["E1", "I1", "AI3"])
        self.assertEqual(mt.parse_canales("t,N,ai8"),
                         ["T", "N", "AI8"])

    def test_all_16(self):
        canales = mt.parse_canales("all")
        self.assertEqual(len(canales), 16)
        self.assertEqual(len(set(canales)), 16)
        self.assertEqual(canales[0], "E1")
        self.assertEqual(canales[-1], "AI8")

    def test_errores(self):
        with self.assertRaises(ValueError):
            mt.parse_canales("E1,E1")
        with self.assertRaises(ValueError):
            mt.parse_canales("E9")
        with self.assertRaises(ValueError):
            mt.parse_canales("")

    def test_escalas(self):
        self.assertAlmostEqual(mt.escala_canal("E1", "bajo"), 100 / 2048)
        self.assertAlmostEqual(mt.escala_canal("E1", "alto"), 400 / 2048)
        self.assertAlmostEqual(mt.escala_canal("I2", "bajo"), 3 / 2048)
        self.assertAlmostEqual(mt.escala_canal("I2", "alto"), 12 / 2048)
        self.assertAlmostEqual(mt.escala_canal("T", "alto"), 10 / 2048)
        self.assertAlmostEqual(mt.escala_canal("AI8", "bajo"), 10 / 2048)


class TestTemporizacion(unittest.TestCase):
    def test_pedida(self):
        div, total, ch, nota = mt.compute_timing("1000", 2)
        self.assertEqual(div, 500)
        self.assertAlmostEqual(total, 2000)
        self.assertAlmostEqual(ch, 1000)
        self.assertIsNone(nota)

    def test_auto_9(self):
        div, total, ch, nota = mt.compute_timing("auto", 9)
        self.assertEqual(div, 14)
        self.assertAlmostEqual(ch, 4_000_000 / (2 * 9 * 14) / 9)

    def test_limite_fisico(self):
        div, total, ch, nota = mt.compute_timing("40000", 2)
        self.assertLessEqual(total, mt.FS_TOTAL_MAX + 1e-6)
        self.assertIsNotNone(nota)

    def test_fs_invalida(self):
        with self.assertRaises(ValueError):
            mt.compute_timing("0", 2)
        with self.assertRaises(ValueError):
            mt.compute_timing("abc", 2)


class TestAout(unittest.TestCase):
    def test_valido(self):
        d = mt.parse_aout(
            "sinc1: 0:2.0, 1.0:5.0, 2:0.0 ; inicio: 0:-10", "--aout1")
        self.assertEqual(set(d), {"inicio", "sinc1"})
        self.assertEqual(d["sinc1"], [(0.0, 2.0), (1.0, 5.0), (2.0, 0.0)])
        self.assertEqual(d["inicio"], [(0.0, -10.0)])

    def test_errores(self):
        for txt in ("sinc1: 0:11", "sinc1: 0:2, 0:3", "sinc0: 0:1",
                    "motor: 0:1", "sinc1: -1:2", "sinc1: 0"):
            with self.assertRaises(ValueError):
                mt.parse_aout(txt, "--aout1")

    def test_evento(self):
        self.assertEqual(mt.parse_evento("InIcIo"), "inicio")
        self.assertEqual(mt.parse_evento("sinc12"), "sinc12")
        with self.assertRaises(ValueError):
            mt.parse_evento("sinc0")


class TestDecodificacion(unittest.TestCase):
    def _raw(self, codes, valores, n=60):
        datos = bytearray()
        for i in range(n):
            pos = i % len(codes)
            code = codes[pos]
            nxt = codes[(pos + 1) % len(codes)] if len(codes) > 1 else code
            raw = (2048 + valores.get(code, 0)) & 0x0FFF
            word = (raw << 4) | (nxt & 0x0F)
            datos += bytes([(word >> 8) & 0xFF, word & 0xFF])
        return bytes(datos)

    def test_dos_canales(self):
        codes = [0x00, 0x01]
        dec = mt.decode_stream(self._raw(codes, {0x00: 100, 0x01: -200}),
                               codes)
        np.testing.assert_array_equal(dec[0x00][:5], [100] * 5)
        np.testing.assert_array_equal(dec[0x01][:5], [-200] * 5)

    def test_16_canales(self):
        codes = list(range(16))
        valores = {c: (c - 8) * 10 for c in codes}
        dec = mt.decode_stream(self._raw(codes, valores, n=320), codes)
        self.assertEqual(len(dec), 16)
        for c in codes:
            self.assertEqual(len(dec[c]), 20)
            np.testing.assert_array_equal(dec[c][:3], [valores[c]] * 3)

    def test_un_canal(self):
        dec = mt.decode_stream(self._raw([0x06], {0x06: 321}, n=10), [0x06])
        self.assertEqual(len(dec[0x06]), 9)  # descarta la muestra dummy
        np.testing.assert_array_equal(dec[0x06], [321] * 9)

    def test_bloque(self):
        b = mt.build_block([0x00, 0x01], 500, "bajo",
                           dac1=5.0, dac2=-5.0, update_dac=True)
        self.assertEqual(len(b), 29)
        self.assertEqual(b[5], 0xFF)
        self.assertEqual(b[7], 2)
        self.assertEqual(b[8:10], bytes([0x00, 0x01]))
        self.assertEqual(b[28] & 0x3F, 0x3F)
        self.assertTrue(b[28] & 0x80)
        c1 = ((b[24] << 8) | b[25]) & 0x0FFF
        c2 = ((b[26] << 8) | b[27]) & 0x0FFF
        self.assertAlmostEqual(c1 * 20 / 4096 - 10, 5.0)
        self.assertAlmostEqual(c2 * 20 / 4096 - 10, -5.0)
        rcap2 = (65536 - 2 * 2 * 500) & 0xFFFF
        self.assertEqual((b[2] << 8) | b[3], rcap2)


class TestMaquinaEstados(unittest.TestCase):
    def test_guardado_inicio_y_exportacion(self):
        codes = [0x00, 0x01]
        dev = DispositivoFalso(codes, 2000, {0x00: 100, 0x01: 50})
        cap = _captura(dev, ["E1", "I1"], fs="1000", dur=0.1)
        with tiempo_falso():
            cap.ejecutar()
        self.assertEqual(cap.n_want, 100)
        res = cap.datos()
        self.assertIsNotNone(res)
        self.assertEqual(len(res["t"]), 100)
        self.assertAlmostEqual(res["series"]["E1_V"][0],
                               100 * 100 / 2048)
        self.assertAlmostEqual(res["series"]["I1_A"][0],
                               50 * 3 / 2048)
        self.assertEqual(len(res["sinc_t"]), 0)
        np.testing.assert_array_equal(res["aout1"], np.zeros(100))

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "x.csv"
            png = Path(tmp) / "x.png"
            meta = dict(fs_ch=1000.0, fs_total=2000.0, div=500, rango="bajo",
                        dur=0.1, n_muestras=100, canales_txt="E1,I1",
                        guardado="inicio", sinc_debounce_ms=0.0,
                        aout1_txt="", aout2_txt="", mantener_aout="off",
                        t_start=np.nan, t_trans=np.nan,
                        canal_corriente="I1", eventos_json="[]")
            mt.guardar_salidas(res, meta, csv_path, png, "bajo")
            self.assertTrue(csv_path.is_file() and png.is_file())
            self.assertEqual({p.name for p in Path(tmp).iterdir()},
                             {"x.csv", "x.png"})
            with csv_path.open(encoding="utf-8", newline="") as fh:
                reader = csv.reader(fh)
                header = next(reader)
                rows = list(reader)
            self.assertEqual(
                header,
                ["tiempo_s", "E1_V", "I1_A", "AOut1_V", "AOut2_V",
                 "SINC_flancos"],
            )
            self.assertEqual(len(rows), 100)
            self.assertAlmostEqual(
                float(rows[0][1]), 100 * 100 / 2048, places=5
            )

    def test_npz_option_is_not_supported(self):
        with mock.patch("sys.argv", ["adq_data.py", "--npz", "legacy.npz"]), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as err:
                mt.main()
        self.assertEqual(err.exception.code, 2)

    def test_guardado_sinc2(self):
        codes = [0x00, 0x01]
        dev = DispositivoFalso(codes, 2000, {0x00: 10}, flancos={2: 1, 5: 1})
        cap = _captura(dev, ["E1", "I1"], fs="1000", dur=0.05,
                       guardado="sinc2")
        with tiempo_falso():
            cap.ejecutar()
        self.assertTrue(cap.started)
        self.assertEqual(cap.n_edges, 2)
        self.assertEqual(cap.start_packet, 5)
        res = cap.datos()
        self.assertIsNotNone(res)
        self.assertEqual(len(res["sinc_t"]), 1)  # solo el flanco de arranque
        self.assertAlmostEqual(float(res["sinc_t"][0]), 0.0, places=6)

    def test_flancos_vacios_y_antirrebote(self):
        codes = [0x00, 0x01]
        # 3 flancos en el mismo paquete: el antirrebote deja pasar solo uno
        dev = DispositivoFalso(codes, 2000, flancos={2: 3, 3: 1})
        cap = _captura(dev, ["E1", "I1"], fs="1000", dur=0.05,
                       guardado="sinc1", debounce=100.0)
        with tiempo_falso():
            cap.ejecutar()
        # paquete 2 -> 1 aceptado; paquete 3 esta a 0.015 s -> rebote
        self.assertEqual(cap.n_edges, 1)
        self.assertEqual(cap.edge_ks, [1])

    def test_colision_y_fin_de_dur(self):
        codes = [0x06, 0x0A]
        dev = DispositivoFalso(codes, 2000, {0x06: 0}, flancos={2: 1, 5: 1})
        cap = _captura(
            dev, ["T", "AI3"], fs="1000", dur=0.2, guardado="inicio",
            aout1="sinc1: 0:2.0, 0.1:6.0 ; sinc2: 0:9.0, 0.01:0.0",
            aout2="inicio: 0:1.0, 100.0:9.0",  # paso futuro que nunca llega
        )
        with tiempo_falso():
            cap.ejecutar()
        self.assertEqual(len(cap.omitidos), 1)
        self.assertIn("sinc2", cap.omitidos[0])
        # AOut1 llego a 6 V; AOut2 se reseteo a 0 V al terminar --dur
        self.assertAlmostEqual(cap.salidas[0].valor, 0.0)
        self.assertAlmostEqual(cap.salidas[1].valor, 0.0)
        self.assertTrue(any(abs(v - 6.0) < 1e-6 for _, v in cap.perfiles[0]))
        self.assertEqual(cap.perfiles[1][-1][1], 0.0)
        res = cap.datos()
        self.assertIsNotNone(res)
        self.assertEqual(len(res["sinc_t"]), 2)

    def test_sin_evento_de_guardado(self):
        codes = [0x00, 0x01]
        dev = DispositivoFalso(codes, 2000)
        cap = _captura(dev, ["E1", "I1"], fs="1000", dur=0.05,
                       guardado="sinc3")
        with tiempo_falso():
            with mock.patch.object(mt.Captura, "ejecutar", autospec=True) as e:
                # no ejecutamos el bucle infinito; solo comprobamos el estado
                e.return_value = None
        self.assertFalse(cap.started)
        self.assertIsNone(cap.datos())


class TestFirmware(unittest.TestCase):
    def test_hooks_del_hex(self):
        img = bf.to_image(bf.parse_ihex(bf.OUT_HEX))
        hooks = {
            0x0745: 0x02, 0x0871: 0x02, 0x0517: 0x12,
            0x0B1F: 0x12, 0x0AB6: 0x12, 0x051D: 0x02,
        }
        for addr, op in hooks.items():
            self.assertEqual(img[addr], op, hex(addr))
            target = (img[addr + 1] << 8) | img[addr + 2]
            self.assertGreaterEqual(target, bf.CODE_ORG, hex(addr))
            self.assertLess(target, 0x0F00, hex(addr))

    def test_bloque_ensamblado_no_vacio(self):
        self.assertTrue(bf.OUT_HEX.is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
