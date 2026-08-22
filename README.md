# receptorFM — BladeRF Control Center

Receptor y analizador de espectro sobre **BladeRF 2.0 micro xA9**, con API REST,
dashboard web y detección automática de estándares de radio (DVB-T, DAB+, LTE,
5G NR, WiFi).

Probado contra la placa real (serial `4082a5d0…`): identifica múltiplex DVB-T
del aire con un error de separación entre subportadoras del **0,0 %**.

---

## Índice

- [Puesta en marcha](#puesta-en-marcha)
- [Cómo lanzarlo](#cómo-lanzarlo)
- [API REST](#api-rest)
- [Análisis de señal: cómo funciona](#análisis-de-señal-cómo-funciona)
- [Emisión (TX)](#emisión-tx)
- [Tests](#tests)
- [Estructura del repo](#estructura-del-repo)
- [Fallos encontrados y corregidos](#fallos-encontrados-y-corregidos)

---

## Puesta en marcha

### 1. Dependencias

```bash
pip install -r bladerf-control-center/requirements.txt
pip install bladerf          # bindings oficiales de Nuand (API 2.x)
```

### 2. Conecta la placa a un puerto **USB 3.0**

Esto no es opcional. En USB 2.0 la placa enumera a 480 Mbps, el endpoint de
muestras responde NAK y el streaming entra en timeout. Comprueba que negocia
SuperSpeed:

```bash
python -c "import bladerf; b=bladerf.BladeRF(); print(b.get_device_speed()); b.close()"
# Debe imprimir: DeviceSpeed.Super
```

Si imprime `DeviceSpeed.High`, cambia de cable **y** de puerto antes de seguir.

---

## Cómo lanzarlo

### Modo simulado (sin hardware)

Levanta la aplicación entera con IQ sintético. Útil para trastear con el
dashboard y la API sin la placa:

```bash
cd bladerf-control-center
python app.py
```

### Con la BladeRF real

```bash
cd bladerf-control-center
SDR_BACKEND=bladerf SDR_FREQ_MHZ=94.9 python app.py
```

Una vez arrancado:

| Qué                | Dónde                          |
|--------------------|--------------------------------|
| Dashboard web      | http://127.0.0.1:5000/         |
| Swagger UI         | http://127.0.0.1:5000/apidocs/ |
| Health check       | http://127.0.0.1:5000/api/health |

### Ejemplo completo: identificar la TDT del aire

```bash
cd bladerf-control-center
SDR_BACKEND=bladerf SDR_SAMPLE_RATE=9142857 SDR_RX_GAIN=35 python app.py &
sleep 12
B=http://127.0.0.1:5000/api

curl -s -X POST $B/rx/agc  -H 'Content-Type: application/json' -d '{"enable":false}'
curl -s -X POST $B/rx/gain -H 'Content-Type: application/json' -d '{"gain":35}'
curl -s -X POST $B/rx/tune -H 'Content-Type: application/json' -d '{"freq":514.0}'
sleep 4
curl -s $B/analyze | python -m json.tool
```

Respuesta real obtenida con este comando:

```json
{
  "center_freq_mhz": 514.0,
  "clipping_fraction": 0.0,
  "rssi_db": -35.21,
  "band": {"name": "DVB-T UHF", "standard": "DVB-T (COFDM)"},
  "detections": [{
    "standard": "DVB-T 8K",
    "confidence": 1.0,
    "details": {
      "n_fft": 8192,
      "guard_fraction_snapped": "1/32",
      "subcarrier_spacing_hz": 1116.071,
      "spacing_error_pct": 0.0,
      "useful_symbol_time_us": 896.0
    }
  }]
}
```

### Variables de entorno

| Variable | Por defecto | Para qué |
|---|---|---|
| `SDR_BACKEND` | `simulated` | `bladerf` para hardware real |
| `SDR_FREQ_MHZ` | `92.2` | Frecuencia inicial de RX |
| `SDR_SAMPLE_RATE` | `1000000` | Muestras/s. Para TDT: `9142857`; WiFi: `20000000` |
| `SDR_RX_GAIN` | `0` | Ganancia RX en dB (solo con AGC apagado) |
| `SDR_RX_AGC` | `false` | AGC del AD9361. **Con AGC la ganancia manual no hace nada** |
| `SDR_API_KEY` | *(vacío)* | Si se define, `/api/*` exige la cabecera `X-API-Key` |
| `SDR_PORT` | `5000` | Puerto del servidor |
| `SDR_TX_OVERRIDE_BANDPLAN` | `false` | Permite TX fuera de las bandas libres (ver [Emisión](#emisión-tx)) |

---

## API REST

Todo está documentado en Swagger (`/apidocs/`). Resumen:

### Estado y espectro

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/api/health` | Comprobación de vida (sin autenticar) |
| `GET` | `/api/status` | Estado completo y telemetría |
| `GET` | `/api/rx/spectrum` | PSD instantánea del canal |

### Recepción

| Método | Ruta | Cuerpo |
|---|---|---|
| `POST` | `/api/rx/tune` | `{"freq": 514.0}` — MHz |
| `POST` | `/api/rx/gain` | `{"gain": 35}` — dB |
| `POST` | `/api/rx/agc` | `{"enable": false}` |
| `POST` | `/api/rx/sample_rate` | `{"sample_rate": 9142857}` |
| `POST` | `/api/rx/squelch` | `{"threshold": -45}` |
| `POST` | `/api/rx/mute` | `{"mute": true}` |
| `POST` | `/api/rx/scan` | `{"enable": true, "min_mhz": 88, "max_mhz": 108, "step_mhz": 0.2}` |
| `GET` | `/api/rx/discovered` | Emisoras encontradas por el escáner |

### Análisis de señal

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/api/analyze` | Identifica el estándar de lo que hay sintonizado |
| `GET` | `/api/bands` | Lista las bandas conocidas |
| `GET` | `/api/bands/channels?band=DVB-T UHF` | Canales de una banda |
| `GET` | `/api/bands/lookup?freq_mhz=514` | A qué banda pertenece una frecuencia y si se puede emitir |

### Emisión

| Método | Ruta | Cuerpo |
|---|---|---|
| `POST` | `/api/tx/tune` | `{"freq": 433.5}` — **sujeto al plan de bandas** |
| `POST` | `/api/tx/state` | `{"enable": true}` |
| `POST` | `/api/tx/gain` | `{"gain": 20}` |
| `POST` | `/api/tx/mode` | `{"mode": "fm_audio"}` |
| `POST` | `/api/tx/play` | `{"file": "cancion.mp3"}` |
| `POST` | `/api/tx/deviation` | `{"deviation": 75000}` |

---

## Análisis de señal: cómo funciona

`GET /api/analyze` no consulta al hardware: trabaja sobre la instantánea que el
hilo de RX va dejando en memoria, así que **analizar nunca interrumpe la
adquisición**.

### 1. ¿Hay OFDM?

En OFDM cada símbolo es `[prefijo cíclico | cuerpo]`, y el prefijo es una copia
literal del final del cuerpo. Eso hace que la señal esté correlada consigo misma
con un retardo **exactamente igual a `Nfft`**. Se calcula la autocorrelación
normalizada de todo el registro por FFT y se busca ese pico.

Detalle que importa: el pico se valida por **prominencia local**, no por altura
sobre el ruido global. Una señal de banda estrecha sobremuestreada (FM: 200 kHz
dentro de una ventana de 2 MHz) está correlada en todos los retardos cortos y
producía falsos positivos — llegó a declarar «5G NR» sobre una emisora de FM.
El prefijo cíclico da un pico *aislado*; una señal suave, no.

### 2. ¿De qué estándar?

El discriminante es la **separación entre subportadoras**, `df = fs / Nfft`.

Se usa esa y no `Nfft` a secas porque `Nfft` depende del sample rate al que
capturemos, mientras que `df` es una propiedad física de la señal emitida: sale
igual sin importar cómo la muestreemos. Es, de hecho, el parámetro que define
cada estándar.

| Estándar | Separación | Comprobado |
|---|---|---|
| DVB-T 8K | 1116,07 Hz | ✅ sobre el aire, error 0,0 % |
| DVB-T 2K | 4464,29 Hz | sintético |
| DAB+ | 1000 Hz | sintético |
| LTE | 15 kHz | sintético |
| 5G NR (mu=1) | 30 kHz | sintético |
| WiFi 802.11a/g/n | 312,5 kHz | sintético |

### 3. Saturación

La respuesta incluye `clipping_fraction`. **Miradlo siempre ante una detección
negativa**: en pruebas reales, un 4,7 % de muestras saturadas bastaba para que
la correlación del prefijo cíclico dejara de encontrar la señal. Los canales
*más fuertes* eran precisamente los que fallaban. Si sale > 0.01, baja la
ganancia.

---

## Emisión (TX)

La BladeRF puede emitir entre 47 MHz y 6 GHz, pero **emitir donde no debes es
ilegal y peligroso**: FM comercial, banda aérea, móviles y TDT son servicios en
uso, algunos críticos.

Por eso `sdr/bandplan.py` marca cada banda con `tx_allowed`, y el motor lo hace
cumplir. Por defecto solo se permite emitir en bandas ISM/SRD y de
radioaficionado (que aun así requieren licencia):

```bash
# Bloqueado:
curl -X POST $B/tx/tune -H 'Content-Type: application/json' -d '{"freq":94.9}'
# {"error": "TX bloqueado: 94.9000 MHz cae en «Broadcast FM» (WFM), donde
#            emitir sin licencia es ilegal y puede interferir servicios en uso."}

# Permitido:
curl -X POST $B/tx/tune -H 'Content-Type: application/json' -d '{"freq":433.5}'
# {"freq_mhz": 433.5, "message": "TX sintonizado a 433.500 MHz"}
```

Si tienes licencia para una banda concreta, puedes levantar la restricción con
`SDR_TX_OVERRIDE_BANDPLAN=true`. Queda registrado en el log en cada uso. La
responsabilidad legal es de quien opera el equipo.

Además: **usa siempre una carga o antena adecuada**. Emitir sin antena puede
dañar la etapa de salida.

---

## Tests

```bash
cd bladerf-control-center

pytest                      # todo (los de hardware se saltan si no hay placa)
pytest -m "not hardware"    # solo los que no necesitan la BladeRF
pytest -m hardware -v       # solo contra la placa real
```

Estado actual: **44 tests, todos en verde** con la placa conectada.

Los tests de `tests/test_hardware.py` corren contra el dispositivo real y cada
uno vigila un fallo concreto que apareció en este proyecto: canal RX correcto,
efecto real de la ganancia, latencia del latch de ganancia, enums del binding, y
la detección de un múltiplex DVB-T del aire.

---

## Estructura del repo

```
receptorfm/
├── bladerf-control-center/     La aplicación
│   ├── app.py                  Punto de entrada (Flask + Socket.IO)
│   ├── config.py               Configuración por variables de entorno
│   ├── api/                    Rutas REST, esquemas pydantic, auth
│   ├── realtime/               Eventos WebSocket
│   ├── sdr/
│   │   ├── hal.py              Backends: BladeRF real y simulado
│   │   ├── engine.py           Motor: hilos, estado, orquestación
│   │   ├── dsp.py              Demodulación FM/AM, espectro
│   │   ├── bandplan.py         Plan de bandas y permisos de TX
│   │   ├── waveforms.py        Generadores de forma de onda para TX
│   │   └── analyzers/          Detección e identificación de estándares
│   │       ├── ofdm.py         Estimación ciega de parámetros OFDM
│   │       └── standards.py    DVB-T / DAB+ / LTE / 5G NR / WiFi
│   ├── tests/                  44 tests, incluidos los de hardware real
│   └── web/                    Dashboard
├── docs/research/              Informes técnicos generados con subagentes
├── legacy/                     Scripts originales de junio (API antigua)
├── tools/qwen_subagents.py     Orquestador de subagentes vía LiteLLM
├── opencode.example.json       Config de opencode SIN la clave
└── CLAUDE.md                   Contexto y diagnóstico del hardware
```

> `opencode.json` está en `.gitignore` porque contiene una API key en texto
> plano. Si lo necesitas, copia `opencode.example.json` y rellena las variables.

---

## Fallos encontrados y corregidos

Todos verificados sobre la placa real, no deducidos leyendo el código.

| # | Fallo | Efecto | Corrección |
|---|---|---|---|
| 1 | El diagnóstico previo daba la placa por averiada («el PLL nunca engancha») | Se creía el hardware roto | `get_pll_lock_state()` informa del **ADF4002**, el PLL de referencia *externa*, que está desenganchado **por diseño** cuando se usa el VCTCXO interno. La placa siempre estuvo bien: el fallo real era USB 2.0 |
| 2 | `constants.py` buscaba `bladerf.ChannelLayout` | Los enums viven en `bladerf._bladerf`; saltaba `AttributeError` y **siempre** caía al mirror local, incluso con hardware real | Importar del submódulo correcto |
| 3 | El backend usaba `CHANNEL_RX(1)` (= RX2) con layout `RX_X1` (= RX1) | Ajustaba ganancia sobre un canal distinto del que entregaba muestras | Usar RX1/TX1 de forma coherente |
| 4 | Nunca se ponía el AD9361 en `GainMode.Manual` | `Default` es `SlowAttack_AGC`: **el control de ganancia no hacía absolutamente nada** | Modo manual explícito + endpoint `/api/rx/agc` |
| 5 | La ganancia se escribía antes de `enable_module` | No se latchea: `set_gain(40)` leía 60 | Reaplicar la ganancia dentro de `enable_rx` |
| 6 | `sync_rx` reasignaba un `bytearray` en cada llamada | Coste inútil a miles de llamadas por segundo | Buffer `int16` preasignado y reutilizado |
| 7 | Ancho de banda analógico fijado a `fs/2` | El filtro no es abrupto: entraba energía por encima de Nyquist | `0.8·fs`, saturado al rango del AD9361 |
| 8 | Falso positivo de OFDM sobre FM | Declaraba «5G NR» sobre una emisora comercial | Validar el pico por **prominencia local** |
| 9 | `Ncp` deducido de la altura del pico | Sesgado a la baja: 158 donde el estándar manda 256 | Medir el **periodo** del símbolo y ajustar a las guardas estándar |
| 10 | Sin límites de emisión | Se podía emitir en cualquier banda | Plan de bandas con `tx_allowed` |
