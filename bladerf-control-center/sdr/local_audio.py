"""
Reproducción de audio por los altavoces de la propia máquina servidora.

Opcional (`SDR_LOCAL_AUDIO_PLAYBACK=true`) — el modo por defecto ahora es
transmitir el audio demodulado al navegador por WebSocket, pero se
mantiene esta opción para quien ejecute el dashboard en la misma máquina
que la BladeRF y quiera oírlo directamente, como en la versión original.
"""
from __future__ import annotations

import logging
import queue
import threading

import numpy as np
import sounddevice as sd

logger = logging.getLogger(__name__)


class LocalAudioPlayer:
    def __init__(self, audio_rate: int, block_size: int = 819):
        self.audio_rate = audio_rate
        self.block_size = block_size
        self._queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=100)
        self._thread: threading.Thread | None = None
        self._running = False

    def push(self, audio: np.ndarray) -> None:
        try:
            self._queue.put_nowait(audio)
        except queue.Full:
            pass  # descarta si el navegador/altavoz no sigue el ritmo

    def _callback(self, outdata, frames, time_info, status):
        try:
            data = self._queue.get_nowait()
            if len(data) > frames:
                data = data[:frames]
            elif len(data) < frames:
                data = np.pad(data, (0, frames - len(data)))
            outdata[:] = data.reshape(-1, 1)
        except queue.Empty:
            outdata.fill(0)

    def _run(self) -> None:
        try:
            with sd.OutputStream(samplerate=self.audio_rate, channels=1,
                                  blocksize=self.block_size, callback=self._callback):
                while self._running:
                    sd.sleep(100)
        except Exception:
            logger.exception("No se pudo abrir el dispositivo de audio local")

    def start(self) -> None:
        self._running = True
        self._thread = threading.Thread(target=self._run, name="local-audio", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
