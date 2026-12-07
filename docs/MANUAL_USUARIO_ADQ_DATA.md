---
title: "Manual de Usuario"
subtitle: "CLI de adquisición de datos LabVolt 9062-12"
shorttitle: "Manual de usuario"
author: "Andrés Chacón"
date: "Diciembre de 2026"
lang: es
institution: "Universidad Simón Bolívar"
department: "Decanato de Extensión"
program: "Programa de Servicio Comunitario"
recipient: "INCES, sede Danilo Anderson"
community_tutor: "Ing. Víctor Novo"
academic_tutor: "Prof. Luis Andrade"
student: "Andrés Chacón"
---

# Propósito y alcance

`adq_data.py` registra desde Linux las entradas analógicas del módulo DAI LabVolt 9062-12 por USB. Permite elegir canales, rango, frecuencia de muestreo, inicio del guardado (`inicio` o `sincK`) y secuencias de tensión en `AOut1` y `AOut2`. Al finalizar exporta un archivo `.csv` con las muestras y un `.png` de vista previa (véase la Figura 1).

```{=latex}
\begin{figure}[H]
\centering
{\setlength{\fboxsep}{6pt}\setlength{\fboxrule}{0.85pt}%
\fcolorbox{azulUSB!70}{grisclaro!55}{%
  \includegraphics[width=0.88\textwidth]{../IMG_20261024_124818.jpg}%
}}
\caption{Panel frontal del módulo DAI LabVolt 9062-12.}
\end{figure}
```

## Qué es

- Un CLI para adquirir de 1 a 16 canales analógicos de forma continua.
- Un control sincronizado de captura y salidas analógicas (`AOut1`, `AOut2`) mediante eventos `inicio` y `sincK`.
- Un generador de datos tabulares `.csv` listos para procesar en cualquier software.

## Qué no es

- No realiza análisis fasorial, armónico ni cálculo automático de potencia.
- No valida el cableado físico del montaje. El `.png` es solo una vista rápida opcional; los datos completos quedan en el `.csv`.

\newpage

# Preparación de Linux

Instrucciones para Debian o Ubuntu usando un entorno virtual (`.venv`).

## Paquetes del sistema

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip usbutils
```

## Entorno virtual y verificación USB

En la carpeta donde están `adq_data.py`, `load_firmware.py` y `firmware_9062.hex`:

```bash
cd ~/ruta/adq_data/script_captacion_de_datos
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install numpy pyusb matplotlib
```

Verifica que el equipo aparezca en el bus USB:

```bash
lsusb -d 0bad:
```

Usa `deactivate` al terminar la sesión y `source .venv/bin/activate` antes de una nueva captura.

# Modelo de adquisición

El muestreo es continuo desde el arranque. La opción `--guardado` define desde qué instante se guardan muestras en el `.csv`:

- `--guardado inicio` (predeterminado): guarda desde que comienza la captura.
- `--guardado sincK`: espera hasta el flanco válido número `K` en `ENTRADA SINC. [TTL]` y guarda a partir de ese punto (`Ctrl+C` cancela la espera).

## Eventos SINC y antirrebote

`ENTRADA SINC. [TTL]` detecta subidas `0 → 5 V` y las numera `sinc1`, `sinc2`, `sinc3`, … Para evitar que el rebote mecánico de un pulsador cuente varios disparos seguidos, tras aceptar un flanco el CLI ignora nuevos pulsos durante la ventana `--sinc-debounce` (150 ms por defecto), como muestra la Figura 2. El evento que inicia `--guardado` y los eventos que disparan `AOut1`/`AOut2` son independientes.

```{=latex}
\begin{figure}[H]
\centering
\begin{tikzpicture}[marcofigura,x=0.043cm,y=0.70cm,>=stealth,font=\small]
  % Marco superior de encabezado de ventana antirrebote
  \draw[marcopista,fill=rojoalerta!8,draw=rojoalerta!55] (0,2.35) rectangle (260,3.02);
  \draw[<->,thick,rojoalerta!85!black] (50,2.68) --
    node[fill=white,draw=rojoalerta!40,rounded corners=2pt,inner sep=2.0pt,
         font=\footnotesize\bfseries,text=rojoalerta!85!black]
    {ventana \texttt{--sinc-debounce} (150 ms)} (200,2.68);

  % Marco de pista de la señal SINC (TTL)
  \draw[marcopista] (0,0.20) rectangle (260,2.18);
  \fill[rojoalerta!10] (50,0.22) rectangle (200,2.16);
  \draw[densely dashed,rojoalerta!80!black,thick] (50,0.20) -- (50,3.02);
  \draw[densely dashed,rojoalerta!80!black,thick] (200,0.20) -- (200,3.02);

  % Etiquetas de pista a la izquierda del marco (separadas entre sí)
  \node[anchor=east,font=\small\bfseries,text=azulUSB] at (-28,0.88) {SINC (TTL)};
  \node[anchor=east,font=\footnotesize] at (-3,0.45) {0 V};
  \node[anchor=east,font=\footnotesize] at (-3,1.25) {5 V};
  \draw[gray!40,densely dotted] (0,0.45) -- (260,0.45);
  \draw[gray!40,densely dotted] (0,1.25) -- (260,1.25);

  % Forma de onda TTL
  \draw[very thick,azulUSB]
    (0,0.45) -- (50,0.45) -- (50,1.25) -- (64,1.25)
    -- (64,0.45) -- (105,0.45) -- (105,1.25) -- (115,1.25)
    -- (115,0.45) -- (220,0.45) -- (220,1.25)
    -- (236,1.25) -- (236,0.45) -- (255,0.45);

  % Etiquetas de eventos dentro del marco con flechas despejadas
  \node[fill=verdeok!12,draw=verdeok,rounded corners=2pt,inner sep=1.8pt,
        font=\footnotesize\bfseries,text=verdeok] (s1) at (22,1.76) {sinc1};
  \draw[->,thick,verdeok] (s1.east) -- (48,1.30);

  \node[fill=white,draw=rojoalerta!60,rounded corners=2pt,inner sep=1.8pt,
        font=\footnotesize\bfseries,text=rojoalerta] (reb) at (142,1.76) {rebote ignorado};
  \draw[->,thick,rojoalerta] (reb.west) -- (112,1.30);

  \node[fill=verdeok!12,draw=verdeok,rounded corners=2pt,inner sep=1.8pt,
        font=\footnotesize\bfseries,text=verdeok] (s2) at (230,1.76) {sinc2};
  \draw[->,thick,verdeok] (s2.south) -- (223,1.30);

  % Eje de tiempo debajo del marco
  \draw[->,thick] (0,-0.18) -- (265,-0.18) node[right,font=\footnotesize\bfseries] {$t$ (ms)};
  \foreach \x in {0,50,100,150,200,250} {
    \draw (\x,-0.10) -- (\x,-0.26);
    \node[below,font=\footnotesize] at (\x,-0.26) {\x};
  }
