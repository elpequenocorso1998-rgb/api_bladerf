# Tutorial: compilar y mejorar el firmware FPGA del bladeRF 2.0 micro xA9

> Documento de aprendizaje. Cada apartado explica **qué se hizo, por qué, y
> cómo repetirlo**. Los datos son medidos en esta máquina, no copiados de un
> manual.

---

## 0. Lo que hay que entender antes de tocar nada

### La placa tiene DOS "firmwares" distintos

Es la confusión número uno y conviene fijarla desde el principio:

| | **FX3** | **FPGA** |
|---|---|---|
| Qué es | Microcontrolador Cypress ARM | Cyclone V 5CEBA9F23C8 |
| Qué hace | Habla USB, carga el FPGA al arrancar | Procesa las muestras |
| Fichero | `.img` | `.rbf` |
| Versión actual | v2.4.0 | v0.14.0 |
| ¿Se puede ladrillar? | **Sí** (pero tiene bootloader de recuperación) | **No** |

**El FPGA es volátil.** No guarda nada al apagar: el FX3 se lo carga desde la
flash en cada arranque. Por eso un bitstream malo **no puede inutilizar la
placa** — cargas otro y ya está. Y `bladeRF-cli -l fichero.rbf` carga **solo a
RAM**, sin tocar la flash: si sale mal, desenchufas y vuelve al anterior.

Esto es lo que hace que experimentar sea seguro. Trabaja siempre con `-l`
mientras pruebas, y solo graba en flash (`-L`) cuando esté verificado.

### Es Altera, no Xilinx

El chip es un **Cyclone V de Intel/Altera**, no un Artix-7 de Xilinx (esto
estaba mal documentado en el CLAUDE.md del proyecto y se ha corregido).

Cómo se comprueba sin mirar la ficha técnica: **los bitstreams son `.rbf`**
(Raw Binary File, formato de Altera). Xilinx usa `.bit`/`.bin`. Además la
propia libbladeRF busca un fichero llamado `hostedxA9.rbf`.

Importa porque determina la herramienta: **Quartus**, no Vivado.

---

## 1. La trampa de la versión de Quartus

Aquí es donde se pierde la tarde si nadie te lo cuenta.

### El síntoma

Con **Quartus Prime Lite 25.1** (la versión actual, que era la instalada) el
build falla así:

```
Error: add_instance nios2 altera_nios2_gen2 : No module type named altera_nios2_gen2.
Error: set_instance_parameter_value nios2 tmr_enabled 0: No module named nios2.
... (200 errores más, todos derivados del primero)
Error: add_connection system_clock.clk_reset nios2.reset: No interface named nios2.reset.
```

### La causa

El diseño del bladeRF lleva dentro un **procesador soft Nios II** (es el que
controla el chip de radio AD9361 por SPI). Altera **retiró el Nios II** y lo
sustituyó por el Nios V (RISC-V).

Lo confirma un fichero del propio Quartus:

```bash
cat /home/javi/altera_lite/25.1std/quartus/common/misc/outdated_ip/altera_nios2_gen2.odip
```
```xml
<outdated_ip tool_name="altera_nios2_gen2" ...>
  <show_eol_icon><ip_version_range>[1.0,23.1]</ip_version_range></show_eol_icon>
</outdated_ip>
```

Ese rango `[1.0, 23.1]` es la respuesta: **el Nios II existió hasta la 23.1**.
De la 24.x en adelante, no está. Y sin él el diseño de Nuand no se puede
generar.

Verificación directa:
```bash
find /home/javi/altera_lite/25.1std -name "altera_nios2_gen2_hw.tcl"
# vacío  -> el componente de Qsys NO existe
```

### La solución

Instalar **Quartus 20.1.1**, que es además la versión sobre la que Nuand tiene
hechos sus ficheros de proyecto. Conviven sin problema: son directorios
distintos.

**Truco importante — no hacen falta 20 GB.** El paquete completo los ocupa,
pero el instalador y los dispositivos van por separado, y solo necesitamos el
Cyclone V:

```bash
base=https://downloads.intel.com/akdlm/software/acdsinst/20.1std.1/720/ib_installers
curl -L -O $base/QuartusLiteSetup-20.1.1.720-linux.run   # 2,08 GB
curl -L -O $base/cyclonev-20.1.1.720.qdz                 # 1,45 GB
```

**3,5 GB en total.** El instalador detecta el `.qdz` si está en la misma
carpeta y lo instala como soporte de dispositivo.

> **Cómo comprobar que una Quartus te sirve**, antes de intentar nada:
> ```bash
> export QUARTUS_ROOTDIR=/ruta/a/quartus
> echo 'foreach f [get_family_list] { puts "$f: [llength [get_part_list -family $f]]" }' > /tmp/d.tcl
> $QUARTUS_ROOTDIR/bin/quartus_sh -t /tmp/d.tcl | grep Cyclone
> ```
> Y que el dispositivo concreto está: busca `5CEBA9F23C8` en
> `get_part_list -family "Cyclone V"`.
>
> Ojo con el nombre: el part real es **`5CEBA9F23C8`**. Si buscas "5CEA9" no
> encuentras nada — falta la letra de subfamilia (`5CE**B**A9`).

---

## 2. Preparar el entorno: las tres rutas del Nios II

Este es el segundo tropiezo. El script de build comprueba herramientas que
están en **tres directorios distintos**, y ninguno se añade solo al PATH:

| Ruta | Qué aporta |
|---|---|
| `nios2eds/bin` | `elf2hex` y utilidades |
| `nios2eds/sdk2/bin` | `nios2-bsp-create-settings` ← **lo que comprueba el script** |
| `nios2eds/bin/gnu/H-x86_64-pc-linux-gnu/bin` | el compilador `nios2-elf-gcc` |

Si falta el segundo, el script aborta con un mensaje que despista bastante:

```
Error: Nios II SDK (nios2eds 'bin' directory) does not appear to be in your PATH.
```

Dice "bin", pero lo que busca (`nios2-bsp-create-settings`) está en `sdk2/bin`.

El fichero de entorno que resuelve las tres — [`vendor/quartus_env.sh`](../../vendor/quartus_env.sh):

```bash
export QUARTUS_ROOTDIR=/home/javi/altera_lite/25.1std/quartus
export QSYS_ROOTDIR=$QUARTUS_ROOTDIR/sopc_builder/bin
export SOPC_KIT_NIOS2=/home/javi/altera_lite/25.1std/nios2eds
export PATH=$QUARTUS_ROOTDIR/bin:$QSYS_ROOTDIR:\
$SOPC_KIT_NIOS2/bin:$SOPC_KIT_NIOS2/sdk2/bin:\
$SOPC_KIT_NIOS2/bin/gnu/H-x86_64-pc-linux-gnu/bin:$PATH
```

Comprobación de que está todo:
```bash
source vendor/quartus_env.sh
for t in quartus_sh qsys-generate nios2-bsp-create-settings nios2-elf-gcc elf2hex; do
  printf "%-28s %s\n" "$t" "$(which $t || echo '*** FALTA ***')"
done
```

---

## 3. Conseguir el código fuente

```bash
git clone --depth 1 https://github.com/Nuand/bladeRF.git vendor/bladeRF
cd vendor/bladeRF && git submodule update --init --recursive
```

Los submódulos **son obligatorios**: `thirdparty/analogdevicesinc/no-OS` trae
el driver del AD9361 que compila dentro del firmware del Nios.

> Cuidado: `git submodule update` hay que lanzarlo **dentro de**
> `vendor/bladeRF`. Si lo lanzas en la raíz del proyecto no hace nada y no
> avisa (receptorFM no tiene submódulos), y el fallo aparece mucho después.

`vendor/` está en `.gitignore`: son ~500 MB de código de terceros.

---

## 4. Anatomía del diseño: por dónde pasan las muestras

Antes de optimizar hay que saber qué hay. Los ficheros que importan:

```
hdl/fpga/platforms/bladerf-micro/vhdl/
├── bladerf-hosted.vhd   (1045 líneas)  nivel superior del diseño "hosted"
├── rx.vhd               ( 444 líneas)  cadena de recepción
├── tx.vhd               ( 284 líneas)  cadena de transmisión
└── bladerf_p.vhd        ( 878 líneas)  tipos y constantes comunes
```

Y los bloques reutilizables ya escritos por Nuand:

