#!/usr/bin/env python3
"""
Orquestador de "subagentes" contra el proxy LiteLLM/vLLM (modelos Qwen).

Claude Code no puede apuntar su herramienta Agent a un endpoint OpenAI-compatible
arbitrario, así que el fan-out se hace aquí: N prompts independientes se lanzan
en paralelo contra el proxy y cada respuesta se guarda en un fichero para
revisarla después.

Uso:
    export LITELLM_BASE_URL=http://172.211.109.105:8372/v1
    export LITELLM_API_KEY=...            # NO se hardcodea: ver opencode.json
    python tools/qwen_subagents.py tasks.json --out out/

`tasks.json` es una lista de objetos:
    [{"name": "lte", "model": "Qwen3.6-27B-FP8", "system": "...", "prompt": "..."}]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

DEFAULT_MODEL = "Qwen3.6-27B-FP8"
DEFAULT_TIMEOUT = 900


def call_model(base_url: str, api_key: str, model: str, system: str, prompt: str,
               *, max_tokens: int = 16384, temperature: float = 0.2,
               timeout: int = DEFAULT_TIMEOUT) -> str:
    """Una llamada chat/completions. Devuelve el texto de la respuesta."""
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode())

    message = payload["choices"][0]["message"]
    # Los modelos "thinking" servidos por vLLM devuelven content=None y dejan
    # el texto en `reasoning_content`. Sin este fallback la respuesta se pierde.
    content = message.get("content")
    if not content:
        content = message.get("reasoning_content") or ""
    if not content:
        raise ValueError(f"Respuesta vacía del modelo: {json.dumps(payload)[:500]}")
    return content


def run_task(task: dict, base_url: str, api_key: str, out_dir: Path) -> tuple[str, str, float]:
    name = task["name"]
    started = time.time()
    try:
        text = call_model(
            base_url, api_key,
            task.get("model", DEFAULT_MODEL),
            task.get("system", "You are a senior DSP/SDR engineer."),
            task["prompt"],
            max_tokens=task.get("max_tokens", 16384),
            temperature=task.get("temperature", 0.2),
        )
        status = "ok"
    except urllib.error.HTTPError as exc:
        text = f"HTTPError {exc.code}: {exc.read().decode()[:2000]}"
        status = "error"
    except Exception as exc:  # noqa: BLE001 - queremos registrar cualquier fallo
        text = f"{type(exc).__name__}: {exc}"
        status = "error"

    elapsed = time.time() - started
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{name}.md").write_text(text or "", encoding="utf-8")
    return name, status, elapsed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", type=Path, help="JSON con la lista de tareas")
    parser.add_argument("--out", type=Path, default=Path("out"), help="directorio de salida")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()

    base_url = os.getenv("LITELLM_BASE_URL")
    api_key = os.getenv("LITELLM_API_KEY")
    if not base_url or not api_key:
        print("ERROR: define LITELLM_BASE_URL y LITELLM_API_KEY en el entorno.", file=sys.stderr)
        return 2

    tasks = json.loads(args.tasks.read_text(encoding="utf-8"))
    print(f"Lanzando {len(tasks)} subagentes (workers={args.workers})...", flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(run_task, t, base_url, api_key, args.out) for t in tasks]
        for fut in as_completed(futures):
            name, status, elapsed = fut.result()
            print(f"  [{status:5s}] {name:28s} {elapsed:6.1f}s", flush=True)

    print(f"Respuestas en {args.out}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
