import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AnalyzePanel } from "@/components/AnalyzePanel";
import { BandBrowser } from "@/components/BandBrowser";
import { ControlPanel } from "@/components/ControlPanel";
import { SpectrumChart } from "@/components/SpectrumChart";

// Smoke tests: todos los componentes tienen que renderizar en su estado
// inicial (sin datos aún) sin lanzar excepción. Es el estado real de la
// app durante el arranque, antes de que el socket emita el primer dato.

describe("componentes sin datos (props null / vacías)", () => {
  it("SpectrumChart con spectrum=null muestra el estado 'esperando'", () => {
    render(<SpectrumChart spectrum={null} />);
    // El encabezado es fijo ("Espectro"); el estado de espera se indica en
    // un chip aparte, para que el título no baile en cada trama.
    expect(
      screen.getByRole("heading", { name: "Espectro" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/esperando datos/)).toBeInTheDocument();
  });

  it("SpectrumChart anuncia que se puede sintonizar con el ratón", () => {
    render(<SpectrumChart spectrum={null} />);
    expect(screen.getByText(/Clic para sintonizar/)).toBeInTheDocument();
  });

  it("ControlPanel con status=null renderiza los controles", () => {
    render(<ControlPanel status={null} onChanged={() => {}} />);
    expect(
      screen.getByRole("heading", { name: "Control de recepción" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Sintonizar" }),
    ).toBeInTheDocument();
  });

  it("AnalyzePanel renderiza sin resultados previos", () => {
    render(<AnalyzePanel />);
    expect(
      screen.getByRole("heading", { name: "Análisis de señal" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Identificar estándar" }),
    ).toBeInTheDocument();
  });

  it("BandBrowser renderiza aunque la carga de bandas resuelva vacía", async () => {
    // Su useEffect llama a api.bands() -> fetch. Se simula un backend que
    // responde con {bands: []} para que el test no haga peticiones reales
    // ni dependa de que el backend esté levantado.
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify({ bands: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    vi.stubGlobal("fetch", fetchMock);

    try {
      render(<BandBrowser onTuned={() => {}} />);
      expect(
        screen.getByRole("heading", { name: "Plan de bandas" }),
      ).toBeInTheDocument();

      // El fetch del useEffect se dispara al montar; se espera a que
      // resuelva y aplique el setState para que el test termine con el
      // componente en un estado consistente (y sin peticiones "colgando").
      await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
      expect(screen.getByText("Elegir banda…")).toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});