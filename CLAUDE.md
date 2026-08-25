# receptorFM — Contexto del proyecto y estado del hardware

> **Actualizado el 2026-08-22 por la tarde.** La versión anterior de este
> documento daba la placa por averiada. **Era un diagnóstico equivocado**: la
> BladeRF funciona perfectamente. Abajo se explica por qué se llegó a esa
> conclusión errónea, para que no se repita.

---

## Estado actual: la placa FUNCIONA

Verificado end-to-end el 2026-08-22:

- RX en streaming estable a 2 Msps y 9,142857 Msps sobre **USB 3.0 SuperSpeed**.
- Barrido completo de la banda de FM con emisoras reales (94.9, 100.4, 104.8 MHz…).
- Barrido UHF 21–48 e identificación de un **múltiplex DVB-T real** en el canal
  26 (514 MHz): `Nfft=8192`, guarda 1/32, separación entre subportadoras
  1116,071 Hz frente a los 1116,07 Hz del estándar → **error del 0,0 %**.
- 44 tests en verde, 8 de ellos contra la placa física.

---

## El diagnóstico erróneo anterior (y por qué lo fue)

La sesión previa concluyó que *«el AD9361 nunca bloquea su PLL de referencia»* y
que la placa estaba defectuosa (VCTCXO envejecida, REF PLL roto…). Se llegaron a
barrer los 65536 valores del trim DAC buscando un enganche.

**Las dos pruebas en las que se apoyaba ese diagnóstico no significaban lo que
se creyó:**

### 1. `get_pll_lock_state()` devuelve `False` — y es lo correcto

Esa función **no informa del PLL del AD9361**. Informa del **ADF4002**, que es
el PLL que engancha a una **referencia de reloj externa**. Con la placa
funcionando desde su VCTCXO interno —que es la configuración normal— el ADF4002
está deshabilitado y su lock **debe** leerse como `False`.

Lo confirma la propia salida de `bladeRF-cli -e "print"`:

```
Clock reference: none
Clock input:     Onboard VCTCXO
```

No hay referencia externa, luego no hay nada que enganchar. `False` es el valor
esperado, no un síntoma.

### 2. Los registros `0x294..0x297` del RFIC leídos a cero

Se interpretaron como «sin locks». No son un indicador de salud fiable en este
contexto, y en cualquier caso quedan desmentidos por el hecho de que la placa
captura señales reales de forma reproducible.

### La causa real del fallo: USB 2.0

La placa enumeraba a **480 Mbps (High Speed)** en los puertos que se probaron.
Es un dispositivo SuperSpeed: a USB 2.0 el endpoint bulk IN de muestras responde
NAK indefinidamente, el URB expira y `xhci` acaba reseteando el puerto — que era
exactamente el síntoma observado («los resets solo ocurren al intentar
streaming»).

Al conectarla a un puerto USB 3.0 real (`/sys/bus/usb/devices/2-3/speed` → `5000`)
todo funcionó a la primera, sin tocar firmware, bitstream ni trim.

**Lección:** antes de sospechar del hardware, comprobar `get_device_speed()`.

```bash
python -c "import bladerf; b=bladerf.BladeRF(); print(b.get_device_speed()); b.close()"
# DeviceSpeed.Super  -> bien
# DeviceSpeed.High   -> estás en USB 2.0, el streaming va a fallar
```

### ⚠️ NO flashear FPGA v0.16.0 con esta libbladeRF

Se flasheó v0.16.0 y **hubo que revertirlo**. Medido:

| Bitstream FPGA | Throughput real pedido 2 Msps |
|---|---|
| v0.16.0 | **0,500 Msps — el 25 %** |
| v0.14.0 | **2,000 Msps — el 100 %** |

`libbladeRF 2.5.0` (paquete Ubuntu `0.2023.02-4build1`) no es compatible con
el bitstream v0.16.0. El aviso que aparece al abrir el dispositivo —
*«FPGA version (v0.16.0) is newer than entries in libbladeRF's compatibility
table»*— **no es cosmético**: el hardware entregaba una de cada cuatro
muestras.

Lo peligroso es lo silencioso que fue: no había errores, ni timeouts, y los
8 tests de hardware seguían en verde porque **ninguno medía el caudal**. El
síntoma apareció lejísimos del origen: el audio de FM salía a la cuarta parte
del ritmo y sonaba acelerado y entrecortado, como estática.

