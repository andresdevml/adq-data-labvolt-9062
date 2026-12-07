# adq_data — Adquisición USB del LabVolt 9062-12 (DAI) en Linux

CLI en Python para adquirir por USB las 16 entradas analógicas del módulo DAI LabVolt 9062-12
(`E1..E3`, `I1..I3`, `T`, `N`, `AI1..AI8`), con muestreo continuo, disparo del guardado por la
entrada `ENTRADA SINC. [TTL]` y control de las salidas `AOut1`/`AOut2`. Exporta `.csv` y una vista
previa `.png`.

## Requisitos

- Linux (probado en Debian/Ubuntu), Python 3.10+.
- Módulo DAI 9062-12 alimentado con 24 V AC y conectado por USB.
- Permisos USB: regla udev para el `VID 0bad` del EZ-USB.

```bash
# /etc/udev/rules.d/99-labvolt-9062.rules
SUBSYSTEM=="usb", ATTRS{idVendor}=="0bad", MODE="0664", GROUP="plugdev"
```

```bash
sudo usermod -aG plugdev "$USER"      # cerrar y abrir sesión después
sudo udevadm control --reload-rules && sudo udevadm trigger
```

## Instalación

```bash
git clone git@github.com:andresdevml/adq-data-labvolt-9062.git
cd adq-data-labvolt-9062
python3 -m venv .venv
source .venv/bin/activate
pip install numpy pyusb matplotlib
```

El firmware del 8051 se recarga automáticamente en cada arranque (el DAI lo pierde al cortar la
alimentación). Usa `--sin-recarga` solo si ya está cargado.

## Uso rápido

```bash
# 2 canales, 5 s a 1 kHz por canal, rango de ±100 V / ±3 A
./adq_data.py --canales E1,I1 --dur 5 --fs 1000 --range bajo
```

Las salidas quedan en `salidas/transitorio.csv` y `salidas/transitorio.png`.

| Opción | Predeterminado | Función |
|---|---|---|
| `--canales` | `E1,I1` | Lista separada por comas o `all` (16 canales). |
| `--dur` | `10` | Segundos guardados en el `.csv`. |
| `--fs` | `auto` | Hz por canal, o `auto` (~15.6 kHz repartidos). |
| `--range` | `alto` | `bajo` (±100 V / ±3 A) o `alto` (±400 V / ±12 A). |
| `--guardado` | `inicio` | `inicio` o `sincK`: instante en que empieza el registro. |
| `--aout1`, `--aout2` | — | Secuencias `evento: t:V, t:V; ...` para cada salida. |
| `--mantener-aout` | `off` | `on` conserva la tensión al terminar. |
| `--sinc-debounce` | `150` | Antirrebote de la entrada SINC en ms. |
| `--espera` | `3` | Cuenta regresiva previa a la captura. |
| `--csv`, `--plot` | `salidas/transitorio.*` | Rutas de salida. |

## Disparo por SINC y salidas analógicas

`ENTRADA SINC. [TTL]` numera los flancos `0 → 5 V` como `sinc1`, `sinc2`, ... Cada salida admite
bloques por evento, con tiempos relativos al evento:

```bash
# El CSV arranca en el tercer flanco; AOut1 responde a sinc1 y sinc2;
# AOut2 genera tres pulsos TTL (0.2, 0.7 y 1.2 s) para cablear a ENTRADA SINC.
./adq_data.py --canales T,AI3,E1,I1 --dur 1.5 --guardado sinc3 \
  --aout1 "sinc1: 0:2.0; sinc2: 0:3.0; sinc3: 0:4.0, 0.7:-2.0" \
  --aout2 "inicio: 0:0, 0.2:5, 0.35:0, 0.7:5, 0.85:0, 1.2:5, 1.35:0"
```

Si un evento llega mientras la salida aún ejecuta un string anterior, ese bloque se omite.

## Archivos de salida

- `.csv`: `tiempo_s`, una columna por canal seleccionado (`E1_V`, `I1_A`, ...), `AOut1_V`,
  `AOut2_V` y `SINC_flancos`.
- `.png`: vista rápida con formas de onda, RMS móvil y marcas SINC.

## Pruebas

```bash
python3 test_medir_transitorio.py   # offline, sin hardware
./testear_todo.sh                   # offline + banco real (requiere cableado AOut1->T/AI3, AOut2->SINC)
```

## Documentación

- [Manual de usuario](docs/MANUAL_USUARIO_ADQ_DATA.pdf) ([fuente Markdown](docs/MANUAL_USUARIO_ADQ_DATA.md)).
- [Guía técnica: ingeniería inversa USB, firmware 8051 y protocolo](docs/GUIA_ADQUISICION_USB_LABVOLT_9062.md).

## Autor

Andrés Chacón — Universidad Simón Bolívar, Decanato de Extensión, Programa de Servicio Comunitario
(INCES, sede Danilo Anderson).
