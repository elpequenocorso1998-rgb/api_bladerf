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

No hizo falta escribir el bitstream v0.16.0 en flash. La placa sigue con el
**v0.14.0** original y funciona. El trim VCTCXO sigue en su valor de fábrica
`0x1dab`.

---

## Identidad de la placa (verificado)

- **BladeRF 2.0 micro xA9** (301 kLE Artix-7).
- Serial: `4082a5d0f4044f028598bbef4f219023` (USB `2cf0:5250`).
- `get_fpga_size()` = **301** = `BLADERF_FPGA_A9`. ⚠️ La variedad **no** se puede
  deducir del tamaño de flash (16 MB en varias): usar siempre `get_fpga_size()`.
- Firmware FX3 **v2.4.0**, bitstream FPGA **v0.14.0**.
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
2. Mejorar la calidad del audio con un modelo. ⏳ pendiente
3. Cortar un fragmento de una canción de la grabación. ⏳ pendiente

Para (2), con la RTX 4080 disponible, el candidato sigue siendo
`facebookresearch/denoiser`, o `demucs` si interesa separar pistas. Para (3),
`ffmpeg` está instalado.