Ahora hay un test que lo vigila:
`tests/test_hardware.py::test_streaming_keeps_up_with_the_requested_sample_rate`.

**La placa está en v0.14.0** (revertida y verificada al 100 %). Para poder
usar v0.16.0 habría que actualizar antes libbladeRF: Ubuntu noble solo trae
`0.2023.02`, así que habría que compilarla del fuente de Nuand (la release
más reciente es `2025.10`). No se ha hecho: el sistema funciona.

El trim VCTCXO sigue en su valor de fábrica `0x1dab`, sin tocar.

---

## Identidad de la placa (verificado)

- **BladeRF 2.0 micro xA9** (301 kLE **Cyclone V 5CEA9**, Intel/Altera).
  ⚠️ Versiones anteriores de este documento decían «Artix-7»: es **falso**.
  Artix-7 es de Xilinx. Se comprueba sin dudas por el bitstream: los
  ficheros son `.rbf` (Raw Binary File, formato de Altera); Xilinx usa
  `.bit`/`.bin`. La propia libbladeRF busca `hostedxA9.rbf`.
  Importa porque determina el toolchain: **Quartus**, no Vivado.
- Serial: `4082a5d0f4044f028598bbef4f219023` (USB `2cf0:5250`).
- `get_fpga_size()` = **301** = `BLADERF_FPGA_A9`. ⚠️ La variedad **no** se puede
  deducir del tamaño de flash (16 MB en varias): usar siempre `get_fpga_size()`.
- Firmware FX3 **v2.4.0**, bitstream FPGA **v0.14.0** (v0.16.0 revertido, ver arriba).
- Referencia: VCTCXO interno de 38,4 MHz, trim DAC `0x1dab`.

---

## Entorno

- Linux, kernel 7.0.0-30-generic. GPU RTX 4080, CUDA 13.2.
- Python: conda base `/home/javi/miniconda3` (3.13.11).
- CLI: **`bladeRF-cli`** (no `bladeRF`), de `bladerf 0.2023.02-4build1`.
- Bindings Python: `bladerf` 1.4.0 (**API 2.x, CFFI**), instalados por pip.
- No hace falta ningún módulo de kernel: el 2.0 micro habla por libusb.

---

## API 2.x: lo que hay que saber

Los enums viven en **`bladerf._bladerf`**, no en el paquete raíz:

```python
import bladerf
from bladerf._bladerf import ChannelLayout, Format, GainMode

hasattr(bladerf, "ChannelLayout")   # False  <- error clásico
ChannelLayout.RX_X1                 # 0
ChannelLayout.TX_X1                 # 1
GainMode.Manual                     # 1   (Default = 0 = SlowAttack_AGC)

bladerf.CHANNEL_RX(0)   # 0 = RX1
bladerf.CHANNEL_RX(1)   # 2 = RX2
bladerf.CHANNEL_TX(0)   # 1 = TX1
```

### Trampas verificadas en hardware

| Trampa | Consecuencia |
|---|---|
| `GainMode.Default` **es** `SlowAttack_AGC` | Con AGC activo, `set_gain()` no hace nada. Para ganancia manual: `GainMode.Manual` |
| La ganancia solo se latchea con el módulo habilitado | `set_gain(40)` antes de `enable_module` lee de vuelta 60 |
| `num_transfers` debe ser `< num_buffers` | Si no, `BLADERF_ERR_INVAL` en `sync_config` |
| RX1 y RX2 comparten el sintetizador | Sintonizar uno mueve el otro; la **ganancia sí** es por canal |
| Saturación | Un 4,7 % de muestras saturadas destruye la autocorrelación del prefijo cíclico: las señales *más fuertes* dejan de detectarse |
| Tras cambiar de frecuencia o ganancia | Descartar unos bloques: el primero sale con el ajuste anterior |
| `pkill -f <patrón>` | Mata la propia shell de la herramienta; usar `pkill -x` |
| Bitstream FPGA más nuevo que libbladeRF | Entrega muestras a menor ritmo SIN dar error. Medir siempre el caudal, no solo que "llegan muestras" |
| El discriminador FM devuelve RADIANES | Escalar por una constante fija recorta la salida. Normalizar por `if_rate/(2π)/desviación_máxima` |
| Diezmar sin filtrar antes | Pliega toda la banda encima del canal. Filtrar DESPUÉS no lo arregla |

