# Guía Técnica: Adquisición de Datos por USB — LabVolt 9062-12 (DAI) en Linux

Documentación consolidada de la ingeniería inversa (`9062usb32.dll`, `9062ldr.sys`, firmware 8051) y de las pruebas reales en laboratorio para adquirir **cualquiera de las 16 entradas analógicas** del panel frontal directamente por USB desde Linux, sin Windows ni LVDAM-EMS, con captura continua y control de las salidas analógicas.

---

## 1. Contenido de esta carpeta (`script_captacion_de_datos/`)

Carpeta **autocontenida y portable** (todas las rutas internas son relativas):

| Archivo | Función |
|---|---|
| `adq_data.py` | **Script principal**: captura continua de 1..16 canales, `--dur`/`--fs`, secuencias de `AOut1`/`AOut2` y disparo del guardado por `ENTRADA SINC. [TTL]`; exporta CSV/PNG. |
| `medir_transitorio.py` | Alias de compatibilidad que reexporta `adq_data.py` (scripts e importaciones antiguas siguen funcionando). |
| `medir_e1_i1.py` | Verificación rápida de `E1`/`I1` en régimen (RMS, pico, frecuencia, potencia, FP, R). |
| `medir_motor.sh` | Lanzador bash para el ensayo de arranque/estrella-triángulo; guarda salidas con fecha y hora. |
| `probar_banco.py` | **Prueba de banco**: verifica `E1`/`I1`, el lazo `AOut1 → T/AI3` y `AOut2 → SINC` con `--guardado sinc3`. |
| `test_medir_transitorio.py` | Pruebas **offline** (sin hardware) del parser, decodificación, máquina de estados, exportación y HEX. |
| `testear_todo.sh` | Ejecuta las pruebas offline y después las de banco real. |
| `load_firmware.py` | Cargador del firmware 8051 en la RAM del EZ-USB AN21xx (`bRequest = 0xA0`). |
| `firmware_9062.hex` | Firmware 8051 **parcheado** con streaming continuo, DAC en vivo y contador de flancos SINC. |
| `firmware_9062_base.hex` | Imagen de fábrica sin parche (respaldo para volver atrás). |
| `firmware_stream.asm` | Código 8051 del parche (ensamblado en `0x0C50`, con 6 hooks). |
| `build_firmware.py` | Ensambla `firmware_stream.asm` con `sdas8051`/`sdld` y genera `firmware_9062.hex`. |
| `salidas/` | Directorio destino por defecto para `.csv` y `.png`. Los `.npz` históricos se conservan; las capturas nuevas ya no los generan. |

> **Banco de pruebas:** `../prueba_adq_data/` contiene `adq_data.py`, `load_firmware.py`, `firmware_9062.hex` y `banco_pruebas.py`. Este último ejecuta 6 pruebas de hardware y deja en `evidencias/` los `.csv`, `.png`, `REPORTE_MEDICIONES.md` y `PANEL_RESUMEN_VISUAL.png`. El informe detallado independiente está en `../prueba_adq_data/INFORME_BANCO_PRUEBAS_ADQ_DATA.md` y `.pdf`.

---

## 2. Hardware y requisitos en Linux

### DAI LabVolt 9062-12
- **Controlador USB**: Cypress EZ-USB AN21xx (núcleo 8051 con RAM cargable por USB).
- **Entradas aisladas**: `E1..E3` (voltaje), `I1..I3` (corriente), aislamiento 750 V.
- **Entradas de par/velocidad**: `T`, `N` (voltaje directo).
- **Entradas auxiliares**: `AI1..AI8` (voltaje directo, ±10 V).
- **Salidas analógicas**: `AOut1`, `AOut2` (±10 V DC).
- **Entrada de sincronismo**: `ENTRADA SINC. [TTL]` (flanco de subida 0 → 5 V).
- **Alimentación**: 24 V AC (0.4 A, 50/60 Hz), independiente de la potencia del motor.

### Enumeración USB

| Estado | `VID:PID` | Descripción |
|---|---|---|
| Sin firmware | `0bad:0000` | Bootloader EZ-USB esperando carga en RAM. |
| Con firmware | `0bad:0001` | Dispositivo listo para adquirir. |

> La interfaz `0` **solo tiene `altsetting 1`**; el host debe llamar a `dev.set_interface_altsetting(0, 1)` antes de usar los endpoints Bulk.

### Permisos y dependencias

