# Parches sobre el árbol de Nuand

`vendor/bladeRF` **no se versiona** (son ~4 GB de terceros). Los cambios que la
integración necesita dentro de ese árbol viven aquí como parche, o se perderían
en cuanto alguien vuelva a clonar.

## Aplicar

```bash
cd /home/javi/Desktop/receptorfm/vendor/bladeRF
git apply /home/javi/Desktop/receptorfm/fpga/patches/0001-receptorfm-dsp-en-fabric.patch
```

## Qué toca

| Fichero | Qué |
|---|---|
| `vhdl/rx.vhd` | Cadena DSP entre el mux y el `fifo_writer`, solo stream 0 |
| `vhdl/tx.vhd` | Cadena entre el `fifo_reader` y `dac_streams`, con el `data_req` gateado |
| `vhdl/bladerf-hosted.vhd` | Instancia de `receptorfm_ctrl` y conducción de `wbm_wb_clk_i`/`rst_i` |
| `bladerf-hosted.qip` | Los `.vhd` propios, más `cordic.vhd` y `nco.vhd` de Nuand (no estaban) |
| `constraints/bladerf.sdc` | `set_false_path` a los cruces de dominio de `receptorfm_ctrl` |

Los bloques DSP en sí **no** están en el parche: viven en
`fpga/ip/receptorfm/synthesis/`, fuera del árbol de Nuand, y el `.qip` los
referencia por ruta relativa.

## Volver atrás

```bash
git checkout -- hdl/
```
