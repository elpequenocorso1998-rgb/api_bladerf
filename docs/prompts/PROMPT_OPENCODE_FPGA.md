# Prompt de continuación — FPGA de receptorFM (para opencode)

> **Cómo usar esto:** pégalo como primer mensaje. Está escrito para funcionar
> aunque el modelo sea poco capaz: dice qué está hecho, qué falta, **qué NO
> hay que volver a investigar** y los comandos exactos, ya con las rutas
> absolutas de esta máquina.
>
> Última actualización: **2026-08-25**.

---


---

## ✅ El stack ya está alineado (no lo toques)

Esto YA está resuelto. No repitas la investigación:

| Pieza | Versión | Dónde |
|---|---|---|
| libbladeRF | **2.6.1** | `/usr/local/lib` (tapa a la 2.5.0 de Ubuntu) |
| bladeRF-cli | **1.10.0** | `/usr/local/bin` |
| Firmware FX3 | **2.6.0** | en la placa |
| FPGA en flash | **v0.16.0** oficial | arranque autónomo |
| Caudal | **100 %** | el test pasa |

El 25 % era una cadena de versiones: `HDL v0.16.0 → exige fw FX3 v2.6.0 → y
libbladeRF ≥ 2.6`. La 2.5.0 no comprobaba el requisito de firmware y dejaba la
placa al 25 % **sin dar ni un error**.

### Estado del bloque en el FPGA

Con el bitstream propio cargado (`bladeRF-cli -l fpga/bitstreams/hostedxA9-receptorfm-v1.0.rbf`):

- Registro de versión (0x34) → **0x00000100** ✅
- Offsets sin mapear → `0xDEADBEEF` ✅
- Power meter midiendo señal real con RX en marcha ✅
- **Escrituras de control → NO llegan** ❌ ← *esto es lo siguiente que hay que arreglar*

### Lo siguiente: arreglar las escrituras Wishbone

`bladerf_wishbone_master_write` devuelve `rc=0` pero ningún offset de
`0x00..0xFF` cambia nada (comprobado barriendo `pm_window` y midiendo si la
potencia integrada escala: no escala). Las lecturas sí funcionan, así que el
bus, el Nios y el esclavo están probados.

**La sospecha, con fundamento:** `wb_adr` llega como dirección de **palabra**
(el registro 0x34 responde al pedir el offset 0xD0 = 0x34·4). El decodificador
de LECTURA compara el valor completo contra constantes de byte y por eso
acierta. El de ESCRITURA usa `wb_adr(7 downto 2)`, que sobre una dirección ya
de palabra divide otra vez entre 4. Hay que decidir UNA convención y usarla en
los dos sitios.

Cómo comprobar que lo has arreglado, sin adivinar:

```bash
# Escribe pm_window grande y mira si la potencia integrada escala.
# Si no escala, la escritura no ha llegado.
```

## 0. Lee esto antes de tocar nada

```bash
cat /home/javi/Desktop/receptorfm/CLAUDE.md
cat /home/javi/Desktop/receptorfm/docs/fpga/00-tutorial-fpga.md
sed -n '/## Procesado en la FPGA/,/## Estructura del repo/p' /home/javi/Desktop/receptorfm/README.md
```

`CLAUDE.md` tiene una tabla de trampas verificadas **sobre el hardware** que te
ahorrará días. No la ignores porque parezca larga.

---

## 1. Qué es esto

`/home/javi/Desktop/receptorfm` es un receptor SDR sobre una **bladeRF 2.0
micro xA9** por USB 3.0. Backend Flask + Socket.IO, frontend Next.js en Docker.
Escucha FM, analiza OFDM (DVB-T verificado sobre el aire) y barre GSM.

La tarea: **meter DSP dentro del FPGA**, para RX y para TX, controlable desde
Python en caliente.

---

## 2. Hechos verificados — NO los vuelvas a investigar

