import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { GsmPanel } from "@/components/GsmPanel";
import { api } from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    api: { ...actual.api, gsmScan: vi.fn(), aiJob: vi.fn(), tune: vi.fn() },
  };
});

const gsmScan = api.gsmScan as unknown as ReturnType<typeof vi.fn>;
const aiJob = api.aiJob as unknown as ReturnType<typeof vi.fn>;

describe("GsmPanel", () => {
  beforeEach(() => {
    gsmScan.mockReset();
    aiJob.mockReset();
  });

  it("renders with the GSM900 band selected by default", () => {
    render(<GsmPanel onTuned={() => {}} />);
    expect(screen.getByText("Buscar en GSM900")).toBeInTheDocument();
  });

  it("switching to DCS1800 updates the scan button label", () => {
    render(<GsmPanel onTuned={() => {}} />);
    fireEvent.click(screen.getByText(/DCS1800/));
    expect(screen.getByText("Buscar en DCS1800")).toBeInTheDocument();
  });

  it("shows found ARFCN sorted results after a completed scan", async () => {
    gsmScan.mockResolvedValue({ id: "job1", kind: "gsm_scan", status: "pending" });
    aiJob.mockResolvedValue({
      id: "job1",
      status: "done",
      result: {
        band: "GSM900",
        channels_scanned: 124,
        scan_gain_db: 39,
        found: [
          {
            freq_mhz: 944.2,
            confidence: 0.57,
            tone_fraction: 0.6,
            offset_hz: 68273,
            offset_error_pct: 0.83,
            arfcn: { arfcn: 46, band: "GSM900" },
          },
        ],
      },
    });

    render(<GsmPanel onTuned={() => {}} />);
    fireEvent.click(screen.getByText("Buscar en GSM900"));

    await waitFor(() => expect(screen.getByText(/ARFCN 46/)).toBeInTheDocument());
    expect(screen.getByText("944.2 MHz")).toBeInTheDocument();
    expect(screen.getByText("1 con FCCH")).toBeInTheDocument();
  });

  it("tunes to the frequency when a result is clicked", async () => {
    const tune = api.tune as unknown as ReturnType<typeof vi.fn>;
    tune.mockResolvedValue({ freq_mhz: 944.2, message: "ok" });
    gsmScan.mockResolvedValue({ id: "job1", kind: "gsm_scan", status: "pending" });
    aiJob.mockResolvedValue({
      id: "job1",
      status: "done",
      result: {
        band: "GSM900",
        channels_scanned: 1,
        scan_gain_db: 39,
        found: [{ freq_mhz: 944.2, confidence: 0.57, tone_fraction: 0.6,
                  offset_hz: 68273, offset_error_pct: 0.83,
                  arfcn: { arfcn: 46, band: "GSM900" } }],
      },
    });

    render(<GsmPanel onTuned={() => {}} />);
    fireEvent.click(screen.getByText("Buscar en GSM900"));
    await waitFor(() => screen.getByText(/ARFCN 46/));
    fireEvent.click(screen.getByText(/ARFCN 46/).closest(".list-item")!);
    expect(tune).toHaveBeenCalledWith(944.2);
  });

  it("shows the backend error message on failure", async () => {
    gsmScan.mockResolvedValue({ id: "job1", kind: "gsm_scan", status: "pending" });
    aiJob.mockResolvedValue({ id: "job1", status: "error", error: "No hay ninguna BladeRF conectada" });

    render(<GsmPanel onTuned={() => {}} />);
    fireEvent.click(screen.getByText("Buscar en GSM900"));
    await waitFor(() =>
      expect(screen.getByText("No hay ninguna BladeRF conectada")).toBeInTheDocument(),
    );
  });
});