\end{tikzpicture}
\caption{Filtro antirrebote en \texttt{ENTRADA SINC. [TTL]}: \texttt{sinc1} abre una ventana de 150 ms que descarta el pulso intermedio y numera como \texttt{sinc2} la siguiente subida válida.}
\end{figure}
```

\newpage

## Strings de salida (`AOut1` y `AOut2`)

Cada salida analógica acepta uno o varios bloques separados por `;` con la forma:

```text
<evento>: <t_s>:<voltios>, <t_s>:<voltios>
```

- `<evento>` es `inicio` o `sincK`. El tiempo `t_s` (en segundos, creciente desde `0`) se mide desde el instante en que ocurre ese evento.
- Cada par fija un escalón de tensión (`-10` a `+10 V`) hasta el siguiente punto (Figura 3). `AOut1` y `AOut2` operan por separado.
- Si llega un nuevo evento mientras la misma salida aún no alcanza el último tiempo `t_s` del string activo, el nuevo string se omite.
- Al terminar la captura (o al cancelar con `Ctrl+C`), las salidas vuelven a `0 V` (salvo con `--mantener-aout on`).

```{=latex}
\begin{figure}[H]
\centering
\begin{tikzpicture}[marcofigura,x=6.8cm,y=0.24cm,>=stealth,font=\small]
  % Marco 1: Sintaxis del comando
  \draw[marcopista,fill=azulUSB!8,draw=azulUSB!55] (-0.15,9.0) rectangle (1.35,11.4);
  \node[font=\footnotesize\ttfamily\bfseries,text=azulUSB] at (0.60,10.2)
    {--aout1 "sinc1: 0:2.0, 0.4:5.0, 0.9:-3.0"};

  % Marco 2: Pista de escalones AOut1
  \draw[marcopista] (-0.15,-4.8) rectangle (1.35,8.3);

  % Etiquetas de eje vertical a la izquierda del marco 2 (con amplia separación)
  \node[anchor=east,font=\small\bfseries,text=azulUSB] at (-0.38,1.2) {AOut1 (V)};
  \foreach \y/\lab in {-3/$-$3 V,0/0 V,2.2/+2 V,5/+5 V} {
    \draw[gray!35,densely dotted] (-0.15,\y) -- (1.35,\y);
    \node[anchor=east,font=\footnotesize] at (-0.17,\y) {\lab};
  }

  % Guia de disparo sinc1 dentro del marco 2
  \draw[densely dashed,orange!85!black,thick] (0,-4.8) -- (0,6.4);
  \node[fill=orange!15,draw=orange!80!black,rounded corners=2pt,inner sep=2pt,
        font=\footnotesize\bfseries,text=orange!85!black] at (0.22,7.25)
        {llega \texttt{sinc1} ($\Delta t = 0.0$ s)};

  % Escalones AOut1
  \draw[very thick,violet]
    (-0.15,0) -- (0,0) -- (0,2.2) -- (0.4,2.2) -- (0.4,5) -- (0.9,5) -- (0.9,-3) -- (1.32,-3);

  % Puntos programados con etiquetas separadas de los trazos horizontales
  \fill[violet] (0,2.2) circle (2.2pt);
  \node[fill=white,draw=violet!45,rounded corners=1.5pt,inner sep=1.5pt,
        font=\footnotesize\bfseries,text=violet] at (0.20,3.65) {\texttt{0:2.0}};

  \fill[violet] (0.4,5) circle (2.2pt);
  \node[fill=white,draw=violet!45,rounded corners=1.5pt,inner sep=1.5pt,
        font=\footnotesize\bfseries,text=violet] at (0.65,6.45) {\texttt{0.4:5.0}};

  \fill[violet] (0.9,-3) circle (2.2pt);
  \node[fill=white,draw=violet!45,rounded corners=1.5pt,inner sep=1.5pt,
        font=\footnotesize\bfseries,text=violet] at (1.11,-1.55) {\texttt{0.9:-3.0}};

  % Eje de tiempo debajo del marco 2
  \draw[->,thick] (-0.15,-5.7) -- (1.38,-5.7)
    node[right,font=\footnotesize\bfseries] {$\Delta t$ desde \texttt{sinc1} (s)};
  \foreach \x/\lab in {0/0.0,0.4/0.4,0.9/0.9,1.2/1.2} {
    \draw (\x,-5.4) -- (\x,-6.0);
    \node[below,font=\footnotesize] at (\x,-6.0) {\lab};
  }
