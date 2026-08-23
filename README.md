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
- [Frontend (Next.js)](#frontend-nextjs)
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
| Dashboard clásico  | http://127.0.0.1:5000/         |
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

## Frontend (Next.js)

La interfaz actual vive en `frontend/`: una aplicación **Next.js 15 + React
19** que llama al backend **directamente desde el navegador** — el contenedor
Docker solo sirve la app, no hace de proxy (por eso el backend habilita CORS
en `/api/*`). El backend sigue sirviendo su dashboard clásico en
`http://localhost:5000/`, y ese sigue funcionando en paralelo.

Para levantar todo junto:

```bash
make run       # backend (host) + frontend (Docker) → http://localhost:3000
make status    # comprueba que ambos están arriba
make stop      # para todo
```

`make run` hace un `docker compose up -d --build`. Solo el frontend va en
Docker: el backend necesita acceso USB directo a la BladeRF, y pasar el
dispositivo a un contenedor se rompe cada vez que la placa se reenumera
(que es justo lo que pasa al cambiar de sample rate).

### Paneles

| Panel                | Qué hace                                                                                                                                     |
|----------------------|----------------------------------------------------------------------------------------------------------------------------------------------|
| Espectro + cascada   | PSD e histórico en `<canvas>`, refresco cada 250 ms. **Clic para sintonizar**, rueda para desplazar (Shift = 1 MHz), lectura de frecuencia y nivel al pasar el cursor, marcador de pico, línea de squelch y retención de pico |
| Control de recepción | Frecuencia, ganancia manual o AGC, sample rate con presets por estándar (FM, DVB-T, DAB+, LTE, WiFi), squelch, mute y escáner FM (88–108 MHz) |
| Análisis de señal    | Identifica el estándar de lo sintonizado (OFDM) con el error (%) de la separación entre subportadoras respecto al estándar                    |
| Plan de bandas       | Banda → canal → clic y sintoniza; muestra si en la banda elegida el TX está permitido o bloqueado                                             |
| Emisión (TX)         | Frecuencia con verificación de banda obligatoria antes de emitir, ganancia TX, modo, desviación FM y aviso legal permanente                   |
| Audio RX             | Reproducir/pausar el audio demodulado que llega por Socket.IO, con volumen, nivel (dBFS) y estado de squelch                                  |
| Emisoras encontradas | Lo que ha encontrado el escáner, ordenado por RSSI; clic sintoniza y «Limpiar lista»                                                          |

### Configuración

`NEXT_PUBLIC_API_URL` — la URL a la que el navegador llama al backend. Por
defecto: `http://localhost:5000`.

Es un **build-arg**, no una variable en tiempo de ejecución: por el prefijo
`NEXT_PUBLIC_`, Next.js incrusta el valor en el bundle JS en el momento del
build. Cambiarla **exige reconstruir la imagen**; reiniciar el contenedor no
cambia nada:

```bash
NEXT_PUBLIC_API_URL=http://192.168.1.50:5000 make run
```

Hay que fijarla cuando el dashboard se abre desde otra máquina: desde allí,
`localhost` es esa otra máquina, no el host de la SDR.

### Desarrollo

Sin Docker, directamente en el host:

```bash
cd frontend
npm install
npm run dev     # servidor de desarrollo en :3000 (con recarga en caliente)
npm test        # vitest
npm run build   # build de producción (lo que corre en la imagen Docker)
```

`npm run dev` habla con el backend en `http://localhost:5000` si este está
arrancado en el mismo host.

### Solución de problemas

- **«No llega audio»** en Audio RX. Con el mute activo el backend no emite
  frames de audio en absoluto (ni siquiera ceros), así que el volumen no va a
  traerlo de vuelta. Revisa «Silenciar» en el panel de control de recepción
  (Audio RX muestra un aviso mientras el mute está activo) y el estado de
  squelch: «squelch: sin señal» quiere decir que el nivel está por debajo del
  umbral — baja el squelch o sube la ganancia.
- **«sin conexión» en la cabecera**: el backend no está arriba o el navegador
  no alcanza `NEXT_PUBLIC_API_URL`. Desde el host:
  `curl http://localhost:5000/api/health`.
- **El contenedor no necesita alcanzar al backend.** Quien llama es el
  navegador, no el contenedor. Si la página carga pero no hay datos, el
  problema está entre navegador y backend, no en el contenedor.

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
| `POST` | `/api/rx/autogain` | `{}` o `{"target_dbfs": -20}` — busca la ganancia óptima |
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

### Ganancia automática

`POST /api/rx/autogain` (botón «Ganancia automática» en la pestaña Recepción)
busca el nivel que mejor aprovecha el ADC sin saturar.

Existe porque acertar a mano es incómodo y fallar es silencioso: pasarse
satura y el análisis deja de ver las señales *más fuertes*; quedarse corto
deja sin SNR. La ventana buena es estrecha. Ejemplo real sobre una emisora
local partiendo de 60 dB:

| Paso | Ganancia | Nivel | Saturación |
|------|----------|-------|------------|
| 1 | 60 dB | −2,97 dBFS | 4,30 % |
| 2 | 43 dB | −14,00 dBFS | 0,18 % |
| 3 | **37 dB** | **−20,03 dBFS** | **0,00 %** |

Requiere el AGC desactivado: con el AGC activo manda el AD9361 y cualquier
ganancia que escribas se ignora.

---

## Audio de FM: dos fallos que sonaban igual

Si la radio suena a estática, hay dos causas distintas ya corregidas y
vigiladas por tests. Merece la pena conocerlas porque el síntoma es el mismo:

### 1. La salida del demodulador se recortaba (76,6 % de las muestras)

El discriminador FM devuelve **radianes por muestra** (hasta ±2,36 rad para
los 75 kHz de desviación de FM comercial). El código escalaba esa salida por
una constante fija `× 5`, lo que daba picos de ±12 cuando el rango útil que
admite el PCM16 del navegador es ±1. Resultado: el **76,6 %** de las muestras
se recortaba. Eso no suena a música, suena a distorsión constante.

Ahora la escala es física: `radianes → Hz de desviación → fracción de los
75 kHz máximos`. Recorte medido sobre FM real: **0,05 %**.

Además, el diezmado se hacía **sin filtro antialias**: a 2 Msps diezmando por
10, todo lo que había entre ±1 MHz (otras emisoras incluidas) se plegaba
sobre el canal deseado. Filtrar antes mejora 6,6 dB el piloto de 19 kHz.

### 2. El firmware entregaba solo el 25 % de las muestras

Ver [CLAUDE.md](CLAUDE.md): el bitstream de FPGA v0.16.0 con `libbladeRF
2.5.0` entrega **0,500 Msps de los 2 Msps pedidos**, sin dar ningún error. El
audio salía a la cuarta parte del ritmo y **sonaba acelerado**. Revertido a
v0.14.0.

La lección: *«llegan muestras»* no es lo mismo que *«llegan al ritmo
correcto»*. Ahora hay un test que mide el caudal
(`test_streaming_keeps_up_with_the_requested_sample_rate`).

---

## 2G · GSM

Pestaña «2G · GSM». Detecta BTS activas por el tono FCCH (Frequency
Correction Burst): 148 bits a cero en GMSK producen un tono puro a
**+67,7 kHz** de la portadora (`symbol_rate/4`, con `symbol_rate =
1625000/6` sps, exacto de la especificación) — la misma firma que usa
cualquier móvil para engancharse.

Verificado sobre el aire: **ARFCN46 de GSM900 (944.2 MHz)** da confianza
0,56-0,63 en capturas independientes, con un error de solo 0,4-1,0 % frente
al desplazamiento teórico. Un canal vacío da fracción de tono 0,03; una
portadora modulada (voz/datos, no FCCH) no produce un tono constante y
tampoco dispara el detector.

### El mismo fallo de saturación, otra vez

Igual que con DVB-T: a una ganancia inadecuada, la BTS local **satura al
32 %** y la detección desaparece por completo — el canal más fuerte es el
que se pierde. `POST /api/gsm/scan` no confía en la ganancia que hubiera
guardada: sintoniza el centro de la banda y llama a `auto_gain` antes de
barrer. Verificado partiendo deliberadamente de una ganancia mala (45 dB,
32 % de saturación): `auto_gain` la corrigió a 39 dB y el barrido volvió a
encontrar la BTS.

### Por qué es un trabajo en segundo plano

Un barrido completo de GSM900 (124 ARFCN) retunea canal a canal y espera
~390 ms de IQ en cada uno para que la ventana deslizante pueda ver una
ráfaga FCCH entera: **~3-4 minutos**. Va por la misma cola de trabajos que
las tareas de IA (`POST /api/gsm/scan` responde 202 con un id; el frontend
sondea `/api/ai/jobs/<id>`), no como una petición HTTP bloqueante.

### Endpoint

| Método | Ruta | Qué hace |
|---|---|---|
| `POST` | `/api/gsm/scan?band=GSM900` | Encola el barrido. `band`: `GSM900` o `DCS1800` |

---

## Estudio: grabación y modelos de IA

Pestaña «Estudio · IA». Graba el audio demodulado y lo procesa con modelos de
Hugging Face que corren en la GPU local. Cierra los objetivos originales del
proyecto: escuchar FM, mejorar el audio con un modelo y cortar una canción.

### Modelos

Medidos en una RTX 4080 sobre **25 s de FM real (94.9 MHz)**:

| Modelo | Para qué | Carga | VRAM | Resultado real |
|---|---|---|---|---|
| `MIT/ast-finetuned-audioset` | Etiquetar el audio (527 clases) | ~9 s | 0,4 GB | `Music 0.617` — correcto |
| `openai/whisper-small` | Transcribir voz | ~16 s | 0,5 GB | 9,4 s por 25 s de audio |
| `facebook/encodec_24khz` | Limpiar/restaurar | ~8 s | 0,1 GB | +1,3 dB de SNR; 5,2 s |

Se cargan de forma perezosa y se quedan en memoria: la primera llamada a cada
modelo paga la carga, las siguientes no.

### Whisper alucina sin voz — y se avisa

Sobre música sin voz, Whisper devolvió con total aplomo *«Subtítulos en
español de la Iglesia de Jesucristo…»* repetido en bucle. Es su
comportamiento conocido con audio no hablado, y el texto inventado no se
distingue a simple vista de uno bueno.

Por eso se comprueba antes con AST si hay voz. La respuesta trae
`speech_detected`, `speech_score` y un `warning`, y la interfaz atenúa el
texto y muestra el aviso. Sobre la grabación de música: `speech_detected:
false`, score 0.0097.

### Encontrar y cortar una canción

`POST /api/ai/segments` clasifica la grabación en ventanas de 3 s y une las
que contienen música en tramos continuos. `POST /api/ai/cut` guarda el tramo
elegido como WAV aparte (botón «Cortar» en cada tramo).

Se aceptan como música todas las etiquetas de instrumento y género de
AudioSet, no solo `Music`: buscar esa sola dejaría fuera casi todo lo que
suena en una radio musical.

### Endpoints

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/api/rec/status` | Estado de la grabación en curso |
| `POST` | `/api/rec/start` | `{"name":"x","max_seconds":30}` |
| `POST` | `/api/rec/stop` | Cierra la grabación |
| `GET` | `/api/rec/list` | Grabaciones guardadas |
| `GET` | `/api/rec/<fichero>/audio` | Descarga el WAV |
| `DELETE` | `/api/rec/<fichero>` | Borra una grabación |
| `GET` | `/api/ai/models` | Modelos, dispositivo y cuáles están cargados |
| `POST` | `/api/ai/classify` | Etiqueta el audio (AST) |
| `POST` | `/api/ai/segments` | Localiza los tramos de música |
| `POST` | `/api/ai/transcribe` | Transcribe (Whisper) |
| `POST` | `/api/ai/enhance` | Limpia con EnCodec, guarda WAV nuevo |
| `POST` | `/api/ai/cut` | `{"file":"x.wav","start":0,"end":24}` |
| `GET` | `/api/ai/jobs/<id>` | Estado y resultado de un trabajo |

Las tareas de IA responden **202** con un identificador y se resuelven en una
cola de un solo hilo: cargar un modelo tarda demasiado para hacerlo dentro de
la petición, y lanzarlos en paralelo solo agotaría la VRAM.

### `torchaudio` está desinstalado a propósito

La versión instalada no es compatible con torch 2.10 y ni siquiera importa
(`libtorchaudio.abi3.so` no carga). Eso descarta speechbrain, demucs y
DeepFilterNet. **Con torchaudio ausente**, transformers usa `soundfile` y
Whisper, AST y EnCodec funcionan. Si alguien lo reinstala, EnCodec vuelve a
romperse.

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
│   └── web/                    Dashboard clásico (servido por Flask)
├── frontend/                   Frontend Next.js: paneles, cliente de API, Dockerfile
├── docker-compose.yml          Frontend en Docker (puerto 3000); el backend no va
├── Makefile                    make run / status / stop (backend en host + Docker)
├── docs/research/              Informes técnicos generados con subagentes
├── legacy/                     Scripts originales de junio (API antigua)
├── tools/qwen_subagents.py     Orquestador de subagentes vía LiteLLM
├── opencode.example.json       Config de opencode SIN la clave
└── CLAUDE.md                   Contexto y diagnóstico del hardware
```

> `opencode.json` está en `.gitignore` porque contiene una API key en texto
> plano. Si lo necesitas, copia `opencode.example.json` y rellena las variables.

---

### Acceso desde otro equipo

El frontend deriva la URL del backend del host desde el que se carga la
página, así que abrirlo en `http://192.168.1.50:3000` llama a
`http://192.168.1.50:5000` sin reconstruir nada.

Solo hay que fijar `NEXT_PUBLIC_API_URL` si el backend vive en otra máquina o
en otro puerto que el frontend — y entonces hay que **reconstruir la imagen**,
porque las variables `NEXT_PUBLIC_*` se incrustan en el bundle durante el
build:

```bash
NEXT_PUBLIC_API_URL=http://192.168.1.50:5000 make run
```

Si la interfaz carga pero ninguna llamada funciona, el aviso rojo de la parte
superior dice exactamente a qué URL está llamando.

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
| 11 | El diezmado del demodulador FM estaba fijo a 20 | Solo daba la velocidad correcta si `sample_rate == 20 × audio_rate`. A 2 Msps el audio salía a 100 kHz y se reproducía como 50 kHz: a mitad de velocidad | Derivar el diezmado de `sample_rate / audio_rate` |
| 12 | `NEXT_PUBLIC_API_URL` horneada a `localhost` | El dashboard cargaba pero ninguna llamada funcionaba al abrirlo desde otro equipo | Derivar la URL del host de la página en tiempo de ejecución |
| 13 | Mínimo de ganancia RX a 0 dB | El AD9361 llega a −15 dB; con emisoras locales muy fuertes seguían saturando los picos a 0 dB | `gain_min_db = -15` |
| 14 | `nonce` en el dashboard no lo consumía nadie | Re-renderizaba el árbol entero sin refrescar nada | `usePolling` expone `refresh()` real |