```udev
SUBSYSTEM=="usb", ATTRS{idVendor}=="0bad", MODE="0664", GROUP="plugdev"
```

```bash
sudo udevadm control --reload-rules && sudo udevadm trigger
pip install pyusb numpy matplotlib
lsusb -d 0bad:
```

Para recompilar el firmware hacen falta `sdas8051` y `sdld` (paquete SDCC).

---

## 3. Firmware 8051: streaming continuo, DAC en vivo y SINC

El DAI pierde el firmware al cortar la alimentación; `load_firmware.py` lo carga por *Vendor Control Transfers* (`bRequest=0xA0`, reset del 8051 en `CPUCS 0x7F92`, escritura de bloques y arranque). El firmware de este repositorio es el de fábrica **más un parche** ensamblado en la zona libre `0x0C50..~0x0E60`.

### Hooks del parche

| Dirección original | Rutina | Función |
|---|---|---|
| `0x0745` | `nstart` | Arranque: si `blk[5] == 0xFF` configura Timer2 y activa streaming sin esperar bloques; limpia el contador SINC. |
| `0x0871` | `isr` | ISR Timer2: selecciona canal MUX, espera asentamiento, lee ADC y escribe **2 B por muestra** en el anillo. |
| `0x0517` | `service` | Bucle principal: detecta flancos SINC y vacía el anillo hacia `EP 0x82`; luego ejecuta el código de fábrica `0x0B08`. |
| `0x051D` | `outblk` | Recepción de `EP 0x04`: en streaming copia **solo** `blk[24..27]` a `0x42..0x45` y, si `blk[28].7 == 1`, llama al SPI de DAC (`0x059B`). No toca Timer2 ni la tabla MUX. |
| `0x0B1F` | `ntail` | Evita el volcado por bloques `0x09A9` en streaming. |
| `0x0AB6` | `stopclr` | `EP 0x06 OUT` (stop): apaga Timer2 y desactiva streaming. |

### Anillo circular y formato de paquete

- Anillo de **16 KiB** en RAM externa `0x8000..0xBFFF` (vuelta en `0xC000`).
- La ISR escribe 2 B por muestra con `DPTR`; el puntero de escritura se refleja en `0x12/0x13`.
- El bucle principal lee con el **AUTOPTR** del EZ-USB (`0x7FE3/0x7FE4/0x7FE5`) y copia a `IN2BUF` (`0x7E00`), puntero de lectura en `0x17/0x18`.
- **Importante**: `MOVX @Ri` no usa `P2` en este AN21xx; todo el parche usa `DPTR` o `AUTOPTR`.
- La lectura del puntero de escritura se hace con doble lectura del byte alto (protege la vuelta del anillo).
- Cuando una ventana de 60 B cruza `0xC000`, el `drain` la copia en dos tramos reiniciando el AUTOPTR en `0x8000` (esto evita muestras corruptas en cada vuelta).
- Tamaño de paquete `EP 0x82 IN`: **64 B** = 4 B de cabecera + 30 muestras de 2 B.

Cabecera de 4 B (streaming):

```text
byte 0 : n_flancos_SINC (contador 8 bits, da la vuelta en 255)
byte 1 : nivel actual de ENTRADA SINC. [TTL] (0/1)
byte 2 : wrL  (puntero de escritura del anillo, byte bajo)
byte 3 : wrH  (byte alto; 0x80..0xBF)
```

El modo por bloques de fábrica sigue disponible (`blk[5] != 0xFF`) para compatibilidad, pero los scripts de este repositorio usan siempre streaming.

### Recompilar / volver al firmware de fábrica

```bash
./build_firmware.py            # ensambla y parchea -> firmware_9062.hex
./build_firmware.py --check    # verifica que el HEX esté actualizado
python3 load_firmware.py firmware_9062.hex --no-verify
# volver a fábrica:
python3 load_firmware.py firmware_9062_base.hex --no-verify
```

---

## 4. Protocolo USB

### Flujo de una captura continua

```text
Host Linux (pyusb)                              LabVolt 9062-12 (EZ-USB AN21xx)
──────────────────                              ───────────────────────────────
1. Bulk OUT EP 0x04 (29 B) ───────────────────► copia config a 0x2A..0x46
                                                 (Timer2, tabla MUX, rango)
2. Bulk OUT EP 0x02 ([0x01]) ─────────────────► habilita Timer2 y streaming
3. Bulk IN  EP 0x82 (64 B) ◄─────────────────── paquete cada 30 muestras
                                                 [flancos, nivel, wrL, wrH]
                                                 + 30 muestras
4. Bulk OUT EP 0x04 (29 B, blk[28].7=1) ──────► actualiza AOut1/AOut2 por SPI
                                                 sin detener la captura
5. Bulk OUT EP 0x06 ([0x01]) ─────────────────► detiene Timer2 y streaming
```