\end{tikzpicture}
\caption{Traducción del bloque \texttt{sinc1: 0:2.0, 0.4:5.0, 0.9:-3.0} en escalones de tensión medidos respecto al evento \texttt{sinc1}.}
\end{figure}
```

# Canales, rangos y frecuencia

## Canales (`--canales`)

| Grupo | Nombres | Unidad |
|---|---|---|
| Tensión aislada | `E1`, `E2`, `E3` | V |
| Corriente aislada | `I1`, `I2`, `I3` | A |
| Entradas directas | `T`, `N`, `AI1`–`AI8` (`AUX1`–`AUX8`) | V |

Separa canales con comas (ej. `E1,I1,T`) o usa `all` para adquirir los 16.

## Rango (`--range`)

| Opción | `E1`–`E3` | `I1`–`I3` | `T`, `N`, `AI1`–`AI8` |
|---|---:|---:|---:|
| `--range bajo` | ±100 V | ±3 A | ±10 V |
| `--range alto` (predeterminado) | ±400 V | ±12 A | ±10 V |

`bajo` cuadruplica la resolución en `E` e `I` cuando la señal no supera ±100 V ni ±3 A.

## Frecuencia por canal (`--fs`)

`--fs` indica muestras por segundo **por canal**. `auto` reparte ~15.6 kHz totales entre los canales activos (máximo físico total: 50 kHz):

| Canales activos | `--fs auto` por canal |
|---:|---:|
| 2 | 7812 Hz |
| 4 | 3906 Hz |
| 8 | 1953 Hz |
| 16 | 977 Hz |

# Referencia de opciones

| Opción | Predeterminado | Función |
|---|---|---|
| `--canales LISTA` | `E1,I1` | Canales separados por comas o `all`. |
| `--dur SEGUNDOS` | `10` | Duración guardada en segundos (`> 0`). |
| `--fs HZ` | `auto` | Frecuencia por canal en Hz o `auto`. |
| `--range {bajo,alto}` | `alto` | Escala de `E1`–`E3` e `I1`–`I3`. |
| `--guardado EVENTO` | `inicio` | Inicio del CSV: `inicio` o `sincK`. |
| `--aout1 SECUENCIA` | sin secuencia | Strings temporizados para `AOut1`. |
| `--aout2 SECUENCIA` | sin secuencia | Strings temporizados para `AOut2`. |
| `--mantener-aout {off,on}` | `off` | Con `on`, conserva la tensión de salida al finalizar. |
| `--sinc-debounce MS` | `150` | Tiempo antirrebote de `ENTRADA SINC. [TTL]` en ms. |
| `--espera SEGUNDOS` | `3` | Cuenta regresiva previa a la captura. |
| `--sin-recarga` | desactivado | Omite la recarga preventiva del firmware al iniciar. |
| `--sin-contador` | desactivado | Oculta el progreso en vivo en la terminal. |
| `--csv RUTA` | `salidas/transitorio.csv` | Ruta del archivo `.csv` de salida. |
| `--plot RUTA` | `salidas/transitorio.png` | Ruta de la gráfica `.png` de vista previa. |

\newpage

# Ejemplos de uso del CLI

Los siguientes seis casos (Figuras 4 a 9) cubren los modos de operación del CLI y muestran qué ocurre en la línea de tiempo y qué porción se escribe en el `.csv`.

## Caso 1 — Captura inmediata (`--guardado inicio`, sin salidas `AOut`)

```bash
python adq_data.py \
  --canales E1,I1 --dur 5 --fs 1000 --range bajo \
  --csv salidas/caso1_basico.csv --plot salidas/caso1_basico.png
```

- **Qué pasa:** tras la cuenta regresiva inicial (`--espera 3`), la captura arranca en $t = 0\text{ s}$ y registra `5 s` (5000 muestras por canal) en escala de $\pm 100\text{ V}$ y $\pm 3\text{ A}$ (Figura 4).
- **Salidas:** `AOut1` y `AOut2` permanecen en `0 V` durante toda la sesión.

```{=latex}
\begin{figure}[H]
\centering
\begin{tikzpicture}[marcofigura,x=1.82cm,y=1.08cm,>=stealth,font=\small]
  % Marco izquierdo: Cuenta regresiva previa
  \draw[marcopista,fill=gray!12,draw=gray!65!black,densely dashed]
    (-1.95,0.20) rectangle (-0.15,3.80);
  \node[align=center,font=\footnotesize,text=gray!75!black] at (-1.05,2.00)
    {\textbf{Etapa previa}\\[2pt]\texttt{--espera 3} (3 s)\\[2pt]\scriptsize(no muestrea)};

  % Marco derecho: Ventana de guardado activo en CSV
  \draw[marcopista,fill=white,draw=azulUSB,thick] (0,0.20) rectangle (5.0,3.80);
  \fill[azulUSB!10] (0.02,3.15) rectangle (4.98,3.78);
  \draw[azulUSB!45] (0,3.15) -- (5.0,3.15);
  \node[font=\footnotesize\bfseries,text=azulUSB] at (2.5,3.46)
    {Ventana CSV (\texttt{--dur 5} s $\to$ 5000 muestras/canal)};

  % Onda senoidal E1 / I1 en la franja central del marco derecho
  \draw[gray!40,densely dotted] (0,1.70) -- (5.0,1.70);
  \draw[very thick,azulUSB,samples=140,domain=0.06:4.94]
    plot (\x,{1.70 + 0.52*sin(360*\x)});
  \draw[very thick,rojoalerta,densely dashed] (0.06,2.07) -- (4.94,2.07);

  % Etiquetas separadas en pastillas fuera del barrido de la onda con flechas guía despejadas
  \node[fill=white,draw=rojoalerta!55,rounded corners=2pt,inner sep=2.2pt,
        font=\footnotesize\bfseries,text=rojoalerta] (rms) at (3.80,2.74)
        {RMS móvil (en \texttt{.png})};
  \draw[->,thick,rojoalerta] (rms.south) -- (3.80,2.10);

  \node[fill=white,draw=azulUSB!50,rounded corners=2pt,inner sep=2.2pt,
        font=\footnotesize\bfseries,text=azulUSB] (ondas) at (1.75,0.60)
        {Ondas \texttt{E1}, \texttt{I1} ($\pm 100$ V, $\pm 3$ A)};
  \draw[->,thick,azulUSB] (ondas.north) -- (1.75,1.15);

  % Eje de tiempo debajo de los marcos
  \draw[->,thick] (0,-0.25) -- (5.28,-0.25) node[right,font=\footnotesize\bfseries] {$t_{\text{CSV}}$ (s)};
  \foreach \x/\lab in {0/0.0,1/1.0,2/2.0,3/3.0,4/4.0,5/5.0} {
    \draw (\x,-0.14) -- (\x,-0.36);
    \node[below,font=\footnotesize] at (\x,-0.36) {\lab};
  }
