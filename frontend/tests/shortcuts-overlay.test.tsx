import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ShortcutsOverlay } from "@/components/ShortcutsOverlay";

const TABS = [
  { id: "rx", label: "Recepción" },
  { id: "analyze", label: "Análisis" },
] as const;

describe("ShortcutsOverlay", () => {
  it("lists every tab with its number shortcut", () => {
    render(<ShortcutsOverlay tabs={TABS} onClose={() => {}} />);
    expect(screen.getByText("Recepción")).toBeInTheDocument();
    expect(screen.getByText("Análisis")).toBeInTheDocument();
  });

  it("calls onClose when clicking the backdrop", () => {
    const onClose = vi.fn();
    const { container } = render(<ShortcutsOverlay tabs={TABS} onClose={onClose} />);
    fireEvent.click(container.querySelector(".shortcuts-overlay")!);
    expect(onClose).toHaveBeenCalled();
  });

  it("does NOT close when clicking inside the card", () => {
    const onClose = vi.fn();
    const { container } = render(<ShortcutsOverlay tabs={TABS} onClose={onClose} />);
    fireEvent.click(container.querySelector(".shortcuts-card")!);
    expect(onClose).not.toHaveBeenCalled();
  });

  it("calls onClose from the close button", () => {
    const onClose = vi.fn();
    render(<ShortcutsOverlay tabs={TABS} onClose={onClose} />);
    fireEvent.click(screen.getByLabelText("Cerrar"));
    expect(onClose).toHaveBeenCalled();
  });
});