---

## Estructura del proyecto

Ver [README.md](README.md) para la guía completa de uso, la API y cómo lanzarlo.

```
bladerf-control-center/   La aplicación (Flask + Socket.IO + API REST)
docs/research/            Informes técnicos generados con subagentes
legacy/                   Scripts originales de junio (API 1.x, no funcionan tal cual)
tools/qwen_subagents.py   Orquestador de subagentes vía LiteLLM
```

`opencode.json` contiene una API key en texto plano y está en `.gitignore`.
Se versiona `opencode.example.json`, que lee las credenciales del entorno.

---

## Objetivo original de la tarea

1. Escuchar FM (87,5–108 MHz) con la BladeRF. ✅ funciona
2. Mejorar la calidad del audio con un modelo. ✅ EnCodec (pestaña Estudio · IA)
3. Cortar un fragmento de una canción de la grabación. ✅ /api/ai/segments + /api/ai/cut

Los tres objetivos originales están cumplidos. `demucs`/`speechbrain` NO se
pueden usar: requieren `torchaudio`, que está roto con torch 2.10 en este
entorno (`libtorchaudio.abi3.so` no carga) y se desinstaló a propósito.

## Sesión 2026-08-23: firmware, GSM/2G e interfaz

- **Firmware**: se flasheó v0.16.0 y **se revirtió a v0.14.0**: v0.16.0 con
  esta libbladeRF solo entrega el 25 % de las muestras. Ver arriba.
- **Firmware propio (a medida)**: **SÍ es viable**, al contrario de lo que
  decía la versión anterior de este documento. Se corrigieron tres errores:
  1. *«Requiere licencia de pago»* — **no**. Quartus Prime **Lite** es
     gratuito y soporta el 5CEA9 del xA9. Nuand apunta a la **20.1.1**, que
     es la versión sobre la que están hechos sus ficheros de proyecto.
  2. *«Riesgo de inutilizar la placa sin un programador JTAG»* — **no**. El
     FPGA es volátil: lo carga el FX3 desde flash en cada arranque. Un
     bitstream malo se descarta cargando otro por USB, y `bladeRF-cli -l`
     carga **solo a RAM** sin tocar la flash. Lo que sí puede dejar la placa
     muerta es el firmware **FX3**, y aun eso tiene el bootloader de
     recuperación (`recover <bus> <addr> <fw>`). No hace falta JTAG.
  3. *«Es un proyecto de semanas»* — exagerado para *recompilar* el diseño
     de Nuand sin tocarlo. Lo caro es el diseño propio, no el build.

  Coste real: ~20 GB de descarga, ≥14 GB instalado (hay 86 GB libres) y un
  par de horas de síntesis para un 301 kLE.

  **Pero no es la prioridad.** El FPGA no es el cuello de botella de este
  proyecto: FM, análisis OFDM y barrido GSM están limitados por el USB, por
  la latencia de retuning del AD9361 y por la estructura temporal de la
  propia señal, no por la lógica. Antes de escribir VHDL:
  - Exponer `bladerf_get_quick_tune` / `bladerf_schedule_retune`, que **ya
    están en la libbladeRF instalada** pero **no** en los bindings de
    Python. Es lo que aceleraría de verdad los barridos, sin Quartus.
  - Actualizar libbladeRF a 2025.10 para poder usar el v0.16.0 oficial.
  - Mover el DSP a la GPU (hay una RTX 4080 sin usar).

  Lo único que **solo** se puede hacer en el FPGA: barrido espectral en
  fabric (devolver espectro en vez de IQ, quitando el USB de la ecuación),
  captura disparada por umbral, y canalización para varias emisoras a la vez.

  ⚠️ Cualquier bitstream propio debe mantener la compatibilidad de interfaz
  con la libbladeRF instalada o se reproduce el desastre del v0.16.0 (25 %
  del caudal, en silencio). El test `test_streaming_keeps_up_with_the_
  requested_sample_rate` es la red de seguridad.

