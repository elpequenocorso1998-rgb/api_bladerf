# Prompt de continuación — trabajo de FPGA en receptorFM

> Pega esto como primer mensaje a la IA que continúe. Está escrito para que
> funcione aunque el modelo sea menos capaz: dice qué está hecho, qué está a
> medias, y **qué NO hay que volver a investigar**.

---

## Contexto

Trabajas en `/home/javi/Desktop/receptorfm`, un receptor SDR sobre una
**bladeRF 2.0 micro xA9** conectada por USB 3.0. El backend (Flask + Socket.IO)
y el frontend (Next.js en Docker) ya funcionan: se escucha FM, se analiza OFDM
(DVB-T verificado sobre el aire) y se barre GSM.

Lee **`CLAUDE.md`** en la raíz antes de nada. Contiene el estado del hardware y
una lista de trampas verificadas en hardware que te ahorrará días.

La tarea actual: **meter procesado dentro del FPGA, para RX y para TX.**

---

## Hechos verificados (NO los vuelvas a investigar)

| Hecho | Detalle |
|---|---|
| FPGA | **Cyclone V `5CEBA9F23C8`** (Intel/Altera). NO es Artix-7. Bitstreams `.rbf`. |
| Toolchain | **Quartus**, no Vivado. |
| Quartus 25.1 | **NO SIRVE.** Altera retiró el Nios II Gen2 (existió hasta la 23.1). El diseño de Nuand lo necesita. |
| Quartus 20.1.1 | La versión buena. Instalador 2,08 GB + `cyclonev-20.1.1.720.qdz` 1,45 GB. **No hacen falta 20 GB.** |
| Entorno | `vendor/quartus_env.sh`. El Nios II necesita **tres** rutas en el PATH (ver tutorial §2). |
| Fuente | `vendor/bladeRF` (clonado, submódulos inicializados). En `.gitignore`. |
| Cadena RX/TX | Es un **tubo recto**. No hay filtrado, diezmado ni corrección IQ. Todo lo que añadas es nuevo. |
| Simulación | `vcom` (Questa, incluido en Quartus) funciona sin licencia. **`vsim` NO**: pide licencia. |
| `ghdl` | No instalado y **no hay sudo**. No pierdas tiempo. |
| Trampa vcom | `señal_std_logic <= booleano` **no compila** («Type error resolving infix expression or as type STD_LOGIC»). Hay que escribir `<= '1' when condición else '0'`. |

### El part number

Es **`5CEBA9F23C8`**. Si buscas `5CEA9` no encuentras nada — falta la letra de
subfamilia. Lo define `hdl/fpga/platforms/bladerf-micro/build/platform.conf`.

### La descarga del instalador (SOLUCIONADO, pero por si acaso)

El `.run` descargado la primera vez estaba **corrupto**: medía 2,081,371,933
bytes y el servidor ofrece **2,076,895,005** (`curl -I` → `Content-Length`).
El instalador fallaba con `Installer payload initialization failed`. Se
re-descargó limpio y verificado: `SIZE_OK 2076895005` en
`vendor/quartus_dl/redownload_run.log`. El `.qdz` siempre fue correcto
(1,446,097,516 bytes, coincide con el servidor).

**Regla: antes de instalar, compara el tamaño local con `Content-Length` del
servidor.** Un `curl -C -` sobre un fichero remoto modificado produce ficheros
de tamaño imposible de adivinar.

### La vía de control host→FPGA (ENCONTRADA, es la clave de todo)

Cómo se configuran los bloques nuevos desde el PC, **sin tocar ni el firmware
Nios ni la libbladeRF**:

```
Python (hal.py)
  → bladerf_wishbone_master_write(dev, offset, val)      [libbladeRF 2.5.0 instalada]
  → paquete 32x32, target NIOS_PKT_32x32_TARGET_WB_MSTR  [protocolo existente]
  → Nios: wishbone_master_write() = IOWR_32DIRECT(WISHBONE_MASTER_0_BASE, offset, val)
  → bus Wishbone (wbm, base 0x10000000)                  [Qsys, nios_system.tcl]
  → receptorfm_ctrl (nuestro esclavo WB)                 [NUEVO, sin Qsys]
  → CDC (handshake toggle) → dominio rx_clock/tx_clock
  → cic / nco / power_meter
```

