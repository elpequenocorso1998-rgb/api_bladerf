"use client";

/**
 * Barras de intensidad de señal, estilo "cobertura de móvil".
 *
 * El número en dBFS ya está en la cabecera; esto es la lectura instantánea a
 * simple vista sin tener que interpretar una escala logarítmica — igual que
 * las barras de cobertura de un teléfono, que nadie lee en dBm.
 */
const THRESHOLDS = [-70, -55, -40, -25]; // dBFS: 1, 2, 3, 4 barras activas

export function SignalBars({ dbfs }: { dbfs: number }) {
  const active = THRESHOLDS.filter((t) => dbfs >= t).length;
  return (
    <span className="signal-bars" title={`${dbfs.toFixed(1)} dBFS`}>
      {[0, 1, 2, 3].map((i) => (
        <span
          key={i}
          className={i < active ? "bar on" : "bar"}
          style={{ height: `${5 + i * 3.5}px` }}
        />
      ))}
    </span>
  );
}