\end{tikzpicture}
\caption{Caso 1: con \texttt{--guardado inicio}, el archivo \texttt{.csv} comienza exactamente al terminar \texttt{--espera} y abarca \texttt{--dur} segundos.}
\end{figure}
```

\newpage

## Caso 2 — Escalones en `AOut1` desde el arranque y efecto de `--mantener-aout`

```bash
python adq_data.py \
  --canales T,AI3,E1,I1 --dur 3.5 --fs 1000 --range bajo \
  --aout1 "inicio: 0:0, 0.5:5, 1.3:-5, 2.1:2.5" \
  --csv salidas/caso2_escalones.csv --plot salidas/caso2_escalones.png
```

- **Qué pasa:** el evento `inicio` activa el guardado y la secuencia de `AOut1` al mismo tiempo ($t = 0\text{ s}$). La salida cambia a $+5\text{ V}$ en $0.5\text{ s}$, a $-5\text{ V}$ en $1.3\text{ s}$ y a $+2.5\text{ V}$ en $2.1\text{ s}$ (Figura 5).
- **Al terminar (`t = 3.5 s`):** por defecto (`--mantener-aout off`) el CLI fuerza `0 V` al cerrar. Si se añade `--mantener-aout on`, el borne físico conserva $+2.5\text{ V}$.

```{=latex}
\begin{figure}[H]
\centering
\begin{tikzpicture}[marcofigura,x=1.94cm,y=0.33cm,>=stealth,font=\small]
  % Marco 1: Ventana guardada en CSV (0 a 3.5 s)
  \draw[marcopista,draw=azulUSB,thick] (0,-7.8) rectangle (3.5,9.6);
  \fill[azulUSB!10] (0.02,7.3) rectangle (3.48,9.55);
  \draw[azulUSB!45] (0,7.3) -- (3.5,7.3);
  \node[font=\footnotesize\bfseries,text=azulUSB] at (1.75,8.42)
    {Ventana guardada en CSV (\texttt{--dur 3.5} s)};

  % Marco 2: Qué ocurre al finalizar la captura (t > 3.5 s)
  \draw[marcopista,fill=grisclaro!40,draw=gray!65!black] (3.70,-7.8) rectangle (5.75,9.6);
  \fill[gray!18] (3.72,7.3) rectangle (5.73,9.55);
  \draw[gray!55] (3.70,7.3) -- (5.75,7.3);
  \node[font=\footnotesize\bfseries,text=gray!80!black] at (4.725,8.42)
    {Al cerrar ($t > 3.5$ s)};

  % Etiquetas del eje vertical a la izquierda del Marco 1 (bien separadas)
  \node[anchor=east,font=\small\bfseries,text=azulUSB] at (-0.65,0.0) {AOut1 (V)};
  \foreach \y/\lab in {-5/$-$5 V,0/0 V,2.5/+2.5 V,5/+5 V} {
    \draw[gray!35,densely dotted] (0,\y) -- (3.5,\y);
    \node[anchor=east,font=\footnotesize] at (-0.08,\y) {\lab};
  }
  \draw[gray!35,densely dotted] (3.70,0) -- (5.75,0);

  % Escalones dentro del Marco 1
  \draw[very thick,violet]
    (0,0) -- (0.5,0) -- (0.5,5) -- (1.3,5) -- (1.3,-5) -- (2.1,-5) -- (2.1,2.5) -- (3.5,2.5);

  \node[fill=white,draw=violet!45,rounded corners=2pt,inner sep=2pt,
        font=\footnotesize\bfseries,text=violet] at (0.90,6.15) {+5 V};
  \node[fill=white,draw=violet!45,rounded corners=2pt,inner sep=2pt,
        font=\footnotesize\bfseries,text=violet] at (1.70,-2.60) {$-$5 V};
  \node[fill=white,draw=violet!45,rounded corners=2pt,inner sep=2pt,
        font=\footnotesize\bfseries,text=violet] at (2.80,4.65) {+2.5 V};

  % Ramas dentro del Marco 2 (on vs off) con amplio espacio respecto a las lineas
  \draw[very thick,verdeok,densely dashed] (3.78,2.5) -- (5.65,2.5);
  \node[align=center,fill=verdeok!10,draw=verdeok!60,rounded corners=2pt,inner sep=2.2pt,
        font=\footnotesize\bfseries,text=verdeok] at (4.725,5.15)
        {\texttt{--mantener-aout on}\\(retiene +2.5 V)};

  \draw[very thick,violet] (3.78,2.5) -- (3.78,0) -- (5.65,0);
  \node[align=center,fill=violet!10,draw=violet!50,rounded corners=2pt,inner sep=2.2pt,
        font=\footnotesize\bfseries,text=violet] at (4.725,-3.60)
        {\texttt{--mantener-aout off}\\(vuelve a 0 V)};

  % Eje de tiempo debajo del Marco 1
  \draw[->,thick] (0,-8.9) -- (3.70,-8.9) node[right,font=\footnotesize\bfseries] {$t$ (s)};
  \foreach \x in {0.0,0.5,1.3,2.1,3.5} {
    \draw (\x,-8.4) -- (\x,-9.4);
    \node[below,font=\footnotesize] at (\x,-9.4) {\x};
  }