Detalles verificados:

- La libbladeRF instalada **SÍ exporta** `bladerf_wishbone_master_read/write`
  (comprobado con `nm -D /lib/x86_64-linux-gnu/libbladeRF.so.2`). El header
  `/usr/include/libbladeRF.h` las declara.
- El binding Python instalado (1.4.0, CFFI ABI mode) **no** las expone como
  método de `BladeRF`, PERO el objeto CFFI del `.so` sí:
  ```python
  from bladerf._bladerf import libbladeRF, ffi
  b = bladerf.BladeRF()
  libbladeRF.bladerf_wishbone_master_write(b.dev, 0x0, 0x1234)
  val = ffi.new("uint32_t *")
  libbladeRF.bladerf_wishbone_master_read(b.dev, 0x20, val)
  ```
  La clase `BladeRF` es Python puro y `b.dev` es un `struct bladerf *[1]`
  (puntero C), así que cualquier función del `.so` se puede llamar con él.
- El Nios firma el paquete 32x32 con target `WB_MSTR` y hace
  `IOWR_32DIRECT(WISHBONE_MASTER_0_BASE, addr, data)` — **`addr` es el offset**
  respecto a la base, no la dirección absoluta. NO hay que modificar el
  firmware Nios.
- ⚠️ En `devices.c` esas funciones están dentro de `#ifdef WISHBONE_MASTER_0_BASE`
  ("Temporary hack for bladeRF1 compat"). Si el `system.h` generado por Qsys
  no define la macro, **hacen read/write a la nada y devuelven 0 en silencio**.
  Después del primer build: `grep WISHBONE_MASTER_0_BASE` en el `system.h`
  generado (debe valer `0x10000000`, como lo conecta `nios_system.tcl`).
- ⚠️ En la revisión `hosted` el bus `wbm` **no está conectado a nada** en
  `bladerf-hosted.vhd` (las señales `wbm_wb_*` cuelgan; `wbm_wb_ack_i` queda
  sin conductor). Es libre para nosotros: se conecta a `receptorfm_ctrl` y
  además hay que **conducir** `wbm_wb_clk_i <= sys_clock` y
  `wbm_wb_rst_i <= sys_reset` (el esclavo manda el reloj del bus WB, ver el IP
  `wishbone_master`).

### El NCO de Nuand usa 8192 por vuelta, NO llena el Q15, y el mezclador
### pierde 24 dB si no se escala bien (verificado con modelo dorado)

`nco.vhd`: la fase se acumula módulo 8192 (plegado a ±4096). El CORDIC de
Nuand es de **12 etapas SIN normalización de ganancia** (gana
`1/Πcos(atan(2^-i)) ≈ 1.647`) y el NCO entra al CORDIC con **x=1234, y=0**.
Resultado medido con `fpga/sim/check_nco_mixer.py` (CORDIC modelado etapa a
etapa, bit-exacto):

- Amplitud real del NCO: **2038** sobre 32767 (6,22 % de fondo de escala).
- Con el `shift_right(prod, 15)` que trae `nco_mixer.vhd`, la ganancia es
  **0.062 (−24 dB)**: la señal sale casi muerta.
- Con **shift 11** la ganancia es **0.99219 (−0.068 dB)**: correcto.
- Por tanto: `dphase = round(f_offset / f_sample * 8192)` (el comentario de
  `nco_mixer.vhd` que dice 65536 está mal) Y el shift de escala del mezclador
  debe ser **11**, no 15. Los dos cambios son obligatorios.

Traslación verificada: `dphase=64` mueve un tono de 0 Hz a
`64/8192·fs = 0.0078125·fs` con la amplitud teórica (error <0.1 %).