```
hdl/fpga/ip/nuand/synthesis/
├── fir_filter.vhd        filtro FIR
├── cordic.vhd            rotación de fase / mezclador
├── nco.vhd               oscilador controlado numéricamente
├── iq_correction.vhd     corrección de DC e desbalance IQ
├── signal_generator.vhd  generador de señal
└── ...
```

### El hallazgo importante

**La cadena de datos es un tubo recto.** No hay procesado ninguno:

```
RX:  AD9361 ──> mux ──> fifo_writer ──> FIFO ──> FX3 ──> USB ──> PC
                 │
                 └─ modos: NORMAL / contador 12b / contador 32b / entropía / loopback

TX:  PC ──> USB ──> FX3 ──> FIFO ──> fifo_reader ──> AD9361
```

Ni filtrado, ni diezmado, ni interpolación, ni corrección de IQ en el camino.
Los bloques DSP (`fir_filter`, `cordic`, `nco`) **existen pero el diseño
`hosted` no los instancia** — los usan otras revisiones (`adsb`, `wlan`).

Esto es una buena noticia: significa que hay margen real de mejora, y que
cualquier cosa que se añada es genuinamente nueva, no una micro-optimización
sobre algo ya afinado.

---

## 5. Lanzar el build

```bash
source vendor/quartus_env.sh
cd vendor/bladeRF/hdl/quartus
./build_bladerf.sh -b bladeRF-micro -r hosted -s A9 -D
```

| Opción | Significado |
|---|---|
| `-b bladeRF-micro` | la placa (la otra es `bladeRF` para la x40/x115) |
| `-r hosted` | la revisión normal (las otras: `adsb`, `foxhunt`, `wlan`) |
| `-s A9` | el tamaño de FPGA — **el nuestro** |
| `-D` | que el directorio de salida no lleve la fecha |
| `-l gen` | *(útil)* solo generar el proyecto, sin sintetizar: valida el toolchain en minutos en vez de horas |

**Consejo de oro:** la primera vez, compila el diseño **oficial sin tocar una
sola línea**. Si eso no sale, cualquier problema posterior es ambiguo — no
sabrás si es tu cambio o el entorno.

---

## 6. Regla de seguridad que ya nos costó cara

En este proyecto ya hubo un desastre por un bitstream incompatible: se flasheó
el v0.16.0 oficial con una libbladeRF 2.5.0 que no lo soportaba, y **la placa
entregaba el 25 % de las muestras sin dar ni un error**. El audio de FM sonaba
acelerado. Los 8 tests de hardware seguían en verde porque **ninguno medía el
caudal**.

De ahí salió el test que ahora es la red de seguridad:

```
tests/test_hardware.py::test_streaming_keeps_up_with_the_requested_sample_rate
```

**Cualquier bitstream propio tiene que pasar ese test antes de darse por
bueno.** Un FPGA que funciona "casi bien" es más peligroso que uno que no
arranca, porque el fallo aparece lejísimos de su origen.


---

## 7. Los bloques nuevos: qué se añadió y por qué

Están en **`fpga/ip/receptorfm/`**, fuera del árbol de Nuand a propósito: así
una actualización del upstream no machaca nada nuestro, ni al revés.

```
fpga/ip/receptorfm/
├── synthesis/
│   ├── receptorfm_dsp_p.vhd    paquete común (tipos, saturación, crecimiento CIC)
│   ├── cic_decimator.vhd       RX: diezmado en fabric
│   ├── cic_interpolator.vhd    TX: interpolación en fabric
│   ├── nco_mixer.vhd           RX+TX: traslación en frecuencia sin retunear
│   └── power_meter.vhd         RX: potencia/pico/saturación en fabric
└── tb/
    └── cic_decimator_tb.vhd
```

### 7.1 `cic_decimator` — RX

**El problema.** Para escuchar un canal de FM de 200 kHz hay que traerse
2 Msps por USB y tirar el 90 % en el PC. El USB acaba siendo el límite de
todo.

**La solución.** Muestrear ancho y entregar estrecho. Se gana además SNR por
procesado: diezmar por R con el filtro adecuado da ~`10·log10(R)` dB. Diezmar
por 32 son **~15 dB gratis**.