- **Detección de GSM (2G)**: `sdr/analyzers/gsm.py`, por el tono FCCH (148
  bits a cero en GMSK = tono puro a +67 708,33 Hz de la portadora).
  Verificado sobre el aire: ARFCN46 de GSM900 (944.2 MHz), confianza
  0,56-0,63, error 0,4-1,0 % frente al valor teórico, repetible. `POST
  /api/gsm/scan` barre una banda completa (124 canales en GSM900, ~3-4 min,
  por eso va en la cola de trabajos). Mismo fallo de saturación que DVB-T:
  a 45 dB la BTS local saturaba al 32 % y desaparecía; se arregló llamando a
  `auto_gain` antes de barrer en vez de confiar en la ganancia guardada.
- **Interfaz**: pestaña «2G · GSM», iconos SVG en línea en todas las
  cabeceras, overlay de atajos de teclado (`?`), barras de señal en la
  cabecera, tokens de color más ricos con profundidad (sombras, glow),
  micro-interacciones en botones.

## Sesión 2026-08-25: DSP dentro del FPGA

- **API y FM verificados**: 85 tests en verde (incluido el de caudal) y una
  grabación real de 10 s a 94,9 MHz analizada: 65 % de energía por debajo de
  300 Hz, caída por encima de 8 kHz, nada por encima de 15 kHz y 35 % de
  modulación de envolvente a 0,5–12 Hz. Es audio real, no estática.
- **Quartus 20.1.1 operativo**, part `5CEBA9F23C8` reconocido. Build base del
  diseño de Nuand **sin tocar**: correcto, 6 min 20 s, 6 % ALMs, timing con
  holgura positiva (setup +0,460 ns).
- **Vía de control Wishbone confirmada de punta a punta**: el `system.h`
  generado define `WISHBONE_MASTER_0_BASE 0x10000000`, y la síntesis del
  diseño base **elimina** el FIFO del `wishbone_master` por falta de
  consumidor — el bus estaba libre, como se suponía.
- **Cadena DSP integrada** en `rx.vhd`, `tx.vhd` y `bladerf-hosted.vhd`, con
  los puertos nuevos por defecto en bypass.
- **Cerrar timing costó cinco iteraciones.** El diseño arrancó en **−8,455 ns**
  de setup. Por orden:
  1. Los cruces de dominio de `receptorfm_ctrl` se cronometraban como si
     fueran síncronos → `set_false_path` a la primera etapa de cada
     sincronizador (idioma que ya usa Nuand). −8,455 → −7,059.
  2. CIC diezmador: peines + desplazamiento variable + saturación en un ciclo
     (14,885 ns contra un reloj de 8 ns) → segmentado. −7,059 → −4,785.
  3. Power meter: `abs` + multiplicación + acumulado de 56 bits → 3 etapas.
     −4,785 → −1,689 → −1,471.
  4. `nco_mixer`: multiplicación compleja + escala + saturación → 2 etapas.
     −1,471 → −0,560.
  5. Interpolador: el restador `interp_act - 1` estaba delante de la cadena de
     peines → precalculado en registro. −0,560 → −0,162. Separar
     desplazamiento de saturación en ambos CIC: → −0,023. **Semilla 2 del
     fitter: +0,211 ns, cierra.**

  ⚠️ El margen es de **0,211 ns y depende de la semilla**. Si se toca algo del
  dominio RX, hay que volver a mirar el timing. Lo correcto a medio plazo es
  seguir segmentando, no depender de la semilla.

### ✅ Resuelto: la cadena de versiones (2026-08-25, tarde)

El 25 % de caudal era una **cadena de dependencias**, no el DSP:

```
HDL v0.16.0 --exige--> firmware FX3 v2.6.0 --y--> libbladeRF >= 2.6
```

La libbladeRF 2.5.0 de Ubuntu no comprobaba el requisito de firmware: abría la
placa sin quejarse y la dejaba al 25 %. La 2.6.1 lo detecta y lo dice.

Lo demostró el bitstream base — Nuand sin una línea nuestra — dando el mismo
25 %.

Estado actual, todo verificado sobre la placa:

| Pieza | Versión |
|---|---|
| libbladeRF | 2.6.1 (de `vendor/bladeRF/host`, en `/usr/local/lib`) |
| bladeRF-cli | 1.10.0 (en `/usr/local/bin`) |
| Firmware FX3 | 2.6.0-git-09c82087 |
| FPGA en flash | v0.16.0 oficial (arranque autónomo) |
| **Caudal** | **100 %** (el test pasa) |

