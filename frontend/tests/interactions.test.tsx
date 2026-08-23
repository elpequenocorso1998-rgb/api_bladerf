import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AnalyzePanel } from "@/components/AnalyzePanel";
import { BandBrowser } from "@/components/BandBrowser";
import { ControlPanel } from "@/components/ControlPanel";
import {
  API_BASE,
  type AnalyzeResult,
  type Band,
  type Channel,
  type Status,
} from "@/lib/api";

// Tests de interacción: clics y cambios de control que deben provocar
// llamadas API concretas. fetch se simula con vi.stubGlobal (mismo patrón
// que components.test.tsx): sin red real, con Response reales.

/** Status "de fábrica" completo. `overrides` sustituye claves a nivel
 *  superior (para anidar, p. ej. rx_telemetry.muted, se esparce a mano en
 *  cada test). */
function makeStatus(overrides: Partial<Status> = {}): Status {
  return {
    hardware: { rx_enabled: true, tx_enabled: false, backend: "bladerf" },
    frequency_mhz: { rx: 94.9, tx: 0 },
    limits_mhz: { min: 47, max: 6000 },
    gain_db: { rx: 45, tx: 0, min: 0, max: 60 },
    rx_telemetry: {
      current_rssi_db: -60,
      squelch_threshold_db: -45,
      is_scanning: false,
      muted: false,
    },
    scanner: { min_mhz: 88, max_mhz: 108, step_mhz: 0.1, stations_found: 0 },
    tx_parameters: {
      mode: "fm",
      available_modes: ["fm"],
      mode_descriptions: { fm: "FM analógica" },
      amplitude: 0.5,
      volume: 0.5,
      paused: true,
      file: null,
    },
    ...overrides,
  };
}

const jsonResponse = (body: unknown) =>
  new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });

describe("ControlPanel — interacciones que llaman a la API", () => {
  it("mover el slider de squelch y soltarlo -> POST /api/rx/squelch con el threshold nuevo", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ message: "Squelch fijado" }));
    vi.stubGlobal("fetch", fetchMock);

    try {
      render(<ControlPanel status={null} onChanged={() => {}} />);

      // TRAMPA DE ACCESIBILIDAD: el panel tiene DOS <input type="range">
      // (ganancia y squelch) y ninguno de sus <label> está asociado a su
      // <input> (no hay htmlFor ni envoltorio), así que getByLabelText no
      // resuelve a ninguno. Se localiza el de squelch por el texto de su
      // label ("Squelch ·") y se toma el <input> contiguo dentro del mismo
      // .field.
      const squelchField = screen.getByText(/Squelch ·/).closest(".field");
      const squelchSlider = squelchField?.querySelector("input[type='range']");
      expect(squelchSlider).toBeInstanceOf(HTMLInputElement);
      if (!(squelchSlider instanceof HTMLInputElement)) {
        throw new Error("slider de squelch no encontrado");
      }

      // TRAMPA: el handler onMouseUp llama a api.setSquelch(squelch) con el
      // valor del estado de la última render. Primero change (actualiza el
      // estado) y DESPUÉS mouseUp: si se disparara solo mouseUp, se enviaría
      // el valor anterior (-45), no el nuevo.
      fireEvent.change(squelchSlider, { target: { value: "-30" } });
      fireEvent.mouseUp(squelchSlider);

      await waitFor(() => {
        expect(fetchMock).toHaveBeenCalledWith(
          `${API_BASE}/api/rx/squelch`,
          expect.objectContaining({
            method: "POST",
            body: JSON.stringify({ threshold: -30 }),
          }),
        );
      });
      // El mensaje de confirmación se pinta tras resolver el fetch: esperar
      // a que aparezca también descarta actualizaciones pendientes (act).
      await waitFor(() =>
        expect(screen.getByText("Squelch fijado")).toBeInTheDocument(),
      );
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("muted=false: botón 'Silenciar' -> POST /api/rx/mute {\"mute\":true}", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ message: "Silenciado" }));
    vi.stubGlobal("fetch", fetchMock);

    try {
      render(<ControlPanel status={makeStatus()} onChanged={() => {}} />);
      fireEvent.click(screen.getByRole("button", { name: "Silenciar" }));

      await waitFor(() => {
        expect(fetchMock).toHaveBeenCalledWith(
          `${API_BASE}/api/rx/mute`,
          expect.objectContaining({
            method: "POST",
            body: JSON.stringify({ mute: true }),
          }),
        );
      });
      await waitFor(() =>
        expect(screen.getByText("Silenciado")).toBeInTheDocument(),
      );
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("muted=true: botón 'Quitar silencio' -> POST /api/rx/mute {\"mute\":false}", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ message: "Silencio quitado" }));
    vi.stubGlobal("fetch", fetchMock);

    try {
      const base = makeStatus();
      render(
        <ControlPanel
          status={{
            ...base,
            rx_telemetry: { ...base.rx_telemetry, muted: true },
          }}
          onChanged={() => {}}
        />,
      );
      fireEvent.click(screen.getByRole("button", { name: "Quitar silencio" }));

      await waitFor(() => {
        expect(fetchMock).toHaveBeenCalledWith(
          `${API_BASE}/api/rx/mute`,
          expect.objectContaining({
            method: "POST",
            body: JSON.stringify({ mute: false }),
          }),
        );
      });
      await waitFor(() =>
        expect(screen.getByText("Silencio quitado")).toBeInTheDocument(),
      );
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("escribir '100.5' y pulsar 'Sintonizar' -> POST /api/rx/tune {\"freq\":100.5}", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        jsonResponse({ freq_mhz: 100.5, message: "Sintonizado" }),
      );
    vi.stubGlobal("fetch", fetchMock);

    try {
      render(<ControlPanel status={null} onChanged={() => {}} />);

      // TRAMPA DE ACCESIBILIDAD: el <label>Frecuencia (MHz)</label> es un
      // hermano del input (sin htmlFor), así que getByLabelText falla. Es el
      // único input type=number del panel -> role implícito "spinbutton".
      const freqInput = screen.getByRole("spinbutton");
      fireEvent.change(freqInput, { target: { value: "100.5" } });
      fireEvent.click(screen.getByRole("button", { name: "Sintonizar" }));

      await waitFor(() => {
        expect(fetchMock).toHaveBeenCalledWith(
          `${API_BASE}/api/rx/tune`,
          expect.objectContaining({
            method: "POST",
            body: JSON.stringify({ freq: 100.5 }),
          }),
        );
      });
      await waitFor(() =>
        expect(screen.getByText("Sintonizado")).toBeInTheDocument(),
      );
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("AnalyzePanel — interacciones que llaman a la API", () => {
  it("'Identificar estándar' -> /api/analyze y pinta la detección", async () => {
    const result: AnalyzeResult = {
      samples: 182_784,
      sample_rate: 9_142_857,
      center_freq_mhz: 514,
      rssi_db: -55.2,
      clipping_fraction: 0,
      band: null,
      detections: [
        {
          standard: "DVB-T 8K",
          confidence: 0.98,
          center_freq_mhz: 514,
          bandwidth_khz: 7600,
          snr_db: 20,
          details: {
            n_fft: 8192,
            subcarrier_spacing_hz: 1116.07,
            spacing_error_pct: 0.05,
            guard_fraction_snapped: 0.0313,
            notes: "ok",
          },
        },
      ],
    };
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(result));
    vi.stubGlobal("fetch", fetchMock);

    try {
      render(<AnalyzePanel />);
      fireEvent.click(
        screen.getByRole("button", { name: "Identificar estándar" }),
      );

      // TRAMPA: durante la petición el botón se deshabilita y cambia a
      // "Analizando…", y los textos de la detección solo existen tras
      // resolver el fetch mock; de ahí el waitFor.
      await waitFor(() =>
        expect(screen.getByText("DVB-T 8K")).toBeInTheDocument(),
      );
      expect(screen.getByText("8192")).toBeInTheDocument();
      // El panel pinta subcarrier_spacing_hz con toFixed(2) + " Hz".
      expect(screen.getByText("1116.07 Hz")).toBeInTheDocument();

      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(fetchMock).toHaveBeenCalledWith(
        `${API_BASE}/api/analyze`,
        expect.anything(),
      );
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("BandBrowser — interacciones que llaman a la API", () => {
  it("elegir banda lista sus canales y al pulsar uno sintoniza su frecuencia", async () => {
    const band: Band = {
      name: "FM",
      start_mhz: 87.5,
      stop_mhz: 108,
      standard: "FM estereofónico",
      channel_bw_khz: 200,
      suggested_sample_rate_msps: 2,
      tx_allowed: false,
      notes: "",
    };
    const channels: Channel[] = [
      { band: "FM", label: "Canal 2R", center_mhz: 100.5, bandwidth_khz: 200 },
      { band: "FM", label: "Canal 3A", center_mhz: 105.8, bandwidth_khz: 200 },
    ];

    // Un único mock de fetch que despacha por URL: al montar, el componente
    // pide /bands; al elegir banda, /bands/channels?band=FM; al pulsar un
    // canal, POST /rx/tune.
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === `${API_BASE}/api/bands`) {
        return jsonResponse({ bands: [band] });
      }
      if (url === `${API_BASE}/api/bands/channels?band=FM`) {
        return jsonResponse({ count: channels.length, channels });
      }
      if (url === `${API_BASE}/api/rx/tune`) {
        return jsonResponse({ freq_mhz: 100.5, message: "Sintonizado" });
      }
      throw new Error(`fetch no esperada en el mock: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    try {
      render(<BandBrowser onTuned={() => {}} />);

      const select = screen.getByRole("combobox");
      // Esperar a que api.bands() resuelva y pinte la opción de la banda.
      await waitFor(() => {
        expect(
          within(select).getByRole("option", { name: /^FM / }),
        ).toBeInTheDocument();
      });

      fireEvent.change(select, { target: { value: "FM" } });

      await waitFor(() => {
        expect(screen.getByText("Canal 2R")).toBeInTheDocument();
      });
      expect(screen.getByText("100.500 MHz")).toBeInTheDocument();

      // TRAMPA DE ACCESIBILIDAD: cada canal es un <div class="list-item">
      // con onClick, no un <button>: no expone role button ni nombre
      // accesible propio. Se pulsa por el texto de su etiqueta (el clic
      // burbujea hasta el div con el handler).
      fireEvent.click(screen.getByText("Canal 2R"));

      await waitFor(() => {
        expect(fetchMock).toHaveBeenCalledWith(
          `${API_BASE}/api/rx/tune`,
          expect.objectContaining({
            method: "POST",
            body: JSON.stringify({ freq: 100.5 }),
          }),
        );
      });
    } finally {
      vi.unstubAllGlobals();
    }
  });
});