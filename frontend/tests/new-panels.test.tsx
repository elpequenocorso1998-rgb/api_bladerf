import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AudioPlayer } from "@/components/AudioPlayer";
import { StationList } from "@/components/StationList";
import { TxPanel } from "@/components/TxPanel";

// Smoke tests de los paneles añadidos (TX, audio, emisoras) en su estado
// inicial, sin datos del backend: es el arranque real de la app.

describe("TxPanel sin datos", () => {
  it("status=null: pinta el aviso legal y deja 'Emitir' deshabilitado", () => {
    // Sin status no hay verificación de banda -> emitir debe estar bloqueado:
    // el plan de bandas es la última línea de defensa y no se asume en verde.
    // (Con status=null el useEffect no llama a api.lookup, no hace falta
    // mockear fetch aquí.)
    render(<TxPanel status={null} />);
    expect(
      screen.getByRole("heading", { name: "Panel de emisión (TX)" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Emitir sin licencia es ilegal/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Emitir" }),
    ).toBeDisabled();
  });
});

describe("AudioPlayer sin datos", () => {
  it("status=null: renderiza el botón play sin arrancar nada", () => {
    // El AudioContext solo se crea al pulsar (gesto de autoplay), así que con
    // solo renderizar no debe haber side effects de audio en jsdom. El
    // pipeline ahora vive en el Dashboard (ver page.tsx); aquí se inyecta
    // el estado del hook como prop, tal y como lo hace la página real.
    const audio = {
      play: vi.fn(),
      pause: vi.fn(),
      playing: false,
      volume: 0.8,
      setVolume: vi.fn(),
      squelchOpen: false,
      levelDb: -120,
    };
    render(<AudioPlayer status={null} audio={audio} />);
    expect(
      screen.getByRole("heading", { name: "Audio RX" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Reproducir" }),
    ).toBeInTheDocument();
    expect(screen.getByText("squelch: sin señal")).toBeInTheDocument();
  });
});

describe("StationList sin datos", () => {
  it("backend vacío: lista vacía y botón limpiar", async () => {
    // usePolling dispara api.discovered() al montar -> fetch. Se simula un
    // backend sin emisoras para no depender de la red real.
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        new Response(
          JSON.stringify({ status: "stopped", total_found: 0, stations: {} }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    vi.stubGlobal("fetch", fetchMock);

    try {
      render(<StationList onTuned={() => {}} />);
      expect(
        screen.getByRole("heading", { name: "Emisoras encontradas" }),
      ).toBeInTheDocument();
      await waitFor(() =>
        expect(screen.getByText(/Sin emisoras todavía/)).toBeInTheDocument(),
      );
      expect(
        screen.getByRole("button", { name: "Limpiar lista" }),
      ).toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});