| Hecho | Detalle |
|---|---|
| FPGA | **Cyclone V `5CEBA9F23C8`**. NO es Artix-7. Bitstreams `.rbf`, no `.bit`. |
| Toolchain | **Quartus**, no Vivado. |
| Quartus 25.1 | **NO SIRVE**: Altera retiró el Nios II Gen2 tras la 23.1 y el diseño de Nuand lo necesita. |
| Quartus 20.1.1 | Instalado en `/home/javi/altera_lite/20.1`. Es la buena. Conviven las dos. |
| `vcom` | Solo está en `/home/javi/altera_lite/25.1std/questa_fse/linux_x86_64/vcom`. **No hay `vcom` en la 20.1.** Funciona sin licencia. |
| `vsim` | **Pide licencia.** No lo intentes. |
| `ghdl` | No instalado y **no hay sudo**. No pierdas tiempo. |
| Duración del build | **~6 minutos**, no horas. La documentación vieja decía horas. |
| `build_bladerf.sh -D` | Significa «el directorio de salida no lleva la fecha». **NO** significa «build completo». El completo es `-l full`, que ya es el defecto. |
| Uso de recursos base | 6 % ALMs, 2 % DSP, 18 % memoria. Sobra sitio de largo. |
| Timing base | setup +0,460 ns, hold +0,193 ns. **Va justo**: si tu lógica alarga el camino crítico, se cae. |

### El part number

Es **`5CEBA9F23C8`**. Si buscas `5CEA9` no encuentras nada: le falta la letra
de subfamilia. Comprobar que Quartus lo conoce:

```bash
cd /home/javi/altera_lite/20.1/quartus/bin
echo 'puts [lsearch -all -inline -glob [get_part_list -family "Cyclone V"] "5CEBA9*"]' > /tmp/part.tcl
./quartus_sh -t /tmp/part.tcl | grep 5CEBA9F23C8
```

### La vía de control host→FPGA (ENCONTRADA Y VERIFICADA)

```
Python (bladerf-control-center/sdr/fpga_ctrl.py)
  → bladerf_wishbone_master_write(dev, offset, val)   [libbladeRF 2.5.0 la exporta]
  → paquete 32x32, target NIOS_PKT_32x32_TARGET_WB_MSTR
  → Nios: IOWR_32DIRECT(WISHBONE_MASTER_0_BASE, offset, val)
  → bus Wishbone (base 0x10000000)
  → receptorfm_ctrl
```

Tres cosas ya comprobadas:

1. La libbladeRF instalada exporta las funciones:
   ```bash
   nm -D /lib/x86_64-linux-gnu/libbladeRF.so.2 | grep wishbone
   ```
2. El `system.h` generado define la macro (sin ella el firmware haría
   read/write **a la nada devolviendo 0 en silencio**):
   ```bash
   grep WISHBONE_MASTER_0_BASE \
     /home/javi/Desktop/receptorfm/vendor/bladeRF/hdl/quartus/work/bladerf-micro-A9-hosted/bladeRF_nios_bsp/system.h
   # -> #define WISHBONE_MASTER_0_BASE 0x10000000
   ```
3. El bus estaba libre: en el build base, la síntesis **elimina** el FIFO del
   `wishbone_master` por no tener consumidor (`Warning (14320): Synthesized
   away node ... wishbone_master_0|dcfifo:U_av2wb|...`).

El binding Python no expone esas funciones como método, pero el objeto CFFI sí,
y `BladeRF.dev` es un puntero C que se les puede pasar tal cual.

### Dos fallos que encontraron los modelos dorados (ya corregidos)

**No los reintroduzcas.** Los dos compilan perfectamente y producen un diseño
que funciona mal *en silencio*.

1. **El NCO acumula fase módulo 8192, NO 65536.** El comentario original decía
   65536. Además su CORDIC de 12 etapas **no normaliza la ganancia** y entra
   con `x=1234, y=0`: la amplitud real es **2038** sobre 32767 (6,2 % del fondo
   de escala). Con `shift_right(prod,15)` el mezclador perdía **24 dB**. El
   shift correcto es **11** (ganancia 0,99219).