\end{tikzpicture}
\caption{Caso 2: perfil de \texttt{AOut1} disparado con \texttt{inicio:} y comportamiento al cerrar según \texttt{--mantener-aout}.}
\end{figure}
```

\newpage

## Caso 3 — Espera de disparo externo (`--guardado sinc1`)

```bash
python adq_data.py \
  --canales E1,I1 --dur 2.0 --fs 2000 --range bajo \
  --guardado sinc1 \
  --csv salidas/caso3_sinc1.csv --plot salidas/caso3_sinc1.png
```

- **Qué pasa:** el equipo inicia el muestreo USB pero permanece en espera sin guardar datos en el `.csv`.
- **Disparo:** cuando entra el primer pulso `0 → 5 V` en `ENTRADA SINC. [TTL]` (`sinc1`), ese instante se convierte en $t_{\text{CSV}} = 0\text{ s}$ y se guardan los `2.0 s` posteriores (Figura 6).

```{=latex}
\begin{figure}[H]
\centering
\begin{tikzpicture}[marcofigura,x=2.70cm,y=1.12cm,>=stealth,font=\small]
  % Marco Pista 1: SINC (TTL)
  \draw[marcopista] (-0.25,2.15) rectangle (3.50,3.60);
  \node[anchor=east,font=\small\bfseries,text=azulUSB] at (-0.55,2.88) {SINC (TTL)};
  \node[anchor=east,font=\footnotesize] at (-0.28,2.45) {0 V};
  \node[anchor=east,font=\footnotesize] at (-0.28,3.25) {5 V};
  \draw[gray!40,densely dotted] (-0.25,2.45) -- (3.50,2.45);
  \draw[gray!40,densely dotted] (-0.25,3.25) -- (3.50,3.25);
  \draw[very thick,verdeok]
    (-0.25,2.45) -- (1.3,2.45) -- (1.3,3.25) -- (1.58,3.25) -- (1.58,2.45) -- (3.50,2.45);
  \node[fill=white,draw=verdeok!50,rounded corners=2pt,inner sep=2pt,
        font=\footnotesize\bfseries,text=verdeok] at (2.35,2.88)
    {pulso externo $0 \to 5$ V};

  % Marco Pista 2: Guardado (dividido en espera vs ventana CSV)
  \draw[marcopista,fill=gray!12,draw=gray!65!black,densely dashed]
    (-0.25,0.40) rectangle (1.30,1.80);
  \node[align=center,font=\footnotesize,text=gray!75!black] at (0.525,1.10)
    {\textbf{Muestreo en espera}\\(no se escribe al CSV)};

  \draw[marcopista,fill=azulUSB!12,draw=azulUSB,thick]
    (1.30,0.40) rectangle (3.30,1.80);
  \node[align=center,font=\footnotesize\bfseries,text=azulUSB] at (2.30,1.10)
    {Ventana CSV (\texttt{--dur 2.0} s)\\4000 muestras/canal};
  \node[anchor=east,font=\small\bfseries,text=azulUSB] at (-0.55,1.10) {Guardado};

  % Linea guia y etiqueta superior de sinc1
  \draw[densely dashed,orange!85!black,thick] (1.30,0.12) -- (1.30,3.88);
  \node[above,fill=orange!15,draw=orange!80!black,rounded corners=2pt,
        inner sep=2.5pt,font=\footnotesize\bfseries,text=orange!85!black]
        at (1.30,3.90) {llega \texttt{sinc1} ($t_{\text{CSV}} = 0.0$ s)};

  % Eje de tiempo del CSV debajo de los marcos
  \draw[->,thick] (1.30,-0.22) -- (3.55,-0.22) node[right,font=\footnotesize\bfseries] {$t_{\text{CSV}}$ (s)};
  \foreach \x/\lab in {1.3/0.0,1.8/0.5,2.3/1.0,2.8/1.5,3.3/2.0} {
    \draw (\x,-0.11) -- (\x,-0.33);
    \node[below,font=\footnotesize] at (\x,-0.33) {\lab};
  }
\end{tikzpicture}
\caption{Caso 3: el tramo previo a \texttt{sinc1} se descarta; la columna \texttt{tiempo\_s} del CSV arranca en \texttt{0.0 s} justo en \texttt{sinc1}.}
\end{figure}
```

\newpage

## Caso 4 — Múltiples flancos SINC y guardado diferido (`--guardado sinc3`)

```bash
python adq_data.py \
  --canales T,AI3,E1,I1 --dur 1.5 --fs 1000 --range bajo \
  --guardado sinc3 \
  --aout1 "sinc1: 0:2.0; sinc2: 0:3.0; sinc3: 0:4.0, 0.7:-2.0" \
  --aout2 "inicio: 0:0, 0.2:5, 0.35:0, 0.7:5, 0.85:0, 1.2:5, 1.35:0" \
  --csv salidas/caso4_sinc3.csv --plot salidas/caso4_sinc3.png
