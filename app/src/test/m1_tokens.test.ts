/**
 * M1-1: Tokens match the specified palette exactly.
 * Run: npx vitest run src/test/m1_tokens.test.ts
 * Or: node --experimental-strip-types / equivalent after build.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, it, expect } from "vitest";

const EXPECTED: Record<string, string> = {
  "--color-background": "#101114",
  "--color-sidebar": "#141519",
  "--color-card": "#191B21",
  "--color-elevated": "#252831",
  "--color-primary": "#E63946",
  "--color-secondary": "#865DFF",
  "--color-text": "#FFFFFF",
  "--color-text-secondary": "#A1A1AA",
};

describe("M1-1 design tokens", () => {
  it("tokens.css contains exact Crimson Studio palette", () => {
    const css = readFileSync(
      resolve(__dirname, "../styles/tokens.css"),
      "utf8",
    );
    for (const [name, value] of Object.entries(EXPECTED)) {
      const re = new RegExp(`${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*:\\s*${value}`, "i");
      expect(css).toMatch(re);
    }
  });
});