### Trampa de numpy en esta máquina

`numpy 2.4.1`: `np.fft.rfft` **falla sobre arrays complejos**
(`ufunc 'rfft_n_even' not supported...`). `np.fft.fft` funciona. Los modelos
dorado usan `fft` + `fftfreq`.

### Semántica de `data_v` en la cadena

- RX: el AD9361 entrega I y Q en relojes alternos.
  `adc_streams(i).data_v` (generado en `bladerf-hosted.vhd`,
  `adc_assignment_proc`) es un **pulso de 1 ciclo por par I/Q** — el ritmo real
  de muestreo. Los datos I/Q están presentes cada ciclo, el pulso marca el par
  válido.
- `fifo_writer`: `write_req = OR(data_v)` de los canales habilitados; escribe
  la palabra al FIFO cuando un pulso llega (el MIMO packer agrupa los canales).
  Un `out_valid` de 1 ciclo de nuestro CIC encaja perfectamente.
- TX: `fifo_reader` (estado `READ_SAMPLES`) lee el FIFO **a ritmo de
  `tx_clock`** siempre que `fifo_empty=0` y `in_sample_controls(i).data_req`
  está a 1. No tiene backpressure sobre `out_samples`.

### Bug de ritmo en `cic_interpolator` (CORREGIDO, verificado)

Con `interpolation=R` la versión original del bloque tardaba **R+1 ciclos por
grupo** (1 ciclo para procesar el peine en `busy=0` + R ciclos de salida). La
salida salía a `fs/(R+1)` en vez de `fs/R`: con `R=1` **no era bypass** (2
ciclos por muestra). `fpga/sim/check_cic_interp.py` lo muestra: la réplica
bit-exacta de la versión original mide 2,000 ciclos/muestra con R=1 y 5,000
con R=4.

**Corregido en el VHDL** (solape: en el último ciclo de salida del grupo,
`in_ready` se pone a 1 y si hay entrada nueva se peina en ese mismo ciclo).
Verificado con el mismo modelo: la versión corregida hace **R ciclos por
muestra exactos** (`1 + R·N` ciclos para N muestras), con R=1 es bypass
transparente (salida = entrada con retardo fijo d=4, bit a bit), y —lo más
importante— para la misma secuencia de entradas produce **exactamente las
mismas salidas** que la versión original: el solape es solo de timing.

### Ganancia del interpolador vista desde la tasa baja: R^(N-1), NO R^N

Verificado con `check_cic_interp.py` (contra una referencia float
independiente: peine en tasa baja → relleno de ceros → integradores en
float): con `interpolation=R` y `N_STAGES=N`, una entrada constante A sale
constante **A·R^(N-1)** (M=1). Para R=4, N=4: ganancia 64, no 256. El factor
que falta respecto a R^N lo pone el relleno de ceros (las líneas espectrales
se reparten). Consecuencia para el software: `tx_shift` debe compensar
R^(N-1), y la fórmula del prompt `ceil(N·log2(R·M))` deja margen de sobra
(para R=4, N=4 pide 8 bits = 256 ≥ 64).

---

## Lo que ya está hecho

### Bloques VHDL escritos y **compilando limpios** con `vcom -2008`

`fpga/ip/receptorfm/synthesis/`

| Fichero | Qué hace | Estado |
|---|---|---|
| `receptorfm_dsp_p.vhd` | Paquete: `saturate()`, `cic_growth_bits()` | compila |
| `cic_decimator.vhd` | RX: diezmado en fabric, R variable en caliente | compila + **verificado numéricamente** |
| `cic_interpolator.vhd` | TX: interpolación, con `in_ready` | compila + **verificado numéricamente** — bug R+1 **corregido** (solape) y re-verificado |
| `nco_mixer.vhd` | RX+TX: traslación en frecuencia (usa el `nco`/`cordic` de Nuand) | compila + **verificado numéricamente** — escala corregida a `SCALE_SHIFT=11` (ganancia 0.993) y comentario a 8192 |
| `power_meter.vhd` | RX: potencia + pico + cuenta de saturadas | compila + **verificado numéricamente** |