No hay ventanas ni huecos: el anillo absorbe las muestras mientras el 8051 atiende el bus y los DACs. La captura dura lo que el host solicite (`--dur`).

### Bloque de configuración de 29 B (`EP 0x04 OUT`)

| Índice | RAM | Valor típico | Función |
|---|---|---|---|
| `blk[0]` | `0x2A` | `0x00` | PWM desactivado. |
| `blk[1]` | `0x2B` | `0xFF` | `TH1`. |
| `blk[2]` | `0x2C` | `RCAP2H` | Recarga Timer2: `65536 - 2*N_ch*div`. |
| `blk[3]` | `0x2D` | `RCAP2L` | Byte bajo de la recarga. |
| `blk[4]` | `0x2E` | `0x00` | `T2CON.1 = 0` (reloj interno). |
| `blk[5]` | `0x2F` | `0xFF` | `0xFF` = streaming continuo. |
| `blk[6]` | `0x30` | `0x00` | Sin uso en streaming. |
| `blk[7]` | `0x31` | `N_ch` | Longitud de la tabla MUX (1..16). |
| `blk[8..23]` | `0x32..0x41` | códigos | Tabla cíclica de canales. |
| `blk[24..25]` | `0x42..0x43` | `0x4000 \| code12` | `AOut1` (12 bits, 2048 = 0 V). |
| `blk[26..27]` | `0x44..0x45` | `0xC000 \| code12` | `AOut2`. |
| `blk[28]` | `0x46` | `0x3F`/`0x00` | bits 0..5: rango bajo/alto; bit 6: trigger de fábrica; **bit 7 = 1**: actualizar DACs por SPI. |

En streaming, `blk[28].7 == 1` hace que `outblk` copie únicamente `blk[24..27]` y llame al SPI: es seguro enviarlo en cualquier momento y no altera Timer2 ni la tabla MUX.

---

## 5. Base de tiempo y límites

Reloj efectivo medido del Timer2: **4 MHz**.

```text
RCAP2    = 65536 - (2 * N_ch * div)
fs_total = 4_000_000 / (2 * N_ch * div)
fs_canal = fs_total / N_ch
```

- `--fs auto` apunta a `fs_total = 16 kHz` (recomendado para USB Full-Speed).
- El máximo físico se limita a `fs_total = 50 kHz`; por encima se avisa de posible pérdida.
- No hay límite de duración: la captura es continua hasta completar `--dur`.

Tasas verificadas en hardware (sin pérdida de paquetes):

| Canales | `fs/canal` | `fs_total` | Resultado |
|---|---|---|---|
| 2 | 1000 Hz | 2 kHz | exacto |
| 2 | 2000 Hz | 4 kHz | exacto |
| 4 | 1000 Hz | 4 kHz | exacto |
| 4 | 4000 Hz | 16 kHz | exacto |
| 9 | 1764 Hz (`auto`) | 15.9 kHz | exacto |
| 16 | 977 Hz (`auto`) | 15.6 kHz | exacto |

`--fs auto` produce, por ejemplo: 2 canales → ~7.9 kHz/canal; 4 → ~4.0 kHz; 9 → ~1.76 kHz; 16 → ~977 Hz.

---

## 6. Formato de datos, decodificación y latencia MUX

Cada palabra de 16 bits (big-endian):

```text
[15..4] = ADC 12 bits (0..4095, 2048 = 0 V / 0 A)
[ 3..0] = eco del código MUX de la ranura actual (0..15)
```

```python
raw12   = (word >> 4) & 0x0FFF
signed  = raw12 - 2048
mux_echo = word & 0x000F
```

La ISR selecciona el canal, espera el asentamiento y lee el ADC, por lo que **el valor corresponde a la ranura anterior** de la tabla cíclica. Regla de demultiplexación: la muestra con `mux_echo == codes[k]` pertenece al canal `codes[(k-1) % N_ch]`. Para 1 canal se descarta la primera muestra (dummy).

> Error común: leer los 16 bits como `int16` con signo produce saltos falsos de ±32768 al cruzar 0 V.

