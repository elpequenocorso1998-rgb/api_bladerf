"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Sondea una función asíncrona cada `intervalMs`.
 *
 * Encadena las llamadas en vez de usar setInterval a pelo: si el backend
 * tarda más que el intervalo, con setInterval se acumularían peticiones
 * solapadas. Aquí la siguiente solo se programa cuando la anterior termina.
 *
 * Devuelve además `refresh()`, que fuerza una lectura inmediata sin esperar
 * al siguiente tick. Hace falta porque tras una acción del usuario (sintonizar,
 * cambiar ganancia) el estado nuevo debe verse ya, no hasta 700 ms después.
 */
export function usePolling<T>(
  fn: () => Promise<T>,
  intervalMs: number,
  enabled = true,
) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fnRef = useRef(fn);
  fnRef.current = fn;

  // El disparador de refresco manual: cambiar este contador reinicia el
  // efecto, que cancela el temporizador pendiente y vuelve a leer ya.
  const [trigger, setTrigger] = useState(0);
  const refresh = useCallback(() => setTrigger((t) => t + 1), []);

  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;

    const tick = async () => {
      try {
        const result = await fnRef.current();
        if (!alive) return;
        setData(result);
        setError(null);
      } catch (e) {
        if (!alive) return;
        setError(e instanceof Error ? e.message : String(e));
      }
      if (alive) timer = setTimeout(tick, intervalMs);
    };

    tick();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [intervalMs, enabled, trigger]);

  return { data, error, refresh };
}