### Verificación numérica (modelos dorados)

Son **modelos dorados bit-exactos** en Python (misma aritmética modular, mismo
shift, misma saturación). Ejecutar:

```bash
python fpga/sim/check_cic.py          # 76,5 dB de rechazo de alias
python fpga/sim/check_nco_mixer.py    # TODO OK (CORDIC modelado etapa a etapa)
python fpga/sim/check_power_meter.py  # TODO OK (ventana, pico, clips, safe_abs)
python fpga/sim/check_cic_interp.py   # TODO OK (bug R+1, solape, transparencia)
```

Estado actual: **los cuatro en verde** (verificados 2026-08-23).

`check_cic_interp.py` modela **ambas** versiones del interpolador (la
original con el bug y la corregida): muestra el bug R+1 de la original,
verifica el ritmo exacto de la corregida, su transparencia bit a bit con
R=1, y que la corrección no altera la secuencia de salidas. Además compara
el modelo fijo contra una referencia CIC en float (peine → ceros →
integradores): coinciden a ≤1 LSB en todo el tono.

### Documentación

`docs/fpga/00-tutorial-fpga.md` — tutorial completo. **Léelo entero antes de
tocar VHDL**: explica los dos errores clásicos del CIC (crecimiento de bits y
truncar en vez de saturar) y por qué fallan de forma silenciosa.

---

## Estado del trabajo (actualizado 2026-08-23)

### Hecho

1. ✅ Descargas verificadas (`.run` re-descargado, tamaños contra el servidor).
2. ✅ **Vía de control host→FPGA encontrada y trazada completa** (ver
   «Hechos verificados»): `hal.py` → `bladerf_wishbone_master_write` (CFFI
   sobre `b.dev`) → paquete 32x32 target `WB_MSTR` → `IOWR_32DIRECT` del Nios
   → bus `wbm` (cuelga en la revisión hosted: **es libre**) →
   `receptorfm_ctrl` (por escribir).
3. ✅ **Modelos dorados en verde** (2026-08-23):
   - `check_cic.py` → 76,5 dB de rechazo.
   - `check_nco_mixer.py` → TODO OK. Con él se descubrió el bug de ganancia:
     el NCO de Nuand da amplitud 2038 (6,22 % FS) y el shift 15 del VHDL deja
     ganancia 0.062 (−24 dB). **Corrección: shift 11** (ganancia 0.99219).
   - `check_power_meter.py` → TODO OK. Verifica ventana exacta (la muestra que
     cierra entra en el resultado), `safe_abs(-32768)=32767`, umbral de clips
     con `>=` (el valor exacto al umbral cuenta), `window_len=1`.
4. ✅ **Diseño de integración cerrado** (sección «Orden de trabajo»): cadena
   RX `mux(0) → CIC(I) + CIC(Q) → nco_mixer → power_meter(toma) → fifo_writer`;
   cadena TX `fifo_reader(0) → cic_interpolator → nco_mixer → dac_streams(0)`
   con el `data_req(0)` del reader gateado por `in_ready` del interpolador
   (el reader no tiene backpressure). Solo stream 0 (RX1/TX1); el stream 1
   pasa sin tocar. `receptorfm_ctrl.vhd`: esclavo WB a `sys_clock`, mapa de
   registros 0x00–0x34, CDC salida con bit `req` toggled por escritura WB
   (flanco 2FF + captura 3 ciclos después) y CDC entrada con sombras en el
   dominio de datos + `result_req` toggled al latchear.
5. ✅ **`check_cic_interp.py` en verde**: bug R+1 de la versión original
   documentado (2,000 y 5,000 ciclos/muestra para R=1 y R=4) y corrección
   verificada (R ciclos exactos, transparencia bit a bit con R=1, mismas
   salidas que la original, y acuerdo ≤1 LSB con referencia float).
