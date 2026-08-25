<div align="center">

# 📻 receptorFM — BladeRF Control Center

**Receptor SDR, analizador de espectro y procesado dentro del FPGA
para una BladeRF 2.0 micro xA9.**

[![hardware](https://img.shields.io/badge/hardware-bladeRF%202.0%20micro%20xA9-0b7285)](https://www.nuand.com/bladerf-2-0-micro/)
[![FPGA](https://img.shields.io/badge/FPGA-Cyclone%20V%205CEBA9F23C8-1864ab)](https://www.intel.com/content/www/us/en/products/details/fpga/cyclone/v.html)
[![toolchain](https://img.shields.io/badge/toolchain-Quartus%2020.1.1-364fc7)](https://www.intel.com/content/www/us/en/software-kit/661016/intel-quartus-prime-lite-edition-design-software-version-20-1-1-for-linux.html)
[![libbladeRF](https://img.shields.io/badge/libbladeRF-2.6.1-5f3dc4)](https://github.com/Nuand/bladeRF)
[![firmware](https://img.shields.io/badge/firmware%20FX3-2.6.0-862e9c)](https://www.nuand.com/fx3/)
[![bitstream](https://img.shields.io/badge/bitstream-v0.16.0-a61e4d)](https://www.nuand.com/fpga/)

[![tests](https://img.shields.io/badge/tests-114%2F115%20en%20verde-2b8a3e)](#tests)
[![caudal](https://img.shields.io/badge/caudal-100%25%20(2%2F2%20Msps)-2b8a3e)](#caudal)
[![timing](https://img.shields.io/badge/timing-cierra%20(%2B0%2C211%20ns)-2b8a3e)](#comparativa)
[![backend](https://img.shields.io/badge/backend-Flask%20%2B%20Socket.IO-000000)](#api)
[![frontend](https://img.shields.io/badge/frontend-Next.js%20(Docker)-000000)](#frontend)

</div>

---

Escucha FM, identifica estándares de radio del aire (DVB-T, DAB+, LTE, 5G NR,
WiFi, GSM) y mete DSP **dentro del FPGA** en vez de hacerlo todo en el PC.

Todo lo que se afirma aquí está **medido sobre la placa real** (serial
`4082a5d0…`), no deducido leyendo el código. Cuando algo no funciona, lo dice.

| | |
|---|---|
| 🎯 **Identifica DVB-T del aire** | Múltiplex real en el canal 26 (514 MHz) con un error de separación entre subportadoras del **0,0 %** |
| 🎵 **FM que suena bien** | 62 % de la energía por debajo de 300 Hz, nada por encima de 15 kHz, sin recorte |
| 📡 **Detecta GSM** | ARFCN46 de GSM900 por el tono FCCH, error del 0,4–1,0 % frente al teórico |
| 🔬 **DSP en el FPGA** | CIC, NCO y medidor de potencia en fabric, con control por Wishbone |
| ⚠️ **Y lo que NO funciona** | Está documentado igual de claro: ver [¿es mejor nuestro bitstream?](#comparativa) |

---

## Índice

| | |
|---|---|
| 🔧 [Puesta en marcha](#puesta-en-marcha) | Dependencias y el puerto USB 3.0 que no es opcional |
| 🚀 [Cómo lanzarlo](#como-lanzarlo) | `make run`, modo simulado y ejemplo con TDT real |
| 🖥️ [Frontend](#frontend) | Paneles, configuración y problemas típicos |
| 🛰️ [API REST](#api) | Todos los endpoints (y Swagger en `/apidocs/`) |
| 🔎 [Análisis de señal](#analisis) | Cómo se identifica un estándar del aire |
| 📶 [Emisión (TX)](#tx) | Modos de onda y el plan de bandas que bloquea lo ilegal |
| ✅ [Tests](#tests) | 115 tests, 8 contra la placa física |
| 🔬 [Procesado en la FPGA](#fpga) | CIC, NCO y medidor de potencia en fabric |
| 🤔 [**¿Es mejor nuestro bitstream?**](#comparativa) | La comparativa honesta, con números |
| 🗂️ [Estructura del repo](#estructura) | Qué hay en cada carpeta |
| 📚 [Documentación](docs/README.md) | Tutoriales, informes y prompts |
| 🐛 [Fallos encontrados](#fallos) | 14 bugs reales, cada uno con su síntoma |

---

<a id="puesta-en-marcha"></a>

## 🔧 Puesta en marcha

### 1. Dependencias

```bash
pip install -r bladerf-control-center/requirements.txt
pip install bladerf          # bindings oficiales de Nuand (API 2.x)
```

Esta máquina usa **libbladeRF 2.6.1** compilada del fuente en `/usr/local`,
no la 2.5.0 del paquete de Ubuntu — hace falta para el firmware FX3 v2.6.0 y
el FPGA v0.16.0. Ver [El stack, alineado](#stack).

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

<a id="como-lanzarlo"></a>

## 🚀 Cómo lanzarlo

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
| `SDR_TX_OVERRIDE_BANDPLAN` | `false` | Permite TX fuera de las bandas libres (ver [Emisión](#tx)) |

---

<a id="frontend"></a>

## 🖥️ Frontend (Next.js)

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

<a id="api"></a>

## 🛰️ API REST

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

<a id="analisis"></a>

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

## 📡 2G · GSM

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

<a id="tx"></a>

## 📶 Emisión (TX)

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

<a id="tests"></a>

## ✅ Tests

```bash
cd bladerf-control-center

pytest                      # todo (los de hardware se saltan si no hay placa)
pytest -m "not hardware"    # solo los que no necesitan la BladeRF
pytest -m hardware -v       # solo contra la placa real
```

Estado actual: **115 tests con la placa conectada — 114 en verde**
(verificado el 2026-08-25 con el stack nuevo: libbladeRF 2.6.1, firmware FX3
v2.6.0, FPGA v0.16.0).

El que falla es `test_manual_gain_actually_changes_signal_level`, y **falla
también con el bitstream y el firmware oficiales de Nuand**, así que no lo
causa nada de este repositorio. Con el stack nuevo, a ganancia 0 el nivel
medido sale unos 6 dB por ENCIMA que a ganancia 20, porque a ganancia 0 la
medida la domina el suelo de ruido y no la señal. El control de ganancia
funciona: barrido de −10 a 60 dB monótono con ~50 dB de recorrido. El umbral
de 8 dB del test es demasiado fino en el extremo bajo del rango.

Se deja en rojo a propósito: es una medida real que ya no se cumple, y
aflojar el umbral para que pase escondería justamente lo que el test acaba de
descubrir.

Los tests de `tests/test_hardware.py` corren contra el dispositivo real y cada
uno vigila un fallo concreto que apareció en este proyecto: canal RX correcto,
efecto real de la ganancia, latencia del latch de ganancia, enums del binding, y
la detección de un múltiplex DVB-T del aire.

---

<a id="fpga"></a>

## 🔬 Procesado en la FPGA

La bladeRF 2.0 micro xA9 lleva una **Cyclone V `5CEBA9F23C8`** (301 kLE) que en
el diseño oficial de Nuand es un tubo recto: las muestras del AD9361 entran,
cruzan un FIFO y salen por USB sin filtrar, diezmar ni corregir. Todo el DSP
ocurre en el PC.

Este directorio (`fpga/`) mete procesado **dentro** del FPGA: diezmado,
traslación en frecuencia y medida de potencia en fabric, configurables en
caliente desde Python.

> ⚠️ Es un **Cyclone V de Intel/Altera**, no un Artix-7 de Xilinx. El
> toolchain es **Quartus**, no Vivado, y los bitstreams son `.rbf`, no `.bit`.
> Si buscas el part como `5CEA9` no lo encuentras: le falta la letra de
> subfamilia.

### Para qué sirve

| Bloque | Qué gana |
|---|---|
| `cic_decimator` | El USB deja de ser el cuello de botella: se diezma antes de salir de la placa |
| `nco_mixer` | Saltar de canal **sin retunear el AD9361**, que es lo que hace lento el barrido |
| `power_meter` | Barrido GSM (124 canales) de 3–4 minutos a segundos: la potencia se mide en fabric |
| `cic_interpolator` | Lo mismo para TX: se sube de tasa dentro de la placa |

### La vía de control: Wishbone, sin tocar el firmware Nios

Lo que hace esto viable sin recompilar la libbladeRF ni el firmware del Nios es
que **el camino ya existe entero** y estaba sin usar:

```
Python (sdr/fpga_ctrl.py)
  → bladerf_wishbone_master_write(dev, offset, val)   [libbladeRF 2.5.0 ya la exporta]
  → paquete 32x32, target NIOS_PKT_32x32_TARGET_WB_MSTR
  → Nios: IOWR_32DIRECT(WISHBONE_MASTER_0_BASE, offset, val)
  → bus Wishbone (base 0x10000000)
  → receptorfm_ctrl  ← nuestro esclavo
```

Dos hechos verificados que sostienen el diseño:

1. En la revisión `hosted`, el bus `wbm` **no está conectado a nada**. La
   síntesis del diseño base lo confirma sin ambigüedad — el FIFO del
   `wishbone_master` se elimina por falta de consumidor:
   ```
   Warning (14320): Synthesized away node
     "nios_system:U_nios_system|wishbone_master:wishbone_master_0|dcfifo:U_av2wb|..."
   ```
   El bus es nuestro.

2. El `system.h` que genera Qsys **sí** define la macro que habilita el camino:
   ```
   $ grep WISHBONE_MASTER_0_BASE work/bladerf-micro-A9-hosted/bladeRF_nios_bsp/system.h
   #define WISHBONE_MASTER_0_BASE 0x10000000
   ```
   Esto importa: en `devices.c` de Nuand las funciones de Wishbone están dentro
   de un `#ifdef WISHBONE_MASTER_0_BASE`. Si la macro no estuviera, el firmware
   haría **lecturas y escrituras a la nada devolviendo 0 en silencio**.

El binding Python de Nuand (1.4.0) no expone esas funciones como método, pero
sí el objeto CFFI del `.so`, y `BladeRF.dev` es un puntero C utilizable:

```python
from bladerf._bladerf import libbladeRF, ffi
libbladeRF.bladerf_wishbone_master_write(b.dev, 0x00, 4)   # rx_decimation = 4
```

### Mapa de registros

Offsets respecto a `0x10000000`, palabras de 32 bits.

| Offset | Nombre | R/W | Contenido |
|---|---|---|---|
| `0x00` | `rx_decimation` | W | `[15:0]` 1..64 (1 = bypass) |
| `0x04` | `rx_shift` | W | `[7:0]` `ceil(N·log2(R·M))` |
| `0x08` | `rx_dphase` | W | `[15:0]` firmado, NCO (**8192** pasos/vuelta) |
| `0x0C` | `pm_window` | W | `[23:0]` muestras por ventana |
| `0x10` | `pm_clip_threshold` | W | `[15:0]` |
| `0x14` | `tx_interpolation` | W | `[15:0]` 1..64 |
| `0x18` | `tx_shift` | W | `[7:0]` |
| `0x1C` | `tx_dphase` | W | `[15:0]` firmado |
| `0x20` | `pm_power_lo` | R | `[31:0]` |
| `0x24` | `pm_power_hi` | R | `[23:0]` |
| `0x28` | `pm_peak` | R | `[15:0]` |
| `0x2C` | `pm_clips` | R | `[23:0]` |
| `0x30` | `status` | R | `[0]` resultado nuevo, `[24:8]` versión |
| `0x34` | `version` | R | `0x000100` |
| resto | — | R | `0xDEADBEEF` (para distinguirlo de un 0 real) |

### Modelos dorados: la matemática antes que la síntesis

Sintetizar cuesta horas; un modelo en Python cuesta segundos. Cada bloque VHDL
tiene un **modelo dorado bit-exacto** (misma aritmética modular, mismo shift,
misma saturación) que se ejecuta sin Quartus:

```bash
python fpga/sim/check_cic.py          # rechazo de alias del diezmador
python fpga/sim/check_nco_mixer.py    # CORDIC modelado etapa a etapa
python fpga/sim/check_power_meter.py  # ventana, pico, clips, safe_abs
python fpga/sim/check_cic_interp.py   # ritmo, transparencia, bug R+1
```

No son decorativos: **encontraron dos fallos** que la síntesis no habría
señalado, porque ambos compilan perfectamente y producen un diseño que
*funciona mal en silencio*.

#### Fallo 1 — el mezclador perdía 24 dB

El `nco.vhd` de Nuand acumula fase **módulo 8192**, no 65536 (el comentario del
código dice 65536 y está mal). Su CORDIC es de 12 etapas **sin normalizar la
ganancia**, entra con `x=1234, y=0` y gana `1/Πcos(atan(2⁻ⁱ)) ≈ 1,647`. El
resultado: la amplitud real del NCO es **2038** sobre 32767, un **6,2 %** del
fondo de escala, no el 100 % que uno supondría.

Con el `shift_right(prod, 15)` que parecía obvio, la ganancia del mezclador
queda en **0,062 (−24 dB)**: la señal sale casi muerta. El shift correcto es
**11**, que da **0,99219 (−0,068 dB)**.

#### Fallo 2 — el interpolador iba a `R+1`, no a `R`

Con `interpolation=R`, la primera versión tardaba **R+1 ciclos** por grupo (uno
para el peine, R para la salida). La salida salía a `fs/(R+1)`. Lo grave es el
caso `R=1`: **no era bypass**, gastaba 2 ciclos por muestra — justo el modo que
debe ser idéntico al firmware de Nuand.

Corregido con solape (en el último ciclo de salida del grupo `in_ready` sube y,
si hay entrada, se peina en ese mismo ciclo). Verificado: **R ciclos exactos**,
transparencia bit a bit con `R=1`, y **las mismas salidas** que la versión
original para la misma entrada — la corrección es solo de timing.

> Y una tercera, sobre la ganancia del interpolador: vista desde la tasa baja es
> `R^(N-1)`, **no** `R^N`. El relleno de ceros reparte las líneas espectrales.
> Para R=4, N=4 la ganancia es 64, no 256.

### Bypass: el camino de vuelta

Con `decimation=1`, `interpolation=1`, `dphase=0` y `shift=0` la cadena se
comporta **exactamente** como la de Nuand: el CIC con R=1 es transparencia
exacta (integradores y peines se cancelan) y el NCO con `dphase=0` multiplica
por (1,0). Eso da un A/B directo contra lo conocido y una salida de emergencia.


<a id="stack"></a>

### El stack, alineado (resuelto el 2026-08-25)

Durante un tiempo el bitstream propio entregaba **el 25 % de las muestras**. La
causa resultó ser una cadena de dependencias de versión, no el DSP:

```
HDL v0.16.0  ──exige──>  firmware FX3 v2.6.0  ──y──>  libbladeRF ≥ 2.6
```

La libbladeRF 2.5.0 que traía Ubuntu **no comprobaba** ese requisito: abría la
placa, no daba ni un error, y la dejaba corriendo a un cuarto de caudal. La
2.6.1 lo detecta y lo dice con todas las letras:

```
FPGA v0.16.0 was detected, which requires firmware v2.6.0 or later.
The device firmware is currently v2.4.0.
```

El experimento que lo demostró: el bitstream **base — Nuand sin una sola línea
nuestra, compilado aquí —** daba exactamente el mismo 25 %. No era el DSP.

Estado actual, verificado sobre la placa:

| Pieza | Versión |
|---|---|
| libbladeRF | **2.6.1** (compilada de `vendor/bladeRF/host`, en `/usr/local`) |
| bladeRF-cli | **1.10.0** |
| Firmware FX3 | **2.6.0-git-09c82087** |
| FPGA en flash | **v0.16.0** (oficial de Nuand, arranque autónomo) |
| Caudal | **2,000 Msps de 2 pedidos — 100 %** |

> El paquete `libbladerf2` de Ubuntu sigue instalado y sin tocar en
> `/lib/x86_64-linux-gnu`. La 2.6.1 vive en `/usr/local/lib`, que `ldconfig`
> resuelve primero. Para volver atrás basta con borrar los ficheros de
> `/usr/local` y ejecutar `ldconfig`.

#### Cómo se actualizó

```bash
sudo apt-get install -y libusb-1.0-0-dev libtecla-dev libcurl4-openssl-dev libncurses-dev
cd vendor/bladeRF/host && mkdir -p build && cd build
cmake -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr/local \
      -DENABLE_BACKEND_LIBUSB=ON -DBUILD_DOCUMENTATION=OFF -DINSTALL_UDEV_RULES=OFF ..
make -j$(nproc) && sudo make install && sudo ldconfig

# Firmware FX3 (verificar la descarga con dos bajadas independientes)
curl -o vendor/fx3_fw/bladeRF_fw_latest.img https://www.nuand.com/fx3/bladeRF_fw_latest.img
bladeRF-cli -f vendor/fx3_fw/bladeRF_fw_latest.img
```

> **No hace falta desenchufar para que arranque el firmware nuevo.**
> `bladerf_device_reset()` reenumera el dispositivo y el FX3 recarga desde
> flash. Ojo con el puntero: la función quiere `struct bladerf *`, y
> `BladeRF.dev` es `struct bladerf *[1]` — hay que pasar **`b.dev[0]`**.

> ⚠️ Tras actualizar el firmware, la flash tenía todavía el FPGA v0.14.0, que
> el firmware v2.6.0 **rechaza**. Un ciclo de alimentación habría dejado la
> placa sin abrir. Por eso se grabó el v0.16.0 oficial en flash: ahora la
> placa arranca sola y coherente, y el bitstream propio se carga a RAM
> encima cuando se quiere.

### Estado del bloque en el FPGA

Verificado sobre la placa con el bitstream propio cargado:

| Qué | Resultado |
|---|---|
| Registro de versión (0x34) | **0x00000100** ✅ |
| Offsets sin mapear | `0xDEADBEEF` ✅ |
| Power meter con RX en marcha | potencia y pico **variando con la señal real** ✅ |
| CDC `rx_clock` → `sys_clock` | ✅ |
| **Escrituras de control** | ❌ **no llegan** (ver abajo) |

#### `wb_adr` es dirección de PALABRA, no de byte

Los offsets del mapa de registros son de byte, pero al esclavo le llega el
offset **dividido entre 4**. El registro de versión (0x34) responde cuando se
pide el offset **0xD0**.

Se descubrió sondeando: *todos* los offsets devolvían `0xDEADBEEF` — que es el
centinela de "sin mapear" de nuestro propio bloque, así que ya demostraba que
el bloque estaba vivo y contestando — y el mapa entero aparecía 4 veces más
arriba. `sdr/fpga_ctrl.py` lo compensa con `WB_ADDR_SCALE = 4`.

#### Pendiente: las escrituras no aterrizan

`bladerf_wishbone_master_write` devuelve `rc=0`, pero ningún offset del rango
`0x00..0xFF` cambia el comportamiento del bloque (comprobado barriendo
`pm_window` y midiendo si la potencia integrada escala: no escala). Las
**lecturas sí funcionan**, así que el bus, el Nios y el esclavo están
probados; el fallo está en la decodificación de escritura del VHDL, que usa
`wb_adr(7 downto 2)` sobre una dirección que ya es de palabra. Requiere
resintetizar.

Mientras tanto los valores por defecto del bloque son el **bypass**, así que
la cadena es transparente y la radio funciona con normalidad.

### Cómo se construye

```bash
source vendor/quartus_env.sh                       # Quartus 20.1.1 + Nios II
cd vendor/bladeRF/hdl/quartus

./build_bladerf.sh -b bladeRF-micro -r hosted -s A9 -l gen    # ~1 min: valida toolchain
./build_bladerf.sh -b bladeRF-micro -r hosted -s A9           # ~6 min: bitstream
```

La salida va a `hostedxA9-<fecha>/hostedxA9.rbf`. Con `-D` va a `hostedxA9/`
**sin** fecha — que es lo único que significa esa opción.

> **`-D` no significa «build completo».** Significa «el nombre del directorio de
> salida no llevará la fecha». El build completo es `-l full`, que ya es el
> valor por defecto. Confundirlos hace creer que un build de 8 segundos ha
> terminado bien.

**Quartus 20.1.1, no 25.1.** Altera retiró el Nios II Gen2 después de la 23.1 y
el diseño de Nuand lo necesita. Las dos versiones conviven sin problema;
`vendor/quartus_env.sh` selecciona cuál se usa, y necesita **tres** rutas
distintas del Nios II en el `PATH` (`nios2eds/bin`, `nios2eds/sdk2/bin` y el
compilador en `bin/gnu/H-x86_64-pc-linux-gnu/bin`).

### Verificación, de lo barato a lo caro

| Paso | Coste | Qué caza |
|---|---|---|
| `vcom -2008` | segundos | tipos y sintaxis (Questa viene con Quartus, sin licencia) |
| Modelo dorado | segundos | la matemática |
| `-l gen` | minutos | toolchain y elaboración |
| Build completo | horas | recursos y timing |
| `bladeRF-cli -l` a RAM | minutos | el hardware de verdad |

`vsim` **pide licencia**; `vcom` no. Y `ghdl` no está instalado.

### Reglas que no se saltan

**1. Nunca flashear sin probar en RAM.**

```bash
bladeRF-cli -l bitstream.rbf   # SOLO RAM: se va al desenchufar
bladeRF-cli -L bitstream.rbf   # FLASH: solo cuando esté verificado
```

El FPGA es volátil — lo carga el FX3 desde flash en cada arranque, así que un
bitstream malo **no puede inutilizar la placa** y no hace falta JTAG. Lo que sí
puede matarla es el firmware **FX3**, que aquí no se toca.

<a id="caudal"></a>

**2. ⚠️ Medir el CAUDAL, siempre.** Este proyecto ya se estrelló exactamente aquí:
se flasheó el FPGA v0.16.0 oficial sobre una libbladeRF 2.5.0 incompatible y la
placa entregó **el 25 % de las muestras sin dar ni un error**. Ni timeouts, ni
logs. Los 8 tests de hardware seguían en verde porque **ninguno medía el
caudal**. El síntoma apareció lejísimos del origen: el audio de FM sonaba
acelerado.

```bash
pytest bladerf-control-center/tests/test_hardware.py::test_streaming_keeps_up_with_the_requested_sample_rate -v
```

> Un FPGA que funciona *casi* bien es más peligroso que uno que no arranca.

**3. No cambiar el protocolo host↔FPGA.** La libbladeRF instalada es la 2.5.0 y
no se recompila. El bitstream propio mantiene el protocolo del v0.14.0: no se
toca el número de versión del bitstream, ni el formato de los paquetes 32x32,
ni el `command_uart`, ni los magics. La vía de control nueva usa **solo** lo que
ya existe.

**4. No editar `vendor/bladeRF` mientras un build corre.** El build lee las
fuentes en varias fases (Qsys, síntesis, firmware Nios); editar un `.vhd` a
medias produce un bitstream híbrido imposible de depurar. Por eso los bloques
propios viven en `fpga/ip/receptorfm/`, **fuera** del árbol de Nuand.

---

<a id="comparativa"></a>

## 🤔 ¿Es mejor nuestro bitstream que el oficial?

**Hoy, para el uso diario: no.** Cuesta más lógica, deja menos margen de
tiempo y su única capacidad nueva que funciona es leer el medidor de potencia.
Lo que se ha construido es **el cimiento**, y está probado; lo que promete
todavía no se puede usar.

Esto es lo que se ha medido, no lo que se espera.

### Lo que cuesta

Los dos bitstreams salen del mismo árbol y del mismo Quartus 20.1.1. La única
diferencia es nuestra cadena DSP.

| Recurso | Oficial (Nuand) | Nuestro | Diferencia |
|---|---:|---:|---:|
| ALMs | 6 766 (6 %) | 9 187 (8 %) | 🔺 **+2 421 (+36 %)** |
| Registros | 14 573 | 19 626 | 🔺 +5 053 |
| Bloques DSP | 8 (2 %) | 13 (4 %) | 🔺 +5 |
| Bloques RAM | 274 (22 %) | 276 (23 %) | 🔺 +2 |
| **Margen de setup** | **+0,460 ns** | **+0,211 ns** | 🔻 **menos de la mitad** |

El chip tiene 113 560 ALMs, así que el gasto es irrelevante en absoluto. El
que sí importa es el **margen de tiempo**: se ha quedado en 0,211 ns y depende
de la semilla del fitter. Cualquier cosa que se añada al dominio de RX obliga
a volver a mirarlo.

### Lo que NO empeora

| Prueba | Oficial | Nuestro |
|---|---|---|
| Caudal a 2 Msps | 2,000 Msps (100 %) | 2,000 Msps (100 %) ✅ |
| Suite de tests | 114/115 | 114/115 ✅ |
| Audio de FM (energía < 300 Hz) | 61 % | 62 % ✅ |
| Cierre de timing | ✅ | ✅ |

Es decir: **nuestra cadena no rompe nada**. En bypass es transparente, que era
justo el requisito de diseño.

### Lo único que hace que el oficial no puede

Con el bitstream oficial, el bus Wishbone no está conectado a nada y una
lectura **expira** (`rc=-6`, *Operation timed out*). Con el nuestro:

| Registro | Oficial | Nuestro |
|---|---|---|
| Versión (0x34) | ⏱️ timeout | **`0x00000100`** ✅ |
| Offset sin mapear | ⏱️ timeout | `0xDEADBEEF` ✅ |
| Potencia / pico / saturadas | ❌ no existe | **valores variando con la señal real** ✅ |
| `FpgaControl.available` | `False` | `True` ✅ |

Medido con RX en marcha a 94,9 MHz:

```
status=0x00000101 nuevo=1  power=0x0000000000bd88  peak=99   clips=0
status=0x00000101 nuevo=1  power=0x00000000007d32  peak=352  clips=0
status=0x00000101 nuevo=1  power=0x000000000037a8  peak=214  clips=0
```

Eso es el medidor de potencia integrando **dentro del FPGA** y cruzando dos
dominios de reloj hasta el PC. Funciona.

### ❌ Lo que todavía NO funciona

**Las escrituras de control no aterrizan.**
`bladerf_wishbone_master_write` devuelve `rc=0`, pero **ningún** offset del
rango `0x00..0xFF` cambia el comportamiento del bloque. Comprobado del único
modo que vale: escribiendo `pm_window` con valores muy distintos y midiendo si
la potencia integrada escala. No escala.

Consecuencia: `rx_decimation`, `rx_dphase`, `tx_interpolation` y la ventana del
medidor **no se pueden configurar**. El bloque se queda en sus valores por
defecto, que son el bypass. Por eso hoy no hay ninguna ganancia práctica.

El fallo está acotado: las **lecturas sí funcionan**, así que el bus, el
firmware del Nios y el esclavo están probados. Lo que falla es el
decodificador de escritura del VHDL, que hace `wb_adr(7 downto 2)` sobre una
dirección **que ya es de palabra** y por tanto divide entre 4 dos veces. Las
lecturas aciertan porque comparan el valor completo. Hay que unificar la
convención y resintetizar (~6 min).

### 📈 Lo que ganará cuando las escrituras funcionen

Esto **no** está conseguido: es una proyección, pero sobre latencias medidas.

| Operación | Medido |
|---|---:|
| Lectura Wishbone de un registro | **151 µs** |
| Lectura completa del medidor (5 registros) | **756 µs** |
| Retuneo del AD9361 (`set_frequency`) | **9 586 µs** |

Cambiar de canal moviendo el NCO en vez de retunear la radio:

```
por canal :   ~907 µs  frente a  ~9 586 µs     ->  10,6x más rápido
124 canales:  ~112 ms  frente a  ~1 189 ms     (solo el coste de sintonía)
```

El barrido GSM actual tarda **3–4 minutos**, y el retuneo es solo una parte:
el resto es el tiempo que hay que estar escuchando cada canal y traer sus
muestras por USB. El medidor de potencia ataca justamente eso, porque decide
**en fabric** si un canal tiene energía sin mandar un solo IQ al PC.

> Ojo con no venderlo de más: el medidor de potencia **no puede sustituir a la
> detección de FCCH**, que necesita IQ de verdad para encontrar el tono. Lo
> que puede hacer es descartar rápido los canales vacíos, que son la mayoría.

### 🛠️ Qué se podría mejorar

Por orden de lo que más rinde:

1. **Arreglar el decodificador de escritura.** Bloquea todo lo demás. Es el
   único punto donde el trabajo hecho pasa de cimiento a herramienta.
2. **Agrupar las lecturas.** 151 µs por registro es casi todo ida y vuelta por
   USB, no el FPGA. Un registro de estado que devuelva potencia, pico y
   saturadas empaquetados convertiría los 756 µs en ~151 µs: **5 veces menos**.
3. **Seguir segmentando en vez de fiarse de la semilla.** +0,211 ns es poco
   margen, y se llegó ahí probando semillas del fitter. Es frágil.
4. **Bajar `R_MAX` de 64 a lo que de verdad se use.** Dimensiona los
   acumuladores del CIC (40 bits hoy). Con R_MAX=16 se ahorran 8 bits por
   acumulador: menos lógica y más margen de tiempo, gratis.
5. **Mover la detección de FCCH al fabric.** Es la ganancia grande de verdad
   para GSM: quita el USB de la ecuación por completo.
6. **Captura disparada por umbral.** Que el FPGA guarde muestras solo cuando la
   potencia pasa de un límite. Imposible de hacer desde el PC.
7. **Canalizador para varias emisoras a la vez.** Hay sitio de sobra: se usan
   13 de 342 bloques DSP y el 8 % de la lógica.

### 🧾 Veredicto

| | |
|---|---|
| ¿Rompe algo? | **No.** Mismo caudal, mismos tests, mismo audio |
| ¿Aporta algo hoy? | **Poco**: solo el medidor de potencia por lectura |
| ¿Cuesta algo? | +36 % de lógica y la mitad del margen de tiempo |
| ¿Está probado el camino? | **Sí**, de punta a punta: host → USB → Nios → Wishbone → fabric |
| ¿Merece la pena seguir? | **Sí, pero solo si se arreglan las escrituras.** Sin eso es un cimiento sin casa |

---

<a id="estructura"></a>

## 🗂️ Estructura del repo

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
│   ├── tests/                  115 tests, incluidos los de hardware real
│   └── web/                    Dashboard clásico (servido por Flask)
├── frontend/                   Frontend Next.js: paneles, cliente de API, Dockerfile
├── docker-compose.yml          Frontend en Docker (puerto 3000); el backend no va
├── Makefile                    make run / status / stop (backend en host + Docker)
├── fpga/                       Procesado dentro del FPGA (Cyclone V, Quartus)
│   ├── ip/receptorfm/synthesis/  Bloques VHDL propios (CIC, NCO, power meter, ctrl WB)
│   ├── sim/                    Modelos dorados bit-exactos en Python
│   └── patches/                Cambios sobre el árbol de Nuand (que no se versiona)
├── docs/                       Índice en docs/README.md
│   ├── fpga/                   Tutorial de FPGA
│   ├── prompts/                Prompts de continuación para agentes
│   └── research/               Informes técnicos generados con subagentes
├── vendor/                     Árbol HDL de Nuand y Quartus (NO versionado, ~4 GB)
├── legacy/                     Script original de junio (API 1.x, no funciona tal cual)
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

<a id="fallos"></a>

## 🐛 Fallos encontrados y corregidos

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