**Por qué CIC y no FIR.** El CIC no tiene multiplicadores — solo sumas y
restas. Permite factores de diezmado grandes y **variables en caliente** sin
recalcular coeficientes ni gastar bloques DSP. A cambio su respuesta no es
plana (caída o *droop* hacia el borde de banda), que se corrige luego con un
FIR pequeño trabajando ya al ritmo bajo, que es donde sale barato.

**La estructura y su truco:**

```
entrada ──> N integradores ──> ↓R ──> N peines ──> salida
            (ritmo alto)              (ritmo bajo)
```

Los peines van **después** del diezmado: N restas por muestra de *salida*, no
de entrada.

> **El error clásico del CIC — crecimiento de bits.**
> La ganancia de un CIC es `(R·M)^N`. Si el acumulador no crece
> `N·log2(R·M)` bits, **desborda**. Y lo peligroso es cómo falla: funciona
> perfectamente con señales pequeñas y produce basura con señales grandes.
> O sea, no lo ves hasta que hay una emisora fuerte cerca — exactamente el
> mismo patrón traicionero que la saturación que ya nos mordió tres veces.
>
> Con N=4, M=1, R_MAX=64: crecimiento = 24 bits → acumulador de **40 bits**.

> **Y el segundo error — truncar en vez de saturar.**
> Truncar un valor que desborda **le da la vuelta al signo**: un pico positivo
> se convierte en uno negativo a fondo de escala. Suena y se ve mucho peor que
> un recorte limpio, y destroza la autocorrelación en la que se apoya el
> análisis OFDM. Por eso hay una función `saturate()` en el paquete común.

### 7.2 `nco_mixer` — RX y TX

Traslada la señal en frecuencia multiplicándola por `e^(j2πft)`, usando el NCO
que Nuand **ya tiene escrito** (`nco.vhd`, basado en su CORDIC). No se
reimplementó nada: se instancia el suyo y se añade el multiplicador complejo.

**Por qué importa más de lo que parece.** Hoy, cambiar de frecuencia obliga a
retunear el AD9361: milisegundos, esperar al enganche del sintetizador, y
descartar los primeros bloques. En un barrido de 124 canales de GSM esa
latencia **domina** — la captura real son ~49 s de los 3-4 min que tarda.

Con el mezclador en fabric, dentro del ancho ya capturado te mueves **sin
tocar la radio**: corrección fina de frecuencia, saltar entre canales vecinos
a coste cero, y en TX colocar la señal en un offset arbitrario (o varias
portadoras sumando varios mezcladores).

> **La trampa de la escala.** El NCO entrega seno y coseno en Q15
> (±32767 = ±1,0). El producto de dos Q15 es **Q30**, así que hay que
> desplazar 15 bits para volver a Q15. Olvidarlo da una ganancia de 32768 y
> satura todo al instante.

### 7.3 `power_meter` — RX

**Es el bloque más rentable de todos.** Para saber "¿hay algo en esta
frecuencia?" hoy hay que traerse las muestras por USB y calcular la potencia
en el PC. Es decir: el USB transporta megabytes para producir **un número**
por canal.

Con este bloque el FPGA entrega ese número directamente. El barrido deja de
estar limitado por el USB y pasa a estarlo por la velocidad de retuneo del
AD9361, que es el límite físico real.

**Y también cuenta saturación.** En este proyecto la saturación ha causado el
mismo fallo tres veces (DVB-T, GSM y FM), siempre con la misma firma
desconcertante: **las señales más fuertes son las que dejan de detectarse**,
porque el recorte destruye justo la estructura —autocorrelación, tono puro—
en la que se apoya el detector. Medirlo en hardware, sobre las *mismas*
muestras y a la vez que la potencia, permite que el AGC decida con un dato en
vez de con una estimación hecha sobre otro bloque distinto.

> **Detalle fino:** `abs()` de un `signed` es traicionero. El negativo más
> negativo (−2¹⁵) **no tiene positivo representable** en 16 bits, así que un
> `abs()` ingenuo le da la vuelta al signo. De ahí la función `safe_abs()`.

### 7.4 `cic_interpolator` — TX

El espejo exacto del diezmador. Emitir una señal de 200 kHz mandándola a
2 Msps es **90 % relleno** viajando por USB. Con el interpolador, el PC genera
al ritmo justo y el FPGA la sube.