```

- **Qué pasa:** `AOut2` (cableado a `ENTRADA SINC.`) genera tres pulsos TTL en `0.2`, `0.7` y `1.2 s`. `sinc1` y `sinc2` actualizan `AOut1` a $+2\text{ V}$ y $+3\text{ V}$ mientras el guardado sigue en espera (Figura 7).
- **Inicio del CSV:** al llegar `sinc3` ($t = 1.2\text{ s}$), comienza el registro de `1.5 s` en el `.csv` y `AOut1` ejecuta `sinc3: 0:4.0, 0.7:-2.0`.

```{=latex}
\begin{figure}[H]
\centering
\begin{tikzpicture}[marcofigura,x=3.60cm,y=1.02cm,>=stealth,font=\small]
  % Marco Pista 1: AOut2 / SINC
  \draw[marcopista] (0,5.05) rectangle (3.0,6.35);
  \node[anchor=east,font=\small\bfseries,text=azulUSB] at (-0.12,5.70) {AOut2 / SINC};

  % Marco Pista 2: AOut1 (V)
  \draw[marcopista] (0,1.85) rectangle (3.0,4.70);
  \node[anchor=east,font=\small\bfseries,text=azulUSB] at (-0.12,3.28) {AOut1 (V)};

  % Marco Pista 3: Guardado
  \draw[marcopista,fill=gray!12,draw=gray!65!black,densely dashed]
    (0,0.35) rectangle (1.2,1.50);

  \draw[marcopista,fill=azulUSB!12,draw=azulUSB,thick]
    (1.2,0.35) rectangle (2.7,1.50);
  \node[font=\footnotesize\bfseries,text=azulUSB] at (1.95,0.925)
    {Ventana CSV (\texttt{--dur 1.5} s)};
  \node[anchor=east,font=\small\bfseries,text=azulUSB] at (-0.12,0.925) {Guardado};

  % Lineas guia verticales de los flancos SINC y etiquetas arriba
  \foreach \x/\lab in {0.2/sinc1,0.7/sinc2,1.2/sinc3} {
    \draw[densely dashed,orange!85!black,thick] (\x,0.20) -- (\x,6.62);
    \node[above,fill=orange!15,draw=orange!80!black,rounded corners=2pt,
          inner sep=2.2pt,font=\footnotesize\bfseries,text=orange!85!black]
          at (\x,6.65) {\lab};
  }

  % Etiqueta opaca en Pista 3 (alejada de la linea x=0.2 de sinc1)
  \node[fill=white,draw=gray!60,rounded corners=2pt,inner sep=2.2pt,
        font=\footnotesize\bfseries,text=gray!80!black] at (0.68,0.925)
        {Previo a \texttt{sinc3}};

  % Trazos de Pista 1 (AOut2 / SINC)
  \draw[gray!40,densely dotted] (0,5.32) -- (3.0,5.32);
  \draw[very thick,verdeok]
    (0,5.32) -- (0.2,5.32) -- (0.2,6.08) -- (0.35,6.08) -- (0.35,5.32)
    -- (0.7,5.32) -- (0.7,6.08) -- (0.85,6.08) -- (0.85,5.32)
    -- (1.2,5.32) -- (1.2,6.08) -- (1.35,6.08) -- (1.35,5.32) -- (3.0,5.32);
  \node[fill=white,draw=verdeok!50,rounded corners=2pt,inner sep=2pt,
        font=\footnotesize\bfseries,text=verdeok] at (2.15,5.72)
        {3 pulsos TTL ($0 \to 5$ V)};

  % Trazos de Pista 2 (AOut1) con etiquetas bien separadas de la línea 0 V y de los escalones
  \draw[gray!40,densely dotted] (0,2.90) -- (3.0,2.90);
  \node[right,font=\footnotesize,text=gray!75!black] at (3.03,2.90) {0 V};
  \draw[very thick,violet]
    (0,2.90) -- (0.2,2.90) -- (0.2,3.40) -- (0.7,3.40)
    -- (0.7,3.75) -- (1.2,3.75) -- (1.2,4.15) -- (1.9,4.15)
    -- (1.9,2.10) -- (2.7,2.10) -- (2.7,2.90) -- (3.0,2.90);

  \node[fill=white,draw=violet!45,rounded corners=2pt,inner sep=1.8pt,
        font=\footnotesize\bfseries,text=violet] at (0.45,3.88) {+2 V};
  \node[fill=white,draw=violet!45,rounded corners=2pt,inner sep=1.8pt,
        font=\footnotesize\bfseries,text=violet] at (0.95,4.23) {+3 V};
  \node[fill=white,draw=violet!45,rounded corners=2pt,inner sep=1.8pt,
        font=\footnotesize\bfseries,text=violet] at (1.55,3.48) {+4 V};
  \node[fill=white,draw=violet!45,rounded corners=2pt,inner sep=1.8pt,
        font=\footnotesize\bfseries,text=violet] at (2.30,2.50) {$-$2 V};

  % Eje de tiempo global
  \draw[->,thick] (0,-0.22) -- (3.10,-0.22) node[right,font=\footnotesize\bfseries] {$t$ (s)};
  \foreach \x/\lab in {0/0.0,0.5/0.5,1.0/1.0,1.5/1.5,2.0/2.0,2.5/2.5,3.0/3.0} {
    \draw (\x,-0.11) -- (\x,-0.33);
    \node[below,font=\footnotesize] at (\x,-0.33) {\lab};
  }
\end{tikzpicture}
\caption{Caso 4: \texttt{sinc1} y \texttt{sinc2} actúan sobre \texttt{AOut1} antes del guardado; el \texttt{.csv} registra únicamente la ventana $[1.2, 2.7\text{ s}]$.}
\end{figure}
```

\newpage

## Caso 5 — Colisión de strings y flanco sin acción (regla de ocupación)

```bash
python adq_data.py \
  --canales T,AI3 --dur 2.0 --fs 1000 --guardado inicio \
  --aout1 "sinc1: 0:2.0, 1.2:6.0; sinc2: 0:-4.0" \
  --aout2 "inicio: 0:0, 0.2:5, 0.35:0, 0.9:5, 1.05:0, 1.6:5, 1.75:0" \
  --csv salidas/caso5_colision.csv --plot salidas/caso5_colision.png
