import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// `@testing-library/jest-dom/vitest` registra en `expect()` los matchers de
// DOM (toBeInTheDocument, toHaveTextContent, ...).

// Vitest sin `globals: true` no activa la limpieza automática de
// Testing Library (esta mira el afterEach global), así que se registra a
// mano: de lo contrario el render de un test se quedaría en el DOM y las
// queries de getBy* del siguiente test encontrarían elementos duplicados.
afterEach(() => {
  cleanup();
});
// jsdom no implementa canvas: `getContext("2d")` devuelve null y cualquier
// componente que dibuje reventaría al renderizar. Se instala un contexto 2D
// de mentira con las operaciones que usa SpectrumChart, para poder testear
// la lógica de interacción (sintonizar con clic o rueda) sin arrastrar la
// dependencia nativa `canvas`, que hay que compilar.
const stubContext = () =>
  new Proxy(
    {
      canvas: { width: 800, height: 240 },
      measureText: () => ({ width: 10 }),
      createLinearGradient: () => ({ addColorStop: () => {} }),
      createImageData: (w: number, h: number) => ({
        data: new Uint8ClampedArray(w * h * 4),
        width: w,
        height: h,
      }),
      getImageData: (_x: number, _y: number, w: number, h: number) => ({
        data: new Uint8ClampedArray(w * h * 4),
        width: w,
        height: h,
      }),
    } as Record<string, unknown>,
    {
      // Cualquier otro método de dibujo (fillRect, stroke, arc...) es un no-op.
      get: (target, prop) =>
        prop in target ? target[prop as string] : () => undefined,
      set: () => true,
    },
  );

HTMLCanvasElement.prototype.getContext = (() =>
  stubContext()) as unknown as HTMLCanvasElement["getContext"];
