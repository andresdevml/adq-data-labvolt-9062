#!/usr/bin/env python3
"""Carga firmware 8051 en el EZ-USB (LabVolt 9062-12, 0bad:0000).

Protocolo (bootloader EZ-USB AN21xx):
  - WRITE RAM: 0x40, bRequest=0xA0, wValue=direccion, data<=64 bytes
  - CPUCS:     0x40, bRequest=0xA0, wValue=0x7F92, data=0x01 (reset) / 0x00 (run)

Escribe SOLO los bytes definidos del HEX/BIN (respeta huecos).
Uso: load_firmware.py firmware.hex [--no-verify] [--raw-holes]
"""
import sys
import time
import usb.core

VID = 0x0BAD
PID = 0x0000
CPUCS = 0x7F92


def parse_ihex(path):
    mem = {}
    base = 0
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line.startswith(":"):
                continue
            raw = bytes.fromhex(line[1:])
            count, addr, rtype = raw[0], (raw[1] << 8) | raw[2], raw[3]
            data = raw[4:4 + count]
            if rtype == 0x00:
                for i, b in enumerate(data):
                    mem[base + addr + i] = b
            elif rtype == 0x01:
                break
            elif rtype == 0x02:
                base = ((data[0] << 8) | data[1]) << 4
            elif rtype == 0x04:
                base = ((data[0] << 8) | data[1]) << 16
    return mem


def load_bin(path):
    return {i: b for i, b in enumerate(open(path, "rb").read())}


def runs_of(mem):
    """Agrupa direcciones contiguas en 'bytes'."""
    addrs = sorted(mem)
    runs = []
    cur = bytearray()
    prev = None
    for a in addrs:
        if prev is not None and a != prev + 1:
            runs.append((prev + 1 - len(cur), bytes(cur)))
            cur = bytearray()
        cur.append(mem[a])
        prev = a
    if cur:
        runs.append((prev + 1 - len(cur), bytes(cur)))
    return runs


def find_dev(pid=None):
    if pid is not None:
        return usb.core.find(idVendor=VID, idProduct=pid)
    d = usb.core.find(idVendor=VID, idProduct=0x0001)
    if d is None:
        d = usb.core.find(idVendor=VID, idProduct=0x0000)
    return d


def wr(dev, addr, data):
    return dev.ctrl_transfer(0x40, 0xA0, addr, 0, bytes(data), timeout=500)


def rd(dev, addr, n):
    return bytes(dev.ctrl_transfer(0xC0, 0xA0, addr, 0, n, timeout=500))


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    path = sys.argv[1]
    verify = "--no-verify" not in sys.argv

    mem = parse_ihex(path) if path.lower().endswith((".hex", ".ihx")) else load_bin(path)
    if not mem:
        print("ERROR: firmware vacio")
        return 1
    runs = runs_of(mem)
    print(f"firmware: {len(mem)} bytes en {len(runs)} bloque(s)")

    dev = find_dev()
    if dev is None:
        print("ERROR: dispositivo 0bad:0000 no encontrado")
        return 1
    print(f"dispositivo: bus {dev.bus} addr {dev.address}")

    wr(dev, CPUCS, b"\x01")
    print("CPUCS=0x01 (8051 en reset)")

    for start, blob in runs:
        off = 0
        while off < len(blob):
            chunk = blob[off:off + 64]
            wr(dev, start + off, chunk)
            off += len(chunk)
    print(f"cargados {len(mem)} bytes")

    if verify:
        bad = 0
        for start, blob in runs:
            off = 0
            while off < len(blob):
                chunk = blob[off:off + 64]
                got = rd(dev, start + off, len(chunk))
                if got != chunk:
                    bad += 1
                    if bad <= 3:
                        print(f"  verify 0x{start+off:04x}: esperado {chunk[:8].hex()} got {got[:8].hex()}")
                off += len(chunk)
        print("verificacion:", "OK" if bad == 0 else f"{bad} bloques distintos")

    wr(dev, CPUCS, b"\x00")
    print("CPUCS=0x00 -> 8051 ejecutando firmware")

    print("esperando re-enumeracion...")
    time.sleep(2)
    for _ in range(5):
        found = [d for d in usb.core.find(find_all=True, idVendor=VID)]
        pids = [f"0x{d.idProduct:04x}" for d in found]
        print("  VID 0BAD pids:", pids)
        if any(d.idProduct == 0x0001 for d in found):
            print("  * firmware activo (PID 0001) *")
            break
        time.sleep(1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
