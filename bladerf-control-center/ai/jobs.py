"""
Cola de trabajos en segundo plano para las tareas de IA.

Transcribir un minuto de audio tarda varios segundos y cargar un modelo la
primera vez, casi veinte. Hacerlo dentro de la petición HTTP dejaría al
navegador esperando y bloquearía un hilo del servidor. Aquí cada tarea se
encola, la API responde al instante con un identificador, y el frontend
sondea el estado.

Un solo hilo trabajador a propósito: los modelos comparten la misma GPU y
lanzarlos en paralelo solo serviría para quedarse sin VRAM.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

logger = logging.getLogger(__name__)


@dataclass
class Job:
    id: str
    kind: str
    status: str = "pending"          # pending | running | done | error
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    result: Any = None
    error: str | None = None
    detail: str = ""

    def as_dict(self) -> dict:
        d = asdict(self)
        d["elapsed_s"] = round(
            (self.finished_at or time.time()) - (self.started_at or self.created_at), 2
        )
        return d


class JobQueue:
    def __init__(self, max_history: int = 50):
        self._jobs: dict[str, Job] = {}
        self._order: list[str] = []
        self._queue: queue.Queue[tuple[str, Callable[[], Any]]] = queue.Queue()
        self._lock = threading.Lock()
        self.max_history = max_history
        self._worker = threading.Thread(target=self._run, name="ai-worker", daemon=True)
        self._worker.start()

    def submit(self, kind: str, fn: Callable[[], Any], detail: str = "") -> Job:
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, detail=detail)
        with self._lock:
            self._jobs[job.id] = job
            self._order.append(job.id)
            # Se descartan los trabajos más viejos para que el histórico no
            # crezca sin límite en una sesión larga.
            while len(self._order) > self.max_history:
                self._jobs.pop(self._order.pop(0), None)
        self._queue.put((job.id, fn))
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self) -> list[dict]:
        with self._lock:
            return [self._jobs[i].as_dict() for i in reversed(self._order)]

    def _run(self) -> None:
        while True:
            job_id, fn = self._queue.get()
            job = self.get(job_id)
            if job is None:
                continue
            job.status = "running"
            job.started_at = time.time()
            try:
                job.result = fn()
                job.status = "done"
            except Exception as exc:                      # noqa: BLE001
                logger.exception("Trabajo %s (%s) falló", job.id, job.kind)
                job.error = f"{type(exc).__name__}: {exc}"
                job.status = "error"
            finally:
                job.finished_at = time.time()


#: Cola única de la aplicación.
jobs = JobQueue()
