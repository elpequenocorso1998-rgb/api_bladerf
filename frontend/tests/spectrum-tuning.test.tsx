import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SpectrumChart } from "@/components/SpectrumChart";
import { api, type Spectrum } from "@/lib/api";

// Sintonizar con el ratón sobre el espectro es la interacción principal del
// receptor: si se rompe la aritmética de frecuencia, se sintoniza otra cosa
// sin que nada avise. Estos tests fijan esa aritmética.

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, api: { ...actual.api, tune: vi.fn() } };
});

const tune = api.tune as unknown as ReturnType<typeof vi.fn>;

/** Espectro centrado en 100 MHz con 2 MHz de span: bordes en 99 y 101 MHz. */
const spectrum: Spectrum = {
  center_mhz: 100,
  span_hz: 2_000_000,
  bins: 8,
  rssi_db: -30,
  squelch_db: -45,
  power_db: [-80, -70, -60, -40, -35, -60, -70, -80],
};

beforeEach(() => {
  tune.mockReset();
  tune.mockResolvedValue({ freq_mhz: 100, message: "ok" });
  // getBoundingClientRect devuelve ceros en jsdom; sin ancho no se puede
  // convertir la posición del clic en una fracción del eje.
  vi.spyOn(HTMLCanvasElement.prototype, "getBoundingClientRect").mockReturnValue({
    left: 0, top: 0, width: 1000, height: 240,
    right: 1000, bottom: 240, x: 0, y: 0, toJSON: () => ({}),
  } as DOMRect);
});

describe("sintonizar desde el espectro", () => {
  it("un clic en el centro sintoniza la frecuencia central", () => {
    const { container } = render(<SpectrumChart spectrum={spectrum} />);
    fireEvent.click(container.querySelector("canvas")!, { clientX: 500 });
    expect(tune).toHaveBeenCalledWith(100);
  });

  it("un clic en el borde izquierdo sintoniza centro - span/2", () => {
    const { container } = render(<SpectrumChart spectrum={spectrum} />);
    fireEvent.click(container.querySelector("canvas")!, { clientX: 0 });
    expect(tune).toHaveBeenCalledWith(99);
  });

  it("un clic al 75 % del ancho sintoniza centro + span/4", () => {
    const { container } = render(<SpectrumChart spectrum={spectrum} />);
    fireEvent.click(container.querySelector("canvas")!, { clientX: 750 });
    expect(tune).toHaveBeenCalledWith(100.5);
  });

  it("la rueda desplaza 0,1 MHz y con Shift 1 MHz", () => {
    const { container } = render(<SpectrumChart spectrum={spectrum} />);
    const canvas = container.querySelector("canvas")!;

    fireEvent.wheel(canvas, { deltaY: -1 });
    expect(tune).toHaveBeenLastCalledWith(100.1);

    fireEvent.wheel(canvas, { deltaY: 1 });
    expect(tune).toHaveBeenLastCalledWith(99.9);

    fireEvent.wheel(canvas, { deltaY: -1, shiftKey: true });
    expect(tune).toHaveBeenLastCalledWith(101);
  });

  it("al mover el cursor muestra frecuencia y nivel bajo el puntero", () => {
    const { container } = render(<SpectrumChart spectrum={spectrum} />);
    fireEvent.mouseMove(container.querySelector("canvas")!, { clientX: 500 });
    // 500/1000 = centro -> 100.000 MHz; el bin central vale -35 dBFS.
    expect(screen.getByText("100.000")).toBeInTheDocument();
    expect(screen.getByText("-35.0")).toBeInTheDocument();
  });
});
