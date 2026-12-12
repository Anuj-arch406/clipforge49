/**
 * M1-8: focus rings and prefers-reduced-motion present in CSS.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, it, expect } from "vitest";

describe("M1-8 a11y CSS", () => {
  const css = readFileSync(resolve(__dirname, "../styles/index.css"), "utf8");

  it("defines focus-visible styles", () => {
    expect(css).toMatch(/:focus-visible/);
  });

  it("honors prefers-reduced-motion", () => {
    expect(css).toMatch(/prefers-reduced-motion:\s*reduce/);
  });
});