```
entrada ──> N peines ──> ↑R (ceros) ──> N integradores ──> salida
            (ritmo bajo)                (ritmo alto)
```

Aquí los peines van **antes**, al ritmo bajo, que es donde son baratos. El
relleno con ceros crea las réplicas espectrales y los integradores las filtran.

> **Control de flujo.** Por cada muestra de entrada salen R de salida, así que
> el bloque no puede aceptar otra hasta emitirlas todas: eso es `in_ready`.
> Ignorarlo produce una señal que "casi" está bien y cuyo error es
> dificilísimo de ver en un espectro.

---

## 8. Cómo verificar sin quemar horas de síntesis

Sintetizar para el A9 tarda **un par de horas**. Iterar así es inviable. Hay
tres niveles, de segundos a horas — usa siempre el más barato que detecte tu
tipo de error:

### Nivel 1 — Análisis de tipos con `vcom` (segundos)

Quartus Lite trae **Questa** incluido. `vcom` compila y comprueba tipos sin
necesitar licencia:

```bash
S=fpga/sim; Q=/home/javi/altera_lite/25.1std/questa_fse/bin
cd $S && $Q/vlib work
$Q/vcom -quiet -2008 -work work ../ip/receptorfm/synthesis/receptorfm_dsp_p.vhd
```

Pilla errores reales. En este trabajo cazó dos veces el mismo fallo:

```
Error: Ambiguous type in infix expression;
       ieee.std_logic_1164.STD_ULOGIC_VECTOR or ieee.NUMERIC_STD.UNRESOLVED_SIGNED
```

Causado por escribir `signed('0' & (width-2 downto 0 => '1'))` — un agregado
cuyo tipo el compilador no puede inferir. La forma robusta es construirlo por
desplazamiento, que además no depende del rango de `integer`:

```vhdl
constant MAX_VAL : signed(value'length-1 downto 0) :=
    shift_left(to_signed(1, value'length), width-1) - 1;
```

### Nivel 2 — Modelo dorado bit-exacto en Python (segundos)

**Esta es la técnica que más rinde.** `vsim` necesita licencia (gratuita, pero
hay que registrarse en Altera), así que en vez de simular el VHDL se
**reimplementa el mismo algoritmo en Python con la misma aritmética**: mismo
ancho de acumulador, mismo desbordamiento modular en complemento a dos, mismo
shift, misma saturación.

Ver [`fpga/sim/check_cic.py`](../../fpga/sim/check_cic.py). Verifica tres
cosas que **un visor de ondas no deja ver**:

1. Que salga exactamente una muestra por cada R de entrada.
2. Que la escala sea correcta (un CIC mal escalado satura o se queda sordo).
3. Que el rechazo de alias sea real, que es la razón de poner el filtro.

Resultado medido:

```
ACC_W=40 bits (crecimiento 24), R=8, shift=12
entradas=16384  salidas=2048  esperadas=2048
pico=11351  saturadas=0.00%
tono util 10 kHz: 131.7 dB
alias plegado a 30.0 kHz: 55.2 dB
rechazo = 76.5 dB
```

76,5 dB, que **coincide con el cálculo teórico del CIC** para esa frecuencia
(~77 dB). Eso es lo que da confianza: no que "salga algo", sino que salga el
número que predice la teoría.

> **Cuidado al diseñar el test — casi me la cuela a mí.**
> El primer intento usaba un alias de 240 kHz. Con `fs_out = 250 kHz`, 240 kHz
> se pliega a |240−250| = **10 kHz**... que es justo donde estaba el tono útil.
> La medida daba **0 dB de rechazo**, pero no por falta de filtro: por
> solapamiento de los dos tonos en el mismo bin.
>
> Se arregló poniendo el alias en 280 kHz (se pliega a 30 kHz, lejos), y
> añadiendo al script una comprobación que **aborta si el alias cae cerca del
> tono útil**, para que el test no pueda volver a mentir en silencio.

### Nivel 3 — Síntesis completa (horas)

Solo cuando los dos anteriores están en verde. Y el atajo:

```bash
./build_bladerf.sh -b bladeRF-micro -r hosted -s A9 -l gen   # solo generar
```

`-l gen` valida el toolchain y la elaboración en minutos en vez de horas.