6. ✅ **`nco_mixer.vhd` corregido**: `SCALE_SHIFT = 11` (antes 15, ganancia
   0.062) y comentario a 8192. Compila con `vcom -2008`.
7. ✅ **`cic_interpolator.vhd` corregido**: solape en el último ciclo de
   salida del grupo (`in_ready` alto también ahí; si hay entrada, se peina en
   el mismo ciclo). Compila con `vcom -2008`. Trampa encontrada: la
   asignación de `in_ready` no puede ser booleana a un puerto `std_logic`
   («Type error resolving infix expression or as type STD_LOGIC»); se escribe
   `<= '1' when ... else '0'`.
8. 🔄 **Instalación de Quartus 20.1.1 en curso** (nohup, log en
   `vendor/quartus_dl/install_20.1.log`):
   ```bash
   /home/javi/Desktop/receptorfm/vendor/quartus_dl/QuartusLiteSetup-20.1.1.720-linux.run \
       --mode unattended --installdir /home/javi/altera_lite/20.1 --accept_eula 1
   ```
   Última vez: 11 GB desplegados, `quartus_sh` ya existe, el proceso sigue
   activo (queda el `.qdz` de device data). Al terminar, verificar:
   - `pgrep -f QuartusLiteSetup` → vacío.
   - `quartus_sh -t` con
     `puts [lsearch -all -inline -glob [get_part_list -family "Cyclone V"] "5CEBA9*"]`
     → debe listar `5CEBA9F23C8`.
   - **Actualizar `vendor/quartus_env.sh`** a `/home/javi/altera_lite/20.1`
     (hoy apunta a 25.1std; la 25.1 no se toca, conviven).

### Falta (en orden)

1. **Quartus 20.1.1**: confirmar fin de la instalación, part `5CEBA9F23C8`,
   `vendor/quartus_env.sh` → 20.1.
2. **Build base SIN TOCAR NADA**:
   ```bash
   source vendor/quartus_env.sh
   cd /home/javi/Desktop/receptorfm/vendor/bladeRF/hdl/quartus
   ./build_bladerf.sh -b bladeRF-micro -r hosted -s A9 -l gen   # minutos
   ./build_bladerf.sh -b bladeRF-micro -r hosted -s A9 -D       # horas, nohup
   ```
   (Los bloques corregidos viven ya en `fpga/ip/receptorfm/`, fuera del
   árbol de Nuand; NO se copian a `vendor/bladeRF` mientras el build corra.)
3. **`receptorfm_ctrl.vhd`** en `fpga/ip/receptorfm/synthesis/` (ver diseño
   arriba). Compilar con `vcom -2008`.
4. **Integración en la cadena** (tras el build base): `rx.vhd`, `tx.vhd`,
   `bladerf-hosted.vhd` (instancia del ctrl + conducir `wbm_wb_clk_i/rst_i`) y
   `bladerf-hosted.qip` (añadir los `.vhd` propios). Grep
   `WISHBONE_MASTER_0_BASE` en el `system.h` generado para confirmar que el
   Nios puede escribir por `wbm` (si no define la macro, el target
   `WB_MSTR` hace read/write a la nada).
5. **Rebuild con los cambios** (`-l gen` primero; `-D` cuando el gen pase).
6. **Lado Python** (`bladerf-control-center/sdr/hal.py` + `engine`):
   `wb_read`/`wb_write` vía CFFI, semántica `set_sample_rate(R·tasa_lógica)`
   + `rx_decimation=R`, `scan_gsm` con power meter + saltos de `rx_dphase`.
7. **Hardware**: `bladeRF-cli -l` a RAM, test de caudal, FM real, barrido
    GSM. Solo entonces, si procede, `-L` a flash.

---

## Orden de trabajo y diseño de integración

### 1. Build base SIN TOCAR NADA (primero, siempre)

Si compilas el diseño oficial primero, cualquier fallo posterior es
atribuible a tu cambio. Si no, no sabrás si es tu VHDL o el entorno.