2. **El interpolador tardaba R+1 ciclos por grupo, no R.** Con `R=1` no era
   bypass: gastaba 2 ciclos por muestra. Corregido con solape.

3. Y una tercera, de aritmética: la ganancia del interpolador vista desde la
   tasa baja es **R^(N-1)**, no R^N. El relleno de ceros reparte las líneas.

### Trampas de sintaxis VHDL que ya han mordido aquí

- `señal_std_logic <= booleano` **no compila** («Type error resolving infix
  expression or as type STD_LOGIC»). Escribe `<= '1' when cond else '0'`.
- Todas las `signal` de una arquitectura van **antes** del `begin`. No se
  pueden intercalar bloques de declaración entre procesos (es un hábito de C).
  Esto ya rompió `receptorfm_ctrl.vhd` una vez.
- Un contador que se decrementa (`x <= x - 1`) tiene que ser `unsigned`, no
  `std_logic_vector`.

### Trampa de numpy en esta máquina

`numpy 2.4.1`: `np.fft.rfft` **falla sobre arrays complejos**. Usa `np.fft.fft`
+ `fftfreq`. Los modelos dorados ya lo hacen.

---

## 3. Qué está hecho (2026-08-25)

### VHDL — compila limpio con `vcom -2008`

`/home/javi/Desktop/receptorfm/fpga/ip/receptorfm/synthesis/`

| Fichero | Qué hace | Estado |
|---|---|---|
| `receptorfm_dsp_p.vhd` | Paquete: `saturate()`, `cic_growth_bits()` | compila |
| `cic_decimator.vhd` | RX: diezmado, R en caliente | compila + verificado numéricamente |
| `cic_interpolator.vhd` | TX: interpolación, con `in_ready` | compila + verificado; bug R+1 corregido |
| `nco_mixer.vhd` | Traslación en frecuencia | compila + verificado; `SCALE_SHIFT=11` |
| `power_meter.vhd` | Potencia, pico, saturadas | compila + verificado |
| `receptorfm_ctrl.vhd` | Esclavo Wishbone + CDC | compila |
| `receptorfm_rx_chain.vhd` | Envoltorio RX (2×CIC → NCO → power meter) | compila |
| `receptorfm_tx_chain.vhd` | Envoltorio TX (2×CIC → NCO) | compila |

### Modelos dorados — los cuatro en verde

```bash
cd /home/javi/Desktop/receptorfm
python fpga/sim/check_cic.py          # 76,5 dB de rechazo de alias
python fpga/sim/check_nco_mixer.py    # CORDIC modelado etapa a etapa
python fpga/sim/check_power_meter.py  # ventana, pico, clips, safe_abs
python fpga/sim/check_cic_interp.py   # ritmo, transparencia, bug R+1
```

### Integración en el árbol de Nuand — hecha

- `vhdl/rx.vhd` — cadena entre el mux y el `fifo_writer`, **solo stream 0**.
- `vhdl/tx.vhd` — cadena entre el `fifo_reader` y `dac_streams`, **solo stream
  0**, con el `data_req(0)` gateado por `in_ready`.
- `vhdl/bladerf-hosted.vhd` — instancia de `receptorfm_ctrl`, `wbm_wb_clk_i <=
  sys_clock`, `wbm_wb_rst_i <= sys_reset`, y el cableado a `rx`/`tx`.
- `bladerf-hosted.qip` — añadidos los `.vhd` propios **y** `cordic.vhd` +
  `nco.vhd` de Nuand, que no estaban en el qip del diseño hosted.

Todos los puertos nuevos de `rx`/`tx` tienen **valor por defecto = bypass**, así
que si alguien los deja sin conectar el diseño se comporta como el de Nuand.

### Lado Python — hecho

`bladerf-control-center/sdr/fpga_ctrl.py` + `tests/test_fpga_ctrl.py`
(30 tests, en verde, **ninguno necesita la placa**).

```bash
cd /home/javi/Desktop/receptorfm/bladerf-control-center
python -m pytest tests/test_fpga_ctrl.py -q
```

