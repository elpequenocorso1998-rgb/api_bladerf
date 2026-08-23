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

**Actualización 2026-08-23**: se flasheó **v0.16.0** en la SPI flash
(`bladeRF-cli -L`), tras verificar tamaño exacto (12 858 972 B) y sha256
contra el publicado por Nuand, y probarlo primero en RAM (`-l`, reversible).
Confirmado arrancando desde flash tras reset: `get_fpga_version()` = v0.16.0,
USB sigue en SuperSpeed, los 8 tests de hardware en verde (incluida la
detección de DVB-T real). El trim VCTCXO sigue en su valor de fábrica
`0x1dab`, sin tocar.

---

## Identidad de la placa (verificado)

- **BladeRF 2.0 micro xA9** (301 kLE Artix-7).
- Serial: `4082a5d0f4044f028598bbef4f219023` (USB `2cf0:5250`).
- `get_fpga_size()` = **301** = `BLADERF_FPGA_A9`. ⚠️ La variedad **no** se puede
  deducir del tamaño de flash (16 MB en varias): usar siempre `get_fpga_size()`.
- Firmware FX3 **v2.4.0**, bitstream FPGA **v0.16.0** (flasheado 2026-08-23, ver arriba).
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

- **Firmware actualizado**: v0.14.0 -> **v0.16.0**, verificado (tamaño exacto
  y sha256 contra Nuand), probado primero en RAM y luego escrito en flash.
  8/8 tests de hardware en verde tras el flasheo. Ver más arriba.
- **Firmware propio (a medida)**: NO es viable en este entorno. No hay
  Quartus Prime instalado ni el árbol HDL de Nuand descargado, y compilar un
  bitstream o firmware FX3 desde cero es un proyecto de semanas con riesgo
  real de inutilizar la placa sin un programador JTAG de recuperación. Se
  aplicó el firmware oficial más reciente en su lugar.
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
