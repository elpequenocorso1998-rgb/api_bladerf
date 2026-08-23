"""
Grabación del audio demodulado a WAV.

Se engancha al mismo flujo de audio que ya alimenta al navegador, así que
grabar no cuesta ninguna captura extra ni interfiere con la recepción.

El WAV se escribe incrementalmente con el módulo `wave` de la biblioteca
estándar: acumular una grabación larga en memoria antes de volcarla sería
tirar RAM sin motivo (una hora a 50 kHz mono en float32 son ~700 MB).
"""
from __future__ import annotations

import logging
import threading
import time
import wave
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)


class Recorder:
    """Escribe a WAV los bloques de audio que le van llegando."""

    def __init__(self, directory: Path, sample_rate: int):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.sample_rate = sample_rate
        self._wave: wave.Wave_write | None = None
        self._path: Path | None = None
        self._frames = 0
        self._started = 0.0
        self._max_seconds: float | None = None
        self._meta: dict = {}
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        return self._wave is not None

    def start(self, name: str | None = None, max_seconds: float | None = None,
              meta: dict | None = None) -> dict:
        with self._lock:
            if self._wave is not None:
                raise ValueError("Ya hay una grabación en curso.")

            stamp = time.strftime("%Y%m%d-%H%M%S")
            safe = "".join(c for c in (name or "") if c.isalnum() or c in "-_")
            filename = f"{stamp}{'-' + safe if safe else ''}.wav"
            self._path = self.directory / filename

            wav = wave.open(str(self._path), "wb")
            wav.setnchannels(1)
            wav.setsampwidth(2)                  # PCM 16 bits
            wav.setframerate(self.sample_rate)
            self._wave = wav
            self._frames = 0
            self._started = time.time()
            self._max_seconds = max_seconds
            self._meta = meta or {}
            logger.info("Grabando en %s", self._path)
            return self.status()

    def write(self, audio: np.ndarray) -> None:
        """Añade un bloque. La llama el hilo de RX, así que no puede fallar."""
        with self._lock:
            if self._wave is None:
                return
            # El audio del demodulador viene en float aproximadamente en
            # [-1, 1]; se recorta antes de convertir para que un pico no
            # envuelva y suene como un chasquido.
            pcm = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
            self._wave.writeframes((pcm * 32767.0).astype("<i2").tobytes())
            self._frames += len(pcm)

            if (self._max_seconds is not None
                    and self._frames / self.sample_rate >= self._max_seconds):
                self._close_locked()

    def stop(self) -> dict:
        with self._lock:
            if self._wave is None:
                raise ValueError("No hay ninguna grabación en curso.")
            info = self.status()
            self._close_locked()
            return info

    def _close_locked(self) -> None:
        if self._wave is not None:
            self._wave.close()
            logger.info("Grabación cerrada: %s (%.1f s)",
                        self._path, self._frames / self.sample_rate)
        self._wave = None

    def status(self) -> dict:
        return {
            "active": self._wave is not None,
            "file": self._path.name if self._path else None,
            "seconds": round(self._frames / self.sample_rate, 2),
            "sample_rate": self.sample_rate,
            "max_seconds": self._max_seconds,
            "meta": self._meta,
        }

    def list_recordings(self) -> list[dict]:
        out = []
        for p in sorted(self.directory.glob("*.wav"), reverse=True):
            try:
                with wave.open(str(p), "rb") as w:
                    seconds = w.getnframes() / (w.getframerate() or 1)
                    rate = w.getframerate()
            except Exception:
                continue
            out.append({
                "file": p.name,
                "seconds": round(seconds, 2),
                "sample_rate": rate,
                "size_kb": round(p.stat().st_size / 1024, 1),
                "modified": p.stat().st_mtime,
            })
        return out

    def read(self, filename: str) -> tuple[np.ndarray, int]:
        """Lee un WAV como float32 mono."""
        path = self.resolve(filename)
        with wave.open(str(path), "rb") as w:
            rate = w.getframerate()
            raw = w.readframes(w.getnframes())
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        return data, rate

    def resolve(self, filename: str) -> Path:
        """Convierte un nombre en ruta, impidiendo salir del directorio.

        Sin esto, un nombre como `../../etc/passwd` dejaría leer cualquier
        fichero del sistema a través de la API.
        """
        path = (self.directory / filename).resolve()
        if path.parent != self.directory.resolve() or not path.is_file():
            raise ValueError(f"Grabación no encontrada: {filename}")
        return path