```

- **Colisión en `sinc2` ($t = 0.9\text{ s}$):** el string de `sinc1` comenzó en $t = 0.2\text{ s}$ y su último punto está en $\Delta t = 1.2\text{ s}$ ($t = 1.4\text{ s}$). Como `AOut1` sigue ocupado en $t = 0.9\text{ s}$, el bloque `sinc2: 0:-4.0` se omite (Figura 8).
- **Flanco sin acción en `sinc3` ($t = 1.6\text{ s}$):** no hay bloque `sinc3:` para `AOut1`, por lo que `AOut1` mantiene $+6\text{ V}$ y el flanco solo queda anotado en `SINC_flancos`.

```{=latex}
\begin{figure}[H]
\centering
\begin{tikzpicture}[marcofigura,x=4.75cm,y=1.02cm,>=stealth,font=\small]
  % Marco Pista 1: SINC (TTL)
  \draw[marcopista] (0,5.35) rectangle (2.05,6.60);
  \node[anchor=east,font=\small\bfseries,text=azulUSB] at (-0.08,5.98) {SINC (TTL)};

  % Marco Pista 2: Estado de ocupacion de AOut1
  \draw[marcopista] (0,2.70) rectangle (2.05,5.05);
  \node[anchor=east,font=\small\bfseries,text=azulUSB] at (-0.08,3.88) {Estado AOut1};

  % Marco Pista 3: Tension en AOut1 (V)
  \draw[marcopista] (0,0.35) rectangle (2.05,2.40);
  \node[anchor=east,font=\small\bfseries,text=azulUSB] at (-0.08,1.38) {AOut1 (V)};

  % Lineas guia verticales de los tres flancos (dibujadas antes de las cajas opacas)
  \draw[densely dashed,verdeok,thick] (0.2,0.20) -- (0.2,6.88);
  \node[above,fill=verdeok!12,draw=verdeok,rounded corners=2pt,inner sep=2.2pt,
        font=\footnotesize\bfseries,text=verdeok] at (0.2,6.91) {sinc1 (0.2 s)};

  \draw[densely dashed,rojoalerta,thick] (0.9,0.20) -- (0.9,6.88);
  \node[above,fill=rojoalerta!12,draw=rojoalerta,rounded corners=2pt,inner sep=2.2pt,
        font=\footnotesize\bfseries,text=rojoalerta] at (0.9,6.91) {sinc2 (0.9 s)};

  \draw[densely dashed,orange!85!black,thick] (1.6,0.20) -- (1.6,6.88);
  \node[above,fill=orange!15,draw=orange!80!black,rounded corners=2pt,inner sep=2.2pt,
        font=\footnotesize\bfseries,text=orange!85!black] at (1.6,6.91) {sinc3 (1.6 s)};

  % Pista 1: Pulsos SINC
  \draw[gray!40,densely dotted] (0,5.62) -- (2.05,5.62);
  \draw[very thick,verdeok]
    (0,5.62) -- (0.2,5.62) -- (0.2,6.35) -- (0.35,6.35) -- (0.35,5.62)
    -- (0.9,5.62) -- (0.9,6.35) -- (1.05,6.35) -- (1.05,5.62)
    -- (1.6,5.62) -- (1.6,6.35) -- (1.75,6.35) -- (1.75,5.62) -- (2.05,5.62);

  % Pista 2: Bloques de estado dentro del marco 2 con separacion vertical amplia
  \fill[violet!14] (0.2,4.05) rectangle (1.4,4.82);
  \draw[thick,violet] (0.2,4.05) rectangle (1.4,4.82);
  \node[font=\footnotesize\bfseries,text=violet] at (0.8,4.435)
    {Ocupado por \texttt{sinc1} ($0.2 \to 1.4$ s)};

  \node[fill=white,draw=rojoalerta,rounded corners=2pt,inner sep=2.2pt,
        font=\footnotesize\bfseries,text=rojoalerta] at (0.85,3.22)
        {\texttt{sinc2} omitido (canal ocupado)};

  \fill[white] (1.44,3.10) rectangle (2.01,4.68);
  \draw[gray!65,thick,rounded corners=2pt] (1.44,3.10) rectangle (2.01,4.68);
  \node[align=center,font=\footnotesize\bfseries,text=gray!80!black] at (1.725,3.89)
    {Libre\\[2pt](sin \texttt{sinc3})};

  % Pista 3: Tension en AOut1 con etiquetas bien separadas del trazo
  \draw[gray!40,densely dotted] (0,0.65) -- (2.05,0.65);
  \node[right,font=\footnotesize,text=gray!75!black] at (2.07,0.65) {0 V};
  \draw[very thick,violet]
    (0,0.65) -- (0.2,0.65) -- (0.2,1.18) -- (1.4,1.18) -- (1.4,2.02) -- (2.0,2.02) -- (2.0,0.65);
  \node[fill=white,draw=violet!45,rounded corners=2pt,inner sep=1.8pt,
        font=\footnotesize\bfseries,text=violet] at (0.55,1.68) {+2 V};
  \node[fill=white,draw=violet!45,rounded corners=2pt,inner sep=1.8pt,
        font=\footnotesize\bfseries,text=violet] at (1.73,1.32) {+6 V};

  % Eje de tiempo
  \draw[->,thick] (0,-0.22) -- (2.12,-0.22) node[right,font=\footnotesize\bfseries] {$t$ (s)};
  \foreach \x in {0.0,0.2,0.5,0.9,1.4,1.6,2.0} {
    \draw (\x,-0.11) -- (\x,-0.33);
    \node[below,font=\footnotesize] at (\x,-0.33) {\x};
  }
