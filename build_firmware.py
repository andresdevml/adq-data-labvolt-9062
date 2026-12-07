#!/usr/bin/env python3
"""Genera `firmware_9062.hex` (parcheado) a partir de `firmware_9062_base.hex`.

Cadena de compilacion (sdcc):
    sdas8051 -plosgff firmware_stream.asm   -> firmware_stream.rel
    sdld -i -b CODE=0x0C50 firmware_stream.rel -> firmware_stream.ihx

Luego se fusiona el bloque ensamblado sobre la imagen de fabrica y se aplican
los seis hooks descritos en `firmware_stream.asm`.

Uso:
    ./build_firmware.py            # ensambla, parchea y escribe el HEX
    ./build_firmware.py --check    # solo verifica que el HEX este actualizado
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
BASE_HEX = BASE_DIR / "firmware_9062_base.hex"
ASM = BASE_DIR / "firmware_stream.asm"
OUT_HEX = BASE_DIR / "firmware_9062.hex"

CODE_ORG = 0x0C50  # direccion de enlace del bloque nuevo

# (direccion, bytes originales esperados, destino del hook, tipo)
#   tipo 'jmp' -> 0x02 lo hi     ; tipo 'call' -> 0x12 lo hi
HOOKS = [
    (0x0745, bytes([0x90, 0x7F, 0xE3]), "nstart", "jmp"),
    (0x0871, bytes([0xC0, 0xE0, 0xC0]), "isr", "jmp"),
    (0x0517, bytes([0x12, 0x0B, 0x08]), "service", "call"),
    (0x0B1F, bytes([0x12, 0x09, 0xA9]), "ntail", "call"),
    (0x0AB6, bytes([0x75, 0x23, 0x00]), "stopclr", "call"),
    (0x051D, bytes([0x90, 0x7C, 0xC0]), "outblk", "jmp"),
]


def parse_ihex(path: Path) -> dict[int, int]:
    mem: dict[int, int] = {}
    base = 0
    for line in path.read_text().splitlines():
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


def to_image(mem: dict[int, int], size: int = 0x2000) -> bytearray:
    img = bytearray(size)
    for a, b in mem.items():
        img[a] = b
    return img


def write_ihex(img: bytearray, path: Path, upto: int) -> None:
    lines = []
    for a in range(0, upto, 16):
        chunk = bytes(img[a:a + 16])
        rec = bytes([len(chunk), (a >> 8) & 0xFF, a & 0xFF, 0x00]) + chunk
        checksum = (-sum(rec)) & 0xFF
        lines.append(":" + rec.hex().upper() + f"{checksum:02X}")
    lines.append(":00000001FF")
    path.write_text("\n".join(lines) + "\n")


def symbols_from_sym(path: Path) -> dict[str, int]:
    """Lee la tabla del .sym de sdas: 'nombre  00C50 R  | ...' (AREAS relativas)."""
    out: dict[str, int] = {}
    for line in path.read_text().splitlines():
        for name, value, kind in re.findall(r"([A-Za-z_][\w.]*)\s+([0-9A-F]{6})\s+([A-Z])\b", line):
            out[name] = int(value, 16)
    return out


def assemble(workdir: Path) -> tuple[dict[int, int], dict[str, int]]:
    """Ensambla y enlaza el parche; devuelve (bytes absolutos, simbolos)."""
    asm_copy = workdir / ASM.name
    shutil.copy(ASM, asm_copy)
    r = subprocess.run(
        ["sdas8051", "-plosgff", ASM.name], cwd=workdir,
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise SystemExit(f"sdas8051 fallo:\n{r.stdout}\n{r.stderr}")
    r = subprocess.run(
        ["sdld", "-i", f"-b", f"CODE=0x{CODE_ORG:04X}", ASM.stem + ".rel"],
        cwd=workdir, capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise SystemExit(f"sdld fallo:\n{r.stdout}\n{r.stderr}")
    ihx = workdir / (ASM.stem + ".ihx")
    block = parse_ihex(ihx)
    syms = symbols_from_sym(workdir / (ASM.stem + ".sym"))
    return block, syms


def build() -> bytearray:
    base = to_image(parse_ihex(BASE_HEX))
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        block, syms = assemble(Path(tmp))

    for name in ("isr", "nstart", "service", "ntail", "stopclr", "outblk"):
        if name not in syms:
            raise SystemExit(f"simbolo '{name}' no encontrado en el listado")

    img = bytearray(base)
    for a, b in block.items():
        img[a] = b
    code_end = max(block)

    for addr, expected, symbol, kind in HOOKS:
        if bytes(img[addr:addr + 3]) != expected:
            raise SystemExit(
                f"hook 0x{addr:04X}: se esperaba {expected.hex()} y hay "
                f"{bytes(img[addr:addr+3]).hex()}"
            )
        target = CODE_ORG + syms[symbol]
        op = 0x02 if kind == "jmp" else 0x12
        img[addr:addr + 3] = bytes([op, (target >> 8) & 0xFF, target & 0xFF])

    # fin del contenido real (ultimo byte distinto de cero del parche)
    last = max(CODE_ORG, max(i for i, b in enumerate(img) if b) + 1)
    write_ihex(img, OUT_HEX, (last + 15) // 16 * 16)
    print(f"parche ensamblado en 0x{CODE_ORG:04X}..0x{code_end:04X}")
    for addr, _, symbol, kind in HOOKS:
        print(f"  hook 0x{addr:04X} -> {symbol} (0x{CODE_ORG + syms[symbol]:04X})")
    print(f"escrito {OUT_HEX.name} ({last} bytes de imagen)")
    return img


def main() -> int:
    if "--check" in sys.argv:
        if not OUT_HEX.is_file():
            print("ERROR: falta firmware_9062.hex; ejecuta build_firmware.py")
            return 1
        current = OUT_HEX.read_bytes()
        old = OUT_HEX.read_bytes()
        build()
        ok = OUT_HEX.read_bytes() == old
        print("firmware_9062.hex", "OK" if ok else "DESACTUALIZADO")
        return 0 if ok else 1
    build()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