### Bitstream base de referencia — guardado

`fpga/bitstreams/hostedxA9-base-v0.14-ref.rbf` (md5
`56bcaf065a2107c382e1fdf155c863a9`). Es el diseño **oficial sin tocar**,
compilado aquí con la 20.1.1. Es tu A/B y tu vuelta atrás.

---

## 4. Lo que falta, en orden

### Paso 1 — Confirmar el build de integración

```bash
cd /home/javi/Desktop/receptorfm
tail -40 fpga/logs/build_rfm_full.log
grep -cE "^Error|Error \(" fpga/logs/build_rfm_full.log     # tiene que dar 0
grep -A 12 "Fitter Status" fpga/logs/build_rfm_full.log
```

**Comprueba el timing, no solo que compile.** La base tenía +0,460 ns de setup:
hay poco margen.

```bash
grep "Worst-case setup slack" fpga/logs/build_rfm_full.log
# Si sale NEGATIVO, el diseño NO cierra timing y NO se carga en la placa.
```

Si no cierra: la sospecha número uno es el camino combinacional del CIC con
`out_shift` variable. La solución es registrar el shift, no reescribir el
filtro.

### Paso 2 — Cargar **a RAM** y comprobar que la placa sigue viva

```bash
# Para el backend primero: se pelea por el USB.
make stop

RBF=/home/javi/Desktop/receptorfm/vendor/bladeRF/hdl/quartus/hostedxA9/hostedxA9.rbf
bladeRF-cli -l $RBF          # -l = SOLO RAM. Se va al desenchufar.
bladeRF-cli -e "print"       # tiene que responder
```

> ⚠️ **`-l` (RAM) siempre antes que `-L` (flash).** El FPGA es volátil: lo
> carga el FX3 desde flash en cada arranque, así que un bitstream malo **no
> puede inutilizar la placa** y no hace falta JTAG. Lo que sí puede matarla es
> el firmware **FX3**, que no estás tocando.

### Paso 3 — MEDIR EL CAUDAL (el paso que no se salta)

```bash
cd /home/javi/Desktop/receptorfm
python -m pytest bladerf-control-center/tests/test_hardware.py::test_streaming_keeps_up_with_the_requested_sample_rate -v
```

> Este proyecto ya se estrelló exactamente aquí. Se flasheó el FPGA v0.16.0
> oficial sobre una libbladeRF 2.5.0 incompatible y la placa entregó **el 25 %
> de las muestras sin dar ni un error**. Ni timeouts, ni logs. Los 8 tests de
> hardware seguían en verde porque **ninguno medía el caudal**. El síntoma
> apareció lejísimos del origen: el audio de FM sonaba acelerado.
>
> **Un FPGA que funciona *casi* bien es más peligroso que uno que no arranca.**

### Paso 4 — Comprobar que el bloque responde por Wishbone

```bash
cd /home/javi/Desktop/receptorfm/bladerf-control-center
python -c "
import sys; sys.path.insert(0,'.')
import bladerf
from sdr.fpga_ctrl import FpgaControl, REG_VERSION
b = bladerf.BladeRF()
c = FpgaControl(b)
print('version  = 0x%08x' % c.wb_read(REG_VERSION))   # esperado 0x00000100
print('sin mapear = 0x%08x' % c.wb_read(0x80))        # esperado 0xDEADBEEF
print('available =', c.available)
b.close()
"
```

Cómo leer lo que salga:

| Lo que ves | Qué significa |
|---|---|
| `0x00000100` y `0xDEADBEEF` | El bloque está y responde. Sigue. |
| Todo `0x00000000` | El firmware no llega al bus. Revisa `WISHBONE_MASTER_0_BASE` en el `system.h` generado. |
| Excepción de la libbladeRF | La placa no lleva tu bitstream, o `-l` falló. |
| `0xDEADBEEF` **también** en 0x34 | El esclavo está pero no decodifica: mira el ancho de `wb_adr` y si te llega el offset o la dirección absoluta. |

