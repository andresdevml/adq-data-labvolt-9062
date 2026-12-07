#!/usr/bin/env python3
"""Compatibilidad: el script principal ahora se llama `adq_data.py`.

Este modulo reexporta todas las funciones, tablas y clases de `adq_data.py`
para no romper importaciones ni scripts antiguos (`probar_banco.py`,
`test_medir_transitorio.py`, `medir_e1_i1.py`). El ejecutable recomendado es
`./adq_data.py`.
"""
from __future__ import annotations

from adq_data import *  # noqa: F401,F403
from adq_data import main  # noqa: F401

if __name__ == "__main__":
    raise SystemExit(main())