```bash
source vendor/quartus_env.sh   # apuntando a la 20.1
cd /home/javi/Desktop/receptorfm/vendor/bladeRF/hdl/quartus
./build_bladerf.sh -b bladeRF-micro -r hosted -s A9 -l gen   # minutos: valida toolchain
./build_bladerf.sh -b bladeRF-micro -r hosted -s A9 -D       # horas: bitstream real
```

El `-D` tarda horas: lanzar con `nohup` y dejarlo corriendo mientras se hace
el resto (modelos dorados, VHDL de integración escrito de antemano en un
fichero aparte… NO en `vendor/bladeRF` mientras corre el build).

### 2. Modelos dorados (segundos, hacerlos antes de sintetizar nada)

Copiar el patrón de `fpga/sim/check_cic.py` para cada bloque nuevo:

- `check_nco_mixer.py`: con `dphase=0` la salida = entrada (salvo retardo
  fijo); con `dphase=k`, una tono a 0 Hz se traslada a `k/8192·fs`; la
  ganancia es 1 (no 32768): un tono al 70 % de escala sale al 70 %.
- `check_power_meter.py`: ventana exacta de `window_len` muestras,
  `power_sum = Σ(|I|²+|Q|²)` bit-exacto, pico, clips con umbral,
  `safe_abs(-32768) = 32767` (NO −32768 ni wraparound).
- `check_cic_interp.py`: **que muestre el bug R+1** del VHDL actual, y luego
  el VHDL corregido contra el modelo.

### 3. Integración en la cadena

Ficheros a tocar (en `vendor/bladeRF/hdl/fpga/platforms/bladerf-micro/`):

- `vhdl/rx.vhd` — insertar la cadena entre el proceso `rx_mux`
  (`mux_streams`) y `U_fifo_writer`. Solo el **stream 0** (RX1); el stream 1
  pasa sin tocar (los registros del prompt son de un solo juego; los casos de
  uso real usan RX1).
  ```
  mux_streams(0) ─> cic_decimator (I) ─┐
                  └> cic_decimator (Q) ─┴> nco_mixer ─> power_meter (toma) ─> fifo_writer
  ```
  Orden: CIC primero (NCO y power meter trabajan al ritmo bajo, más barato),
  power meter DESPUÉS del NCO (mide la potencia del canal tras mezclar, que es
  la métrica del barrido).
  `in_valid = data_v`; la salida reconstruye `data_i/data_q/data_v` del
  stream 0.

- `vhdl/tx.vhd` — insertar entre `U_fifo_reader` y el puerto `dac_streams`.
  Solo el **stream 0** (TX1).
  ```
  fifo_reader.out_samples(0) ─> cic_interpolator ─> nco_mixer ─> dac_streams(0)
  ```
  El reader no tiene backpressure, así que se **gatea su `data_req`** con el
  `in_ready` del interpolador: dentro de `tx.vhd` se crea
  `reader_controls = dac_controls` con `data_req(0) and= in_ready` y se pasa
  eso al `fifo_reader` en vez de `dac_controls` (sin tocar
  `bladerf-hosted.vhd` por ese lado). Con `interpolation=1` e `in_ready`
  siempre alto, el reader funciona exactamente como hoy.

- `bladerf-hosted.qip` — añadir los `.vhd` de `fpga/ip/receptorfm/synthesis/`
  y el nuevo `receptorfm_ctrl.vhd`.

**Bypass obligatorio:** con `decimation=1`, `interpolation=1`, `dphase=0`,
`shift=0` la cadena se comporta como la de ahora (el CIC con R=1 es
transparencia exacta: integradores y peines se cancelan; el NCO con dphase=0
multiplica por (1,0)). Eso es el camino de vuelta y el A/B contra lo
conocido.

### 4. `receptorfm_ctrl` — el esclavo Wishbone (sin Qsys)

Bloque VHDL nuevo en `fpga/ip/receptorfm/synthesis/`:

- Esclavo WB simple (stb/ack, 1 ciclo de latencia) a `sys_clock` (80 MHz),
  reset `sys_reset`. Se instancia en `bladerf-hosted.vhd` conectando las
  señales `wbm_wb_*` que hoy cuelgan, y conduciendo `wbm_wb_clk_i <= sys_clock`
  y `wbm_wb_rst_i <= sys_reset`.
- Mapa de registros (offset respecto a `0x10000000`, palabras de 32 bits):

  | Offset | Nombre | R/W | Bits |
  |---|---|---|---|
  | 0x00 | rx_decimation | W | [15:0] 1..64 (1=bypass) |
  | 0x04 | rx_shift | W | [7:0] `ceil(N·log2(R·M))` |
  | 0x08 | rx_dphase | W | [15:0] firmado, NCO (8192/vuelta) |
  | 0x0C | pm_window | W | [23:0] muestras por ventana |
  | 0x10 | pm_clip_threshold | W | [15:0] |
  | 0x14 | tx_interpolation | W | [15:0] 1..64 (1=bypass) |
  | 0x18 | tx_shift | W | [7:0] |
  | 0x1C | tx_dphase | W | [15:0] firmado |
  | 0x20 | pm_power_lo | R | [31:0] |
  | 0x24 | pm_power_hi | R | [23:0] |
  | 0x28 | pm_peak | R | [15:0] |
  | 0x2C | pm_clips | R | [23:0] |
  | 0x30 | status | R | [0] resultado nuevo latched, [16:8] minor, [24:16] major |
  | 0x34 | version | R | 0x000100 |

- **CDC salida (sys→data):** cada registro de control lleva un bit `req` que
  se toggla con cada escritura WB. En el dominio de datos se detecta el flanco
  (2 FF) y, 3 ciclos después (el valor ya es estable), se captura el valor
  también 2-FF'd y se actualiza el puerto del bloque DSP. No hace falta
  acknowledge de vuelta: las escrituras WB van espaciadas ≥1 ciclo y cada
  toggle se captura.