### Paso 5 — A/B del bypass contra lo conocido

Con `decimation=1`, `interpolation=1`, `dphase=0`, `shift=0` la cadena tiene
que comportarse **exactamente** como el diseño de Nuand.

```bash
cd /home/javi/Desktop/receptorfm && make backend
curl -s -X POST -H 'Content-Type: application/json' \
     -d '{"freq":94.9}' http://localhost:5000/api/rx/tune
curl -s -X POST http://localhost:5000/api/rx/autogain
curl -s -X POST -H 'Content-Type: application/json' \
     -d '{"name":"fpga_bypass","max_seconds":10}' http://localhost:5000/api/rec/start
```

Espera 12 s y analiza el WAV (queda en `bladerf-control-center/data/recordings/`).
Un audio de FM real tiene ~65 % de energía por debajo de 300 Hz, cae por encima
de 8 kHz y **no tiene nada** por encima de 15 kHz. Si sale plano en frecuencia,
es estática: algo va mal.

Compara contra el bitstream base:

```bash
bladeRF-cli -l /home/javi/Desktop/receptorfm/fpga/bitstreams/hostedxA9-base-v0.14-ref.rbf
# ... repite la grabación y compara los dos análisis
```

### Paso 6 — Probar el diezmado de verdad

**Semántica de tasas, que es donde se mete la pata:** con diezmado activo, la
tasa que ve el host es `tasa_hardware / R`. Para entregar `f` muestras/s al
host hay que pedirle a la placa `R * f` **y** escribir `rx_decimation = R`. Si
se olvida lo primero, el audio sale a `f/R` y suena lento — el mismo síntoma
que el desastre del v0.16.0, y igual de silencioso.

### Paso 7 — El barrido GSM por NCO

Es el premio gordo: de 3-4 minutos a segundos. Una sola sintonía de banda y
luego saltos de canal escribiendo `rx_dphase`, leyendo el `power_meter` en cada
salto. Sin retunear el AD9361.

### Paso 8 — Solo entonces, flash

```bash
bladeRF-cli -L /home/javi/Desktop/receptorfm/vendor/bladeRF/hdl/quartus/hostedxA9/hostedxA9.rbf
```

Solo después de que los pasos 3, 4, 5 y 6 estén en verde.

---

## 5. Comandos de referencia

### Entorno

```bash
source /home/javi/Desktop/receptorfm/vendor/quartus_env.sh
quartus_sh --version      # 20.1.1 Build 720
```

El Nios II necesita **tres** rutas distintas en el `PATH` (`nios2eds/bin`,
`nios2eds/sdk2/bin` y el compilador en `bin/gnu/H-x86_64-pc-linux-gnu/bin`).
`quartus_env.sh` ya las pone.

### Build

```bash
source /home/javi/Desktop/receptorfm/vendor/quartus_env.sh
cd /home/javi/Desktop/receptorfm/vendor/bladeRF/hdl/quartus

./build_bladerf.sh -b bladeRF-micro -r hosted -s A9 -l gen   # ~1 min, valida toolchain
./build_bladerf.sh -b bladeRF-micro -r hosted -s A9          # ~6 min, bitstream
```

Salida: `vendor/bladeRF/hdl/quartus/hostedxA9-<fecha>/hostedxA9.rbf`.

⚠️ Con `-D` va a `hostedxA9/` **sin** fecha. Sin `-D` ese directorio se queda
con el bitstream de un build ANTERIOR, y es facilísimo cargar el equivocado:
ya pasó aquí. Compara siempre el `md5sum` antes de cargar.

### Compilar VHDL sin sintetizar (segundos)

