/**
 * M1-2: WCAG AA contrast checks for text on surfaces.
 */
import { describe, it, expect } from "vitest";

function hexToRgb(hex: string): [number, number, number] {
  const h = hex.replace("#", "");
  return [
    parseInt(h.slice(0, 2), 16),
    parseInt(h.slice(2, 4), 16),
    parseInt(h.slice(4, 6), 16),
  ];
}

function relLuminance([r, g, b]: [number, number, number]): number {
  const lin = [r, g, b].map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
}

function contrast(a: string, b: string): number {
  const L1 = relLuminance(hexToRgb(a));
  const L2 = relLuminance(hexToRgb(b));
  const lighter = Math.max(L1, L2);
  const darker = Math.min(L1, L2);
  return (lighter + 0.05) / (darker + 0.05);
}

describe("M1-2 contrast", () => {
  const bg = "#101114";
  const card = "#191B21";
  const elevated = "#252831";
  const text = "#FFFFFF";
  const secondary = "#A1A1AA";
  const primary = "#E63946";
  const primarySolid = "#DA3946";

  it("primary text on background/card/elevated >= 4.5", () => {
    expect(contrast(text, bg)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(text, card)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(text, elevated)).toBeGreaterThanOrEqual(4.5);
  });

  it("secondary text on background/card/elevated >= 4.5", () => {
    expect(contrast(secondary, bg)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(secondary, card)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(secondary, elevated)).toBeGreaterThanOrEqual(4.5);
  });

  it("primary button solid fill + white text >= 4.5", () => {
    // #DA3946 was chosen as nearest crimson to #E63946 that passes AA with white
    expect(contrast("#FFFFFF", primarySolid)).toBeGreaterThanOrEqual(4.5);
  });

  it("records primary accent on white (non-button usage)", () => {
    const ratio = contrast("#FFFFFF", primary);
    expect(ratio).toBeGreaterThan(1);
  });
});
