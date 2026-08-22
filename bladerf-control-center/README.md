# BladeRF Control Center

Panel de control full-duplex para BladeRF: recepción FM/AM con escáner y
squelch, generador de formas de onda para TX, analizador de espectro +
waterfall y audio en tiempo real por el navegador. Reescrito desde un
único script de 700 líneas a un proyecto modular, testeado y sin
dependencia obligatoria de hardware para desarrollar.

## Qué cambió respecto a la versión original

- **Sin hardware real necesario para probar**: `SDR_BACKEND=simulated`
  (por defecto) genera IQ sintético; `SDR_BACKEND=bladerf` usa una
  BladeRF de verdad. Antes era imposible arrancar la app sin el
  dispositivo conectado.
- **Enums de BladeRF correctos**: se usan los enums reales de la
  librería en vez del `MockEnum` hecho a mano (que podía enviar valores
  incorrectos al hardware sin avisar).
- **WebSocket en vez de polling**: el dashboard original pedía
  `/api/rx/spectrum` cada 60 ms, `/api/status` cada 700 ms, etc. por
  HTTP. Ahora el servidor empuja los datos por Socket.IO en cuanto
  cambian.
- **Audio en el navegador**: el audio demodulado se transmite por
  WebSocket y se reproduce con la Web Audio API — se puede controlar la
  radio en remoto y oírla, no solo verla. La reproducción por los
  altavoces del propio servidor sigue disponible como opción
  (`SDR_LOCAL_AUDIO_PLAYBACK=true`).
- **Validación de peticiones**: cada endpoint valida su cuerpo JSON con
  `pydantic` y responde 400 con un mensaje claro en vez de un 500 con
  traza interna.
- **Autenticación opcional** por API key (`SDR_API_KEY`), tanto en la
  REST como en el WebSocket.
- **Persistencia**: frecuencia, ganancia, squelch y modo TX se guardan
  en `data/settings.json` y se restauran al reiniciar.
- **Arquitectura en capas**: hardware (`sdr/hal.py`), DSP (`sdr/dsp.py`),
  generación de formas de onda (`sdr/waveforms.py`), orquestación
  (`sdr/engine.py`), API (`api/`) y tiempo real (`realtime/`) — cada
  pieza se puede testear por separado.
- **23 tests** (`pytest`) que corren sin hardware.
- **Panel rediseñado** con identidad propia de banco de pruebas RF
  (medidor S analógico, LEDs de estado, waterfall optimizado).

## Estructura

```
bladerf-control-center/
├── app.py                  # arranque: Flask + Socket.IO + motor de radio
├── config.py                # configuración por variables de entorno
├── sdr/
│   ├── hal.py                # hardware real (BladeRF) + backend simulado
│   ├── constants.py          # enums de BladeRF (ya sin el hack MockEnum)
│   ├── dsp.py                 # demodulación FM/AM, RSSI, espectro
│   ├── waveforms.py           # generadores de TX (carrier, tone, sweep...)
│   ├── engine.py               # motor: hilos RX/TX/escáner, estado, hooks
│   ├── state.py                 # guardar/cargar settings.json
│   └── local_audio.py           # reproducción opcional en altavoces del servidor
├── api/
│   ├── routes.py              # endpoints REST
│   ├── schemas.py              # validación pydantic
│   └── auth.py                  # API key opcional
├── realtime/
│   └── socket_events.py       # empuje WebSocket (spectrum/status/audio)
├── web/
│   ├── templates/dashboard.html
│   └── static/{css,js}/
└── tests/
    ├── test_waveforms.py
    ├── test_dsp.py
    └── test_api.py
```

## Puesta en marcha

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # y ajusta lo que necesites

# Sin hardware (recomendado para probar primero):
python app.py

# Con una BladeRF real conectada (requiere los bindings oficiales de
# Nuand instalados aparte, no vienen en requirements.txt):
SDR_BACKEND=bladerf python app.py
```

- Dashboard: `http://localhost:5000/`
- Documentación interactiva de la API: `http://localhost:5000/apidocs/`

## Tests

```bash
pytest
```

Corren enteramente contra el backend simulado, sin hardware.

## Notas de seguridad y despliegue

- Define `SDR_API_KEY` si el dashboard va a ser accesible fuera de una
  red de confianza — protege tanto la REST como el WebSocket.
- Ajusta `SDR_FREQ_MIN_MHZ` / `SDR_FREQ_MAX_MHZ` / `SDR_GAIN_MIN` /
  `SDR_GAIN_MAX` a lo que tu licencia y tu hardware permitan; la API
  rechaza cualquier valor fuera de rango.
- El servidor de desarrollo de Flask/Werkzeug (`python app.py`) no está
  pensado para producción. Para un despliegue serio, sirve `app` con un
  servidor WSGI/ASGI adecuado para Socket.IO (p. ej. `eventlet` o
  `gunicorn` con el worker de `eventlet`).
- `pydub` necesita `ffmpeg` instalado en el sistema para decodificar
  MP3 y otros formatos comprimidos.