```bash
Q=/home/javi/altera_lite/25.1std/questa_fse/linux_x86_64
IP=/home/javi/Desktop/receptorfm/fpga/ip/receptorfm/synthesis
NU=/home/javi/Desktop/receptorfm/vendor/bladeRF/hdl/fpga/ip/nuand/synthesis

cd /home/javi/Desktop/receptorfm/fpga/sim
rm -rf work && $Q/vlib work
for f in $NU/cordic.vhd $NU/nco.vhd $IP/receptorfm_dsp_p.vhd \
         $IP/cic_decimator.vhd $IP/cic_interpolator.vhd $IP/nco_mixer.vhd \
         $IP/power_meter.vhd $IP/receptorfm_ctrl.vhd \
         $IP/receptorfm_rx_chain.vhd $IP/receptorfm_tx_chain.vhd; do
    $Q/vcom -quiet -2008 -work work $f || break
done
```

**El orden importa:** el paquete primero, y `cordic`/`nco` antes que
`nco_mixer` (usa `work.nco_p`).

### Tests

```bash
cd /home/javi/Desktop/receptorfm
python -m pytest bladerf-control-center/tests/ -q            # 115, todos en verde
python -m pytest bladerf-control-center/tests/ -q -m "not hardware"
```

Los de hardware necesitan que **el backend esté parado** (`make stop`): se
pelean por el USB.

---

## 6. Reglas que no puedes saltarte

1. **Nunca `-L` (flash) sin haber probado con `-l` (RAM).**
2. **Mide el caudal** antes de dar por bueno ningún bitstream. Ver paso 3.
3. **No cambies el protocolo host↔FPGA.** La libbladeRF instalada es la 2.5.0 y
   no se recompila. No toques el número de versión del bitstream, ni el formato
   de los paquetes 32x32, ni el `command_uart`, ni los magics.
4. **No edites `vendor/bladeRF` mientras un build corre.** Lee las fuentes en
   varias fases; un `.vhd` editado a medias da un bitstream híbrido imposible
   de depurar.
5. **No comitees `opencode.json`** (lleva una API key en texto plano; está en
   `.gitignore`). Revisa el diff antes de cada commit.
6. **`cd` con `&&` no persiste en esta shell.** Usa rutas absolutas siempre. Ya
   causó un fallo silencioso: un `git submodule update` en la carpeta
   equivocada que no hizo nada y no avisó.
7. **Comprueba `get_device_speed()` antes de sospechar del hardware.** En USB
   2.0 el streaming falla siempre, y una sesión entera se perdió creyendo que
   la placa estaba rota.

---

## 7. Cómo verificar, de lo barato a lo caro

| Paso | Coste | Qué caza |
|---|---|---|
| `vcom -2008` | segundos | tipos y sintaxis |
| Modelo dorado en Python | segundos | la matemática |
| `-l gen` | ~1 min | toolchain y elaboración |
| Build completo | ~6 min | recursos y **timing** |
| `bladeRF-cli -l` a RAM | minutos | el hardware de verdad |
| Test de caudal | minutos | el fallo que no da error |

> Cuando diseñes un test, **comprueba que el test puede fallar**. En el del
> CIC, la primera versión medía 0 dB de rechazo por un solapamiento de tonos,
> no por un fallo del filtro. Un test que no distingue «bien» de «mal» es peor
> que no tener test.

---

## 8. Si algo va mal: vuelta atrás

```bash
# 1. Desenchufa y vuelve a enchufar la placa: el FPGA es volátil y vuelve
#    al bitstream de la flash (v0.14.0 oficial).

# 2. O carga el de referencia a RAM:
bladeRF-cli -l /home/javi/Desktop/receptorfm/fpga/bitstreams/hostedxA9-base-v0.14-ref.rbf

# 3. El código: los puertos nuevos de rx/tx tienen defecto = bypass, así que
#    basta con no escribir ningún registro para que la cadena sea transparente.
python -c "
import sys; sys.path.insert(0,'/home/javi/Desktop/receptorfm/bladerf-control-center')
import bladerf; from sdr.fpga_ctrl import FpgaControl
b=bladerf.BladeRF(); FpgaControl(b).bypass(); b.close()"

# 4. El árbol de Nuand no está versionado. Para volver al diseño oficial:
cd /home/javi/Desktop/receptorfm/vendor/bladeRF && git checkout -- hdl/
```