\end{tikzpicture}
\caption{Caso 5: \texttt{sinc2} llega mientras \texttt{AOut1} aún ejecuta el string de \texttt{sinc1} ($0.2\text{ a }1.4\text{ s}$) y se descarta; \texttt{sinc3} se registra sin cambiar la salida.}
\end{figure}
```

\newpage

## Caso 6 — Captura simultánea de los 16 canales (`--canales all --fs auto`)

```bash
python adq_data.py \
  --canales all --dur 2 --fs auto --range alto \
  --csv salidas/caso6_16canales.csv --plot salidas/caso6_16canales.png
```

- **Qué pasa:** `--canales all` selecciona las 16 entradas analógicas (`E1`–`E3`, `I1`–`I3`, `T`, `N`, `AI1`–`AI8`). Con `--fs auto`, la tasa total (~15.6 kHz) se divide en partes iguales (~977 Hz por canal), como resume la Figura 9.
- **Resultado:** en `2 s` se guardan ~1954 filas y 20 columnas sincronizadas en `salidas/caso6_16canales.csv`.

```{=latex}
\begin{figure}[H]
\centering
\begin{tikzpicture}[marcofigura,x=0.91cm,y=0.88cm,>=stealth,font=\small]
  % Sub-marco 1: Reparto automatico de frecuencia
  \draw[marcopista] (-0.25,0.65) rectangle (15.75,5.95);
  \fill[azulUSB!10] (-0.23,5.05) rectangle (15.73,5.93);
  \draw[azulUSB!35] (-0.25,5.05) -- (15.75,5.05);
  \node[anchor=west,font=\small\bfseries,text=azulUSB] at (0.05,5.49)
    {Reparto automático de frecuencia (\texttt{--fs auto}, tasa total $\approx 15.6\text{ kHz}$)};

  % Barras horizontales proporcionales dentro del Sub-marco 1
  \node[anchor=east,font=\footnotesize\bfseries] at (2.8,4.35) {2 canales};
  \fill[azulUSB!75] (3.0,4.05) rectangle (11.0,4.65);
  \node[right,font=\footnotesize\bfseries,text=azulUSB] at (11.18,4.35) {7812 Hz / canal};

  \node[anchor=east,font=\footnotesize\bfseries] at (2.8,3.30) {4 canales};
  \fill[azulUSB!60] (3.0,3.00) rectangle (7.0,3.60);
  \node[right,font=\footnotesize\bfseries,text=azulUSB] at (7.18,3.30) {3906 Hz / canal};

  \node[anchor=east,font=\footnotesize\bfseries] at (2.8,2.25) {8 canales};
  \fill[azulUSB!45] (3.0,1.95) rectangle (5.0,2.55);
  \node[right,font=\footnotesize\bfseries,text=azulUSB] at (5.18,2.25) {1953 Hz / canal};

  \node[anchor=east,font=\footnotesize\bfseries] at (2.8,1.20) {16 (\texttt{all})};
  \fill[verdeok!75] (3.0,0.90) rectangle (4.0,1.50);
  \node[right,font=\footnotesize\bfseries,text=verdeok] at (4.18,1.20) {977 Hz / canal};

  % Sub-marco 2: Estructura de las 20 columnas del CSV
  \draw[marcopista] (-0.25,-2.75) rectangle (15.75,0.30);
  \fill[azulUSB!10] (-0.23,-0.55) rectangle (15.73,0.28);
  \draw[azulUSB!35] (-0.25,-0.55) -- (15.75,-0.55);
  \node[anchor=west,font=\small\bfseries,text=azulUSB] at (0.05,-0.13)
    {Estructura del archivo \texttt{.csv} con \texttt{--canales all} (20 columnas)};

  \draw[thick,azulUSB,fill=grisclaro,rounded corners=2.5pt] (0.00,-2.45) rectangle (1.80,-0.82);
  \node[align=center,font=\footnotesize\bfseries] at (0.90,-1.635)
    {Col. 1\\[2pt]{\scriptsize\ttfamily\bfseries tiempo\_s}};

  \draw[thick,azulUSB,fill=azulUSB!10,rounded corners=2.5pt] (1.96,-2.45) rectangle (5.92,-0.82);
  \node[align=center,font=\footnotesize\bfseries] at (3.94,-1.635)
    {Cols. 2--7 (aisladas)\\[2pt]{\scriptsize\ttfamily\bfseries E1\_V..E3\_V, I1\_A..I3\_A}};

  \draw[thick,azulUSB,fill=azulUSB!10,rounded corners=2.5pt] (6.08,-2.45) rectangle (9.92,-0.82);
  \node[align=center,font=\footnotesize\bfseries] at (8.00,-1.635)
    {Cols. 8--17 (directas)\\[2pt]{\scriptsize\ttfamily\bfseries T\_V, N\_V, AI1\_V..AI8\_V}};

  \draw[thick,verdeok,fill=verdeok!10,rounded corners=2.5pt] (10.08,-2.45) rectangle (15.55,-0.82);
  \node[align=center,font=\footnotesize\bfseries] at (12.815,-1.635)
    {Cols. 18--20 (salidas/SINC)\\[2pt]{\scriptsize\ttfamily\bfseries AOut1\_V, AOut2\_V, SINC\_flancos}};
\end{tikzpicture}
\caption{Caso 6: frecuencia por canal según entradas activas en \texttt{--fs auto} y organización de las 20 columnas del \texttt{.csv}.}
\end{figure}
```

# Archivos de salida

| Archivo | Contenido |
|---|---|
| `.csv` | Columnas `tiempo_s`, canales seleccionados (`E1_V`, `I1_A`, …), `AOut1_V`, `AOut2_V` y `SINC_flancos`. |
| `.png` | Vista rápida con formas de onda, RMS móvil en canales `E`/`I`, salidas analógicas y marcas SINC. |
