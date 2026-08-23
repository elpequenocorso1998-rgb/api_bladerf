import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { API_BASE, ApiError, api } from "@/lib/api";

// Responde como lo hace el backend: body JSON + Content-Type.
// `Response` global de Node 22; no hace falta ninguna librería extra.
function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

// Se usa `API_BASE` importado (no una URL hardcodeada) para que los tests
// valgan tanto con NEXT_PUBLIC_API_URL como sin ella: lo que se verifica es
// la URL *real* que construye cada función, no el valor del env.
describe("lib/api: cada endpoint construye la URL correcta", () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("health() hace GET a /api/health", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ status: "ok" }));

    const r = await api.health();

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${API_BASE}/api/health`);
    // El cliente no fija method en los GET: fetch lo pone por defecto.
    expect(init.method ?? "GET").toBe("GET");
    expect(r).toEqual({ status: "ok" });
  });

  it("tune(94.9) hace POST a /api/rx/tune con body JSON {freq: 94.9}", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ freq_mhz: 94.9, message: "Sintonizado" }),
    );

    const r = await api.tune(94.9);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${API_BASE}/api/rx/tune`);
    expect(init.method).toBe("POST");
    expect(init.body).toBe(JSON.stringify({ freq: 94.9 }));
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe(
      "application/json",
    );
    expect(r).toEqual({ freq_mhz: 94.9, message: "Sintonizado" });
  });

  it("channels('VHF FM') codifica la banda con encodeURIComponent", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ count: 0, channels: [] }));

    await api.channels("VHF FM");

    const [url] = fetchMock.mock.calls[0] as [string];
    expect(url).toBe(
      `${API_BASE}/api/bands/channels?band=${encodeURIComponent("VHF FM")}`,
    );
  });

  it("lookup(514) consulta /api/bands/lookup?freq_mhz=514", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ freq_mhz: 514, band: null, tx_allowed: true, tx_reason: "" }),
    );

    await api.lookup(514);

    const [url] = fetchMock.mock.calls[0] as [string];
    expect(url).toBe(`${API_BASE}/api/bands/lookup?freq_mhz=514`);
  });

  it("clearDiscovered() hace DELETE a /api/rx/discovered", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ message: "OK" }));

    await api.clearDiscovered();

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${API_BASE}/api/rx/discovered`);
    expect(init.method).toBe("DELETE");
  });

  it("un 400 lanza ApiError con el mensaje del backend tal cual", async () => {
    // Es el caso real del plan de bandas: el backend rechaza emitir sobre
    // banda de difusión y devuelve el motivo completo. La UI muestra
    // err.message sin tocarlo, así que debe llegar íntegro.
    const backendMsg =
      "TX bloqueado: 94.9000 MHz cae en «Broadcast FM» (WFM), donde emitir sin licencia es ilegal";
    fetchMock.mockResolvedValueOnce(jsonResponse({ error: backendMsg }, 400));

    let caught: unknown;
    try {
      await api.txTune(94.9);
    } catch (e) {
      caught = e;
    }

    expect(caught).toBeInstanceOf(ApiError);
    const err = caught as ApiError;
    expect(err.name).toBe("ApiError");
    expect(err.status).toBe(400);
    expect(err.message).toBe(backendMsg);
  });

  it("un 200 con body JSON devuelve el body parseado", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ bands: [] }));

    const r = await api.bands();

    expect(r).toEqual({ bands: [] });
  });
});