Los flancos SINC se informan en la cabecera de cada paquete (contador de 8 bits y nivel). El host aplica `--sinc-debounce` (por defecto 150 ms) y numera los flancos aceptados `sinc1, sinc2, ...`. El guardado arranca en el paquete donde se observa el flanco objetivo, con una incertidumbre máxima de un paquete (~30 muestras).

---

## 7. Canales, códigos MUX y escalas

| Canal | Código `0x7845` | Rango bajo | Rango alto |
|---|---|---|---|
| `E1` | `0x00` | ±100 V | ±400 V |
| `I1` | `0x01` | ±3 A | ±12 A |
| `E2` | `0x02` | ±100 V | ±400 V |
| `I2` | `0x03` | ±3 A | ±12 A |
| `E3` | `0x04` | ±100 V | ±400 V |
| `I3` | `0x05` | ±3 A | ±12 A |
| `T` | `0x06` | ±10 V | ±10 V |
| `N` | `0x07` | ±10 V | ±10 V |
| `AI1..AI8` (`AUX1..AUX8`) | `0x08..0x0F` | ±10 V | ±10 V |

Factores counts → unidad física:

```text
E*  rango bajo : signed * (100.0 / 2048)  [V]
E*  rango alto : signed * (400.0 / 2048)  [V]
I*  rango bajo : signed * (  3.0 / 2048)  [A]
I*  rango alto : signed * ( 12.0 / 2048)  [A]
T,N,AI*        : signed * ( 10.0 / 2048)  [V]  (en ambos rangos)
```

`--range bajo` da 4× más resolución; úsalo siempre que la señal no supere ±100 V / ±3 A. Para la red de 120/208 V o arranque de motor usa `--range alto`.

Saturación: si `|signed| >= 2040`, la señal recorta el ADC.

---

## 8. Uso de los scripts

### A. Captura multicanal continua (`adq_data.py`)

```bash
# E1 e I1 a 2 kHz/canal durante 10 s
./adq_data.py --canales E1,I1 --dur 10 --fs 2000 --range bajo

# Las 16 entradas con fs automática
./adq_data.py --canales all --dur 5 --fs auto

# 9 canales en rango alto
./adq_data.py --canales E1,E2,E3,I1,I2,I3,T,N,AI1 --range alto

# AOut1: rampa en sinc1; AOut2: pulso en sinc2; guardado en sinc3
./adq_data.py --guardado sinc3 \
    --aout1 "sinc1: 0:0.0, 1.0:5.0, 2.0:0.0" \
    --aout2 "sinc2: 0:2.0, 0.5:0.0"
```

Opciones principales:

| Opción | Descripción |
|---|---|
| `--canales` | Lista 1..16 (`E1..E3`, `I1..I3`, `T`, `N`, `AI1..AI8`/`AUX1..AUX8`) o `all`. |
| `--dur` | Duración del guardado en segundos (siempre captura continua). |
| `--fs` | Hz por canal o `auto` (default). |
| `--range` | `bajo`/`alto` para canales aislados (default `alto`). |
| `--guardado` | `inicio` o `sincK` (default `inicio`). |
| `--aout1`, `--aout2` | `"<evento>: t:V, t:V ; <evento2>: ..."`; eventos `inicio` o `sincK`; `t` creciente en segundos y `V` en `[-10, +10]`. |
| `--sinc-debounce` | Antirrebote en ms (default 150). |
| `--mantener-aout on` | No volver las salidas a 0 V al terminar. |
| `--espera` | Cuenta atrás antes de arrancar (default 3 s). |
| `--sin-recarga` | No recargar el firmware al iniciar. |

Reglas de eventos (no abortan nunca la captura):

- Un flanco se acepta si la línea permaneció en bajo al menos 20 ms y superó el antirrebote `--sinc-debounce`.
- Un flanco sin acciones asignadas solo incrementa el contador.
- Si un string sigue activo en una salida y llega un nuevo evento para esa misma salida, el string nuevo se **omite completo** y el anterior termina.
- Al cumplirse `--dur`, se detiene la captura, se ponen `AOut1`/`AOut2` a `0.0 V` (salvo `--mantener-aout on`) y se guardan los archivos.

Salidas generadas:

- `*.csv`: `tiempo_s`, una columna por canal (`E1_V`, `I1_A`, `T_V`, …), `AOut1_V`, `AOut2_V` y `SINC_flancos`.
- `*.png`: un panel por canal (con envolvente RMS en `E*`/`I*`), más un panel inferior con el perfil de `AOut1`/`AOut2` y las marcas SINC.

Los archivos `.npz` que ya existían se mantienen como históricos; `adq_data.py` ya no ofrece `--npz` ni genera ese formato.

### B. Lanzador de motor

```bash
bash medir_motor.sh                 # 10 s, E1,I1,T,N, rango alto
CANALES=E1,I1 bash medir_motor.sh 19 500 5
```

### C. Verificación en régimen

```bash
./medir_e1_i1.py --range bajo --dur 2 --fs 2000
```

### D. Pruebas

```bash
# Offline (no requiere hardware)
python3 test_medir_transitorio.py -v

# Banco real (requiere AOut1->T/AI3 y AOut2->SINC)
./probar_banco.py
./probar_banco.py --sin-e1i1     # si E1/I1 no estan en la fuente 10 V / 1 A

# Todo: offline + banco
./testear_todo.sh

# Banco de pruebas completo (6 pruebas + evidencias)
cd ../prueba_adq_data
python3 banco_pruebas.py
```

---

## 9. Validaciones en laboratorio

Pruebas realizadas con el firmware parcheado:

1. **`E1`/`I1` sobre fuente de ~10 V / 1 A**: `V_rms = 10.50 V`, `I_rms = 1.058 A`, `f = 59.96 Hz`, `R ≈ 9.9 Ω`, `FP ≈ 0.98` (coincide entre rango bajo y alto; el rango bajo da 4× más cuentas).
2. **Streaming continuo**: 1, 2, 4, 8 y 16 kHz totales sin huecos; 9 y 16 canales a ~15.6 kHz totales.
3. **`AOut2 → ENTRADA SINC. [TTL]`**: pulsos de 5 V detectados como `flancos = 1, 2, 3` en la cabecera, con nivel correcto.
4. **`AOut1 → T` y `AI3`**: escalones `0 → +5 → -5 → +2.5 V`; ambas entradas leen lo mismo. Error medido del acondicionador de salida: offset ≈ `-0.11 V` y ganancia ≈ `+1.5 %` (`+5 V → 4.97 V`, `-5 V → -5.18 V`, `+2.5 V → 2.42 V`). Si se necesita precisión absoluta, corregir en posprocesamiento.
5. **Colisión de strings**: string largo en `sinc1` + string nuevo en `sinc2` sobre la misma salida → el segundo se omite y el primero continúa; la captura no se detiene.

### Troubleshooting

| Síntoma | Causa | Solución |
|---|---|---|
| `DAI no encontrado` o reseteos USB cada ~14 s | EMI de contactores, cable/hub deficiente o caída de 24 V AC. | USB trasero directo, cable corto con ferrita, 24 V AC independiente. |
| `AVISO: posible saturación` | Señal supera el fondo de escala. | `--range alto` (o reducir la señal). |
| Sin paquetes por `EP 0x82` | El firmware no se cargó o quedó detenido. | No uses `--sin-recarga`; vuelve a ejecutar (recarga limpia). |
| `--guardado sincK` no arranca | No llegaron `K` flancos válidos (¿antirrebote demasiado alto?). | Bajar `--sinc-debounce`, revisar el cableado TTL (0→5 V). |
| `P < 0` en carga pasiva | Polaridad invertida en `E1` o `I1`. | Invertir los dos cables del canal. |
| Muestras faltantes al final | `--dur` mayor que el tiempo real de captura o USB saturado. | Reducir `--fs` o `--dur`, usar puerto USB directo. |
| Escalón de `AOut1` con error de décimas de voltio | Offset/ganancia del acondicionador de salida (no del DAC). | Caracterizar con `probar_banco.py` y corregir en posprocesamiento. |

---

## 10. Notas de implementación

- `sdas8051` trunca los símbolos del `.sym` a 8 caracteres: los labels globales del parche deben ser cortos (`nstart`, `service`, `outblk`, `stopclr`, `sincsrv`, `drain`).
- El parche usa RAM directa `0x12..0x1F` (bancos 2/3 no usados por el firmware de fábrica). No usar `MOVX @R0/@R1`.
- El `drain` exige 62 B disponibles antes de copiar 60 B: así nunca lee una muestra que la ISR está escribiendo en ese instante.
- El contador SINC (`0x15`) y su nivel (`0x14`) se reinician en cada arranque de adquisición.