El paquete de Ubuntu sigue instalado y sin tocar; `/usr/local` lo tapa. Para
revertir: borrar los ficheros de `/usr/local` y `ldconfig`.

### Trampas nuevas de esta sesión

| Trampa | Consecuencia |
|---|---|
| `BladeRF.dev` es `struct bladerf *[1]`, no `struct bladerf *` | Cualquier llamada CFFI directa revienta con TypeError. Hay que pasar **`b.dev[0]`**. El prompt de FPGA lo tenía mal |
| `wb_adr` llega como dirección de **palabra** | Los offsets del mapa hay que multiplicarlos por 4. El registro de versión (0x34) responde en el offset 0xD0 |
| `bladerf_device_reset()` recarga el firmware | **No hace falta desenchufar** tras actualizar el FX3 |
| Actualizar el FX3 deja la flash del FPGA obsoleta | fw v2.6.0 **rechaza** un FPGA v0.14.0. Hay que grabar también un FPGA >= v0.16.0 en flash o la placa no abre tras un ciclo de alimentación |
| `build_bladerf.sh` sin `-D` | La salida va a `hostedxA9-<fecha>/`. `hostedxA9/` se queda con un build ANTERIOR. Comparar `md5sum` antes de cargar |

### Pendiente conocido

- **Las escrituras Wishbone no aterrizan.** `bladerf_wishbone_master_write`
  devuelve `rc=0` pero ningún offset cambia el comportamiento del bloque. Las
  lecturas SÍ funcionan (versión 0x00000100, power meter midiendo señal real),
  así que bus, Nios y esclavo están probados. El fallo está en el decodificador
  de escritura del VHDL, que usa `wb_adr(7 downto 2)` sobre una dirección que
  ya es de palabra. Requiere resintetizar.
- **`test_manual_gain_actually_changes_signal_level` falla** con el stack
  nuevo, y falla **también con el bitstream y firmware oficiales**: a ganancia
  0 el nivel medido sale ~6 dB por ENCIMA del de ganancia 20, porque a ganancia
  0 la medida la domina el suelo, no la señal. El control de ganancia funciona:
  barrido de -10 a 60 dB monótono con ~50 dB de recorrido. El umbral de 8 dB
  del test es demasiado fino en el extremo bajo del rango.

### Comparativa medida: nuestro bitstream vs el oficial (2026-08-25)

| Recurso | Oficial | Nuestro |
|---|---:|---:|
| ALMs | 6 766 (6 %) | 9 187 (8 %) |
| Registros | 14 573 | 19 626 |
| DSP | 8 | 13 |
| Margen de setup | +0,460 ns | **+0,211 ns** |

No empeora nada: mismo caudal (100 %), mismos tests (114/115), mismo audio.
Lo único que aporta hoy es el **medidor de potencia por lectura Wishbone**
(con el oficial, una lectura del bus expira: `rc=-6`).

Latencias medidas, que son la base de lo que ganaría cuando las escrituras
funcionen:

| Operación | Medido |
|---|---:|
| Lectura Wishbone de un registro | 151 µs |
| Lectura completa del medidor (5 registros) | 756 µs |
| Retuneo del AD9361 (`set_frequency`) | **9 586 µs** |

Cambiar de canal por NCO en vez de retunear: **10,6× más rápido** por canal
(907 µs vs 9 586 µs). Para los 124 canales de GSM900, 112 ms frente a 1 189 ms
**solo en coste de sintonía** — el barrido real tarda 3–4 min porque manda
todo el IQ al PC, y eso es lo que ataca el medidor de potencia.

⚠️ El medidor **no sustituye** a la detección de FCCH (necesita IQ real). Solo
sirve para descartar rápido los canales vacíos, que son la mayoría.

Mejoras por orden de rendimiento: (1) arreglar el decodificador de escritura,
(2) agrupar lecturas en un registro de estado (756 µs → ~151 µs), (3) seguir
segmentando en vez de fiarse de la semilla del fitter, (4) bajar `R_MAX` de 64
a lo que se use (acumuladores de 40 bits hoy), (5) FCCH en fabric, (6) captura
disparada por umbral, (7) canalizador (se usan 13 de 342 DSP).
