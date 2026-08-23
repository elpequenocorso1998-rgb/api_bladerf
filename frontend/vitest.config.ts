import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Configuración de la suite de tests del frontend.
//
// - jsdom: los componentes son de UI (canvas, <select>, headings...) y no
//   pueden renderizarse en un entorno sin DOM.
// - plugin react: el JSX de los componentes "use client" se transpila igual
//   que en la app (fast-refresh no hace falta, pero el transform sí).
// - alias "@": replica los `paths` de tsconfig.json (@/* = ./*) para que los
//   tests usen exactamente los mismos imports que el resto del código.
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "."),
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./vitest.setup.ts",
  },
});