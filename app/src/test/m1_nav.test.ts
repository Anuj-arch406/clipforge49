/**
 * Navigation destinations and honest empty states.
 * Reflects current M0–M8 availability (not the original M1-only scaffold).
 */
import { readFileSync, readdirSync } from "node:fs";
import { resolve, join } from "node:path";
import { describe, it, expect } from "vitest";
import { NAV_ITEMS } from "../components/layout/nav";

/** Pages that ship real UI (not NotAvailable placeholders). */
const IMPLEMENTED_FEATURE_DIRS = new Set([
  "dashboard",
  "projects",
  "processing",
  "clips",
  "settings",
  "captions", // M8: real caption UI
  "calendar", // M9: scheduling
  "accounts", // M9: YouTube / Instagram connections
]);

/** Feature dirs that must still show planned-for / NotAvailable messaging. */
const PLACEHOLDER_FEATURE_DIRS = new Set([
  "editor",
  "brand",
  "analytics",
]);

describe("navigation destinations", () => {
  it("defines all designed destinations", () => {
    const ids = NAV_ITEMS.map((n) => n.id);
    expect(ids).toEqual(
      expect.arrayContaining([
        "dashboard",
        "projects",
        "processing",
        "clips",
        "editor",
        "captions",
        "brand",
        "calendar",
        "accounts",
        "analytics",
        "settings",
      ]),
    );
  });

  it("marks implemented pages as available (milestone null)", () => {
    const available = NAV_ITEMS.filter((n) => n.milestone === null).map((n) => n.id);
    expect(available).toEqual(
      expect.arrayContaining(["dashboard", "projects", "processing", "clips", "settings"]),
    );
    // Implemented destinations must not still carry a future milestone label
    for (const id of ["dashboard", "projects", "processing", "clips", "settings"]) {
      const item = NAV_ITEMS.find((n) => n.id === id);
      expect(item, `${id} missing from NAV_ITEMS`).toBeDefined();
      expect(item!.milestone, `${id} should be available`).toBeNull();
    }
  });

  it("keeps unfinished destinations behind accurate milestone metadata", () => {
    const byId = Object.fromEntries(NAV_ITEMS.map((n) => [n.id, n]));
    expect(byId.editor.milestone).toBe("M7");
    expect(byId.captions.milestone).toBe("M8");
    expect(byId.brand.milestone).toBe("Later");
    expect(byId.calendar.milestone).toBe("M9");
    expect(byId.accounts.milestone).toBe("M9");
    expect(byId.analytics.milestone).toBe("Later");
  });
});

describe("honest empty states", () => {
  it("placeholder pages contain planned-for messaging", () => {
    const featuresDir = resolve(__dirname, "../features");
    const dirs = readdirSync(featuresDir);
    for (const d of dirs) {
      if (!PLACEHOLDER_FEATURE_DIRS.has(d)) continue;
      const files = readdirSync(join(featuresDir, d)).filter((f) => f.endsWith(".tsx"));
      expect(files.length).toBeGreaterThan(0);
      for (const f of files) {
        const src = readFileSync(join(featuresDir, d, f), "utf8");
        expect(src).toMatch(/Not available yet|NotAvailable|planned for/i);
        // No hard-coded fake stats
        expect(src).not.toMatch(/\b(1,?234|99%|views|subscribers)\b/i);
      }
    }
  });

  it("implemented feature pages do not use NotAvailable placeholders", () => {
    const featuresDir = resolve(__dirname, "../features");
    for (const d of IMPLEMENTED_FEATURE_DIRS) {
      const files = readdirSync(join(featuresDir, d)).filter((f) => f.endsWith(".tsx"));
      expect(files.length, `expected page under features/${d}`).toBeGreaterThan(0);
      for (const f of files) {
        const src = readFileSync(join(featuresDir, d, f), "utf8");
        expect(src, `${d}/${f} should not be a NotAvailable stub`).not.toMatch(
          /NotAvailable/,
        );
        // Still ban fabricated vanity metrics
        expect(src).not.toMatch(/\b(1,?234|99%|subscribers)\b/i);
      }
    }
  });

  it("ClipsPage loads candidates through the API", () => {
    const src = readFileSync(
      resolve(__dirname, "../features/clips/ClipsPage.tsx"),
      "utf8",
    );
    expect(src).toMatch(/api\.listProjectClips|listProjectClips/);
    expect(src).toMatch(/EmptyState/);
    expect(src).toMatch(/No clip candidates yet|no clip candidates/i);
    expect(src).not.toMatch(/NotAvailable/);
  });

  it("ProcessingPage loads jobs through the API", () => {
    const src = readFileSync(
      resolve(__dirname, "../features/processing/ProcessingPage.tsx"),
      "utf8",
    );
    expect(src).toMatch(/api\.listJobs|listJobs/);
    expect(src).toMatch(/EmptyState|No (jobs|active)/i);
    expect(src).not.toMatch(/NotAvailable/);
  });

  it("dashboard does not hard-code fake project counts", () => {
    const src = readFileSync(
      resolve(__dirname, "../features/dashboard/DashboardPage.tsx"),
      "utf8",
    );
    expect(src).toMatch(/No projects yet/);
    expect(src).not.toMatch(/projects:\s*[1-9]/);
  });
});
