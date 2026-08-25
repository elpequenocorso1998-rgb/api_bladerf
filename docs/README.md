# Documentación de receptorFM

La guía principal es el [README de la raíz](../README.md): puesta en marcha,
API REST, análisis de señal, emisión y procesado en FPGA. Esto es el índice de
lo que hay aquí dentro.

## `fpga/`

| Documento | Para qué |
|---|---|
| [00-tutorial-fpga.md](fpga/00-tutorial-fpga.md) | Tutorial de FPGA desde cero. **Léelo entero antes de tocar VHDL**: explica los dos errores clásicos del CIC (crecimiento de bits y truncar en vez de saturar) y por qué fallan de forma silenciosa |

El estado y los comandos del trabajo de FPGA están en
[prompts/PROMPT_OPENCODE_FPGA.md](prompts/PROMPT_OPENCODE_FPGA.md).

## `prompts/`

Prompts de continuación para agentes. Están escritos para funcionar aunque el
modelo sea poco capaz: dicen qué está hecho, qué falta y **qué no hay que
volver a investigar**.

| Documento | Alcance |
|---|---|
| [PROMPT_OPENCODE_FPGA.md](prompts/PROMPT_OPENCODE_FPGA.md) | El trabajo de FPGA: toolchain, bloques, vía de control Wishbone, verificación y lo que queda |
| [PROMPT_OPENCODE.txt](prompts/PROMPT_OPENCODE.txt) | El proyecto en general: backend, API, análisis y frontend |

## `research/`

Informes técnicos generados con subagentes (`tools/qwen_subagents.py`), que es
de donde salieron los algoritmos de detección. Son material de referencia, no
documentación del código: describen los estándares, no lo que hay implementado.

| Informe | Tema |
|---|---|
| [01_ofdm_blind.md](research/01_ofdm_blind.md) | Estimación ciega de parámetros OFDM |
| [02_lte_nr.md](research/02_lte_nr.md) | LTE y 5G NR |
| [03_wifi.md](research/03_wifi.md) | WiFi |
| [04_gsm_umts.md](research/04_gsm_umts.md) | GSM y UMTS |
| [05_dvbt_tv.md](research/05_dvbt_tv.md) | DVB-T y televisión digital |
| [06_analog_demod.md](research/06_analog_demod.md) | Demodulación analógica |
| [07_arch_review.md](research/07_arch_review.md) | Revisión de arquitectura |
| [08_band_plan.md](research/08_band_plan.md) | Plan de bandas |

## Dónde está cada cosa

| Busco… | Está en |
|---|---|
| Cómo lanzarlo | [README](../README.md#cómo-lanzarlo) o `make help` |
| Qué endpoints hay | [README · API REST](../README.md#api-rest) o `http://localhost:5000/apidocs/` |
| Estado del hardware y trampas verificadas | [CLAUDE.md](../CLAUDE.md) |
| Por qué el audio de FM sonaba mal | [README · Audio de FM](../README.md#audio-de-fm-dos-fallos-que-sonaban-igual) |
| El DSP dentro del FPGA | [README · Procesado en la FPGA](../README.md#procesado-en-la-fpga) |
| Los bloques VHDL | `fpga/ip/receptorfm/synthesis/` |
| Los modelos dorados | `fpga/sim/check_*.py` |
| Los parches sobre el árbol de Nuand | `fpga/patches/` |