- **CDC entrada (data→sys):** al recibir `result_valid` del power_meter, el
  dominio de datos lantea power/peak/clips en sombras y togglea un bit
  `result_req`. El dominio sys detecta el flanco, publica los valores
  (2-FF'd, estables) en los registros de lectura y arma el bit de status.
  El host sondea status, lee, y escribe en un offset de clear si se hace
  necesario.
- Los puertos de control/resultados cruzan a `rx.vhd`/`tx.vhd` por
  señales/ports nuevos (ya sincronizados al llegar).

### 5. Lado Python

`bladerf-control-center/sdr/hal.py`:

```python
from bladerf._bladerf import libbladeRF, ffi

def wb_write(b, offset, val):
    rc = libbladeRF.bladerf_wishbone_master_write(b.dev, offset, val)
    # rc != 0 -> revisar con bladerf_strerror

def wb_read(b, offset):
    val = ffi.new("uint32_t *")
    libbladeRF.bladerf_wishbone_master_read(b.dev, offset, val)
    return val[0]
```


- Semántica de ritmos **CRÍTICA**: con diezmado activo en fabric, la tasa
  lógica que ve el host = `tasa_de_hardware / R`. En `hal.py`:
  `set_sample_rate(R * tasa_lógica)` y luego escribir `rx_decimation=R`.
  El test de caudal (`test_streaming_keeps_up_with_the_requested_sample_rate`)
  se mide con el bypass activo (`decimation=1`), que es el caso que debe
  coincidir bit a bit con el firmware de Nuand.
- `engine.scan_gsm()`: barrer con `power_meter` (una retuneo de banda, luego
  saltos de canal por `rx_dphase` sin tocar la radio): de 3-4 min a segundos.

---

## Reglas que NO puedes saltarte

### ⚠️ 1. Nunca flashes sin probar en RAM

```bash
bladeRF-cli -l mi_bitstream.rbf   # SOLO a RAM. Se va al desenchufar.
bladeRF-cli -L mi_bitstream.rbf   # a FLASH. Solo cuando esté verificado.
```

El FPGA es volátil: **un bitstream malo no puede inutilizar la placa**. Lo que
sí puede matarla es el firmware **FX3**, que no estás tocando. No necesitas
JTAG.

### ⚠️ 2. Mide el CAUDAL, siempre

Este proyecto ya tuvo un desastre exactamente aquí. Se flasheó el FPGA v0.16.0
oficial con una libbladeRF 2.5.0 incompatible y **la placa entregaba el 25 % de
las muestras sin dar ni un error**. Ni timeouts, ni logs. El audio de FM sonaba
acelerado. Los 8 tests de hardware seguían en verde porque **ninguno medía el
caudal**.

Antes de dar por bueno cualquier bitstream:

```bash
cd /home/javi/Desktop/receptorfm/bladerf-control-center
python -m pytest tests/test_hardware.py::test_streaming_keeps_up_with_the_requested_sample_rate -v
```

**Un FPGA que funciona "casi bien" es más peligroso que uno que no arranca**,
porque el síntoma aparece lejísimos del origen.

### ⚠️ 3. Compatibilidad de interfaz con libbladeRF

La instalada es la **2.5.0** (Ubuntu `0.2023.02-4build1`). NO se recompila ni
se actualiza: si cambia el protocolo host↔FPGA o la versión del bitstream, se
reproduce el desastre del punto 2. El bitstream propio debe mantener el
protocolo del v0.14.0 (el mismo que la placa lleva ahora): no tocar el número
de versión del bitstream, ni el formato de los paquetes 32x32, ni el
`command_uart`, ni los magics. La vía de control nueva usa SOLO lo que ya existe
(target `WB_MSTR`, que la libbladeRF 2.5.0 instalada ya habla).

### ⚠️ 4. No comitees `opencode.json`

Contiene una API key en texto plano. Está en `.gitignore`. Se versiona
`opencode.example.json`, que lee del entorno. **Comprueba el diff antes de
cada commit.**

### ⚠️ 5. `cd` con `&&` no persiste en esta shell

Usa **rutas absolutas** siempre. Ya ha causado fallos silenciosos: un
`git submodule update` lanzado en la carpeta equivocada no hace nada y no avisa.

### ⚠️ 6. No toques `vendor/bladeRF` mientras un build esté corriendo

El build lee las fuentes en varias fases (Qsys, síntesis, firmware Nios).
Editar un `.vhd` a mitad de build produce un bitstream híbrido imposible de
depurar. Escribir cambios de antemano en `fpga/ip/receptorfm/` (fuera del
árbol de Nuand) y copiarlos al sitio en el momento exacto.

---

## Cómo verificar (del más barato al más caro)

1. **`vcom`** (segundos) — tipos y sintaxis. Sin licencia.
   ```bash
   Q=/home/javi/altera_lite/20.1/questa_fse/bin   # o la 25.1, vcom funciona en ambas
   cd /home/javi/Desktop/receptorfm/fpga/sim && $Q/vlib work
   $Q/vcom -quiet -2008 -work work ../ip/receptorfm/synthesis/receptorfm_dsp_p.vhd
   ```
   (Compilar primero el paquete, luego `nco.vhd`/`cordic.vhd` de Nuand antes
   que `nco_mixer.vhd`, porque usa `work.nco_p`.)
2. **Modelo dorado en Python** (segundos) — la matemática. Un por bloque nuevo.
3. **`-l gen`** (minutos) — elaboración y toolchain.
4. **Build completo** (horas) — bitstream, recursos y timing.
5. **Hardware** — `-l` a RAM, luego el test de caudal.

> Y cuando diseñes el test, comprueba que el test puede fallar. En el del CIC,
> la primera versión medía 0 dB de rechazo por un solapamiento de tonos, no por
> un fallo del filtro. Un test que no puede distinguir "bien" de "mal" es peor
> que no tener test.

