"use client";

import { useEffect } from "react";
import { IconClose, IconKeyboard } from "@/components/icons";

interface TabDef {
  id: string;
  label: string;
}

/**
 * Chuleta de atajos de teclado, en un overlay ligero.
 *
 * Existe porque un atajo que nadie descubre no sirve de nada: el botón
 * flotante con "?" siempre visible es la pista, y pulsar "?" o Escape abre y
 * cierra esto. No es un modal de verdad (sin foco atrapado, sin gestión de
 * pila): para una chuleta de referencia rápida basta con clic fuera o Esc.
 */
export function ShortcutsOverlay({
  tabs,
  onClose,
}: {
  tabs: readonly TabDef[];
  onClose: () => void;
}) {
  useEffect(() => {
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = "";
    };
  }, []);

  return (
    <div className="shortcuts-overlay" onClick={onClose}>
      <div className="shortcuts-card" onClick={(e) => e.stopPropagation()}>
        <h3>
          <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <IconKeyboard /> Atajos de teclado
          </span>
          <button className="close-btn" onClick={onClose} aria-label="Cerrar">
            <IconClose />
          </button>
        </h3>

        {tabs.map((t, i) => (
          <div key={t.id} className="shortcut-row">
            <span>{t.label}</span>
            <kbd>{i + 1}</kbd>
          </div>
        ))}
        <div className="shortcut-row">
          <span>Sintonizar en el espectro</span>
          <kbd>clic</kbd>
        </div>
        <div className="shortcut-row">
          <span>Desplazar sintonía</span>
          <kbd>rueda</kbd>
        </div>
        <div className="shortcut-row">
          <span>Desplazar 1 MHz</span>
          <kbd>Shift + rueda</kbd>
        </div>
        <div className="shortcut-row">
          <span>Esta ayuda</span>
          <kbd>?</kbd>
        </div>
        <div className="shortcut-row">
          <span>Cerrar</span>
          <kbd>Esc</kbd>
        </div>
      </div>
    </div>
  );
}
