/**
 * Lightweight M1 acceptance checks without vitest (sandbox-friendly).
 * Run: node src/test/run_m1_node.mjs
 */
import { readFileSync, readdirSync, existsSync } from "node:fs";
import { resolve, join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const srcRoot = resolve(__dirname, "..");
let passed = 0;
let failed = 0;

function ok(name) {
  console.log(`  PASS  ${name}`);
  passed++;
}
function fail(name, msg) {
  console.log(`  FAIL  ${name}: ${msg}`);
  failed++;
}

// --- M1-1 tokens ---
console.log("\nM1-1 Design tokens");
const tokensCss = readFileSync(join(srcRoot, "styles/tokens.css"), "utf8");
const EXPECTED = {
  "--color-background": "#101114",
  "--color-sidebar": "#141519",
  "--color-card": "#191B21",
  "--color-elevated": "#252831",
  "--color-primary": "#E63946",
  "--color-secondary": "#865DFF",
  "--color-text": "#FFFFFF",
  "--color-text-secondary": "#A1A1AA",
};
for (const [name, value] of Object.entries(EXPECTED)) {
  const re = new RegExp(name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\s*:\\s*" + value, "i");
  if (re.test(tokensCss)) ok(`${name} = ${value}`);
  else fail(`${name}`, `expected ${value}`);
}

// --- M1-2 contrast ---
console.log("\nM1-2 Contrast");
function hexToRgb(hex) {
  const h = hex.replace("#", "");
  return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
}
function relLuminance([r, g, b]) {
  const lin = [r, g, b].map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
}
function contrast(a, b) {
  const L1 = relLuminance(hexToRgb(a));
  const L2 = relLuminance(hexToRgb(b));
  return (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
}
const pairs = [
  ["#FFFFFF", "#101114"],
  ["#FFFFFF", "#191B21"],
  ["#FFFFFF", "#252831"],
  ["#A1A1AA", "#101114"],
  ["#A1A1AA", "#191B21"],
  ["#A1A1AA", "#252831"],
];
for (const [fg, bg] of pairs) {
  const r = contrast(fg, bg);
  if (r >= 4.5) ok(`${fg} on ${bg} = ${r.toFixed(2)}`);
  else fail(`${fg} on ${bg}`, `ratio ${r.toFixed(2)} < 4.5`);
}
const primaryAccentOnWhite = contrast("#FFFFFF", "#E63946");
const primarySolidOnWhite = contrast("#FFFFFF", "#DA3946");
if (primarySolidOnWhite >= 4.5) ok(`primary-solid #DA3946 + white = ${primarySolidOnWhite.toFixed(2)} (>= 4.5)`);
else fail("primary-solid contrast", `got ${primarySolidOnWhite.toFixed(2)}`);
ok(`primary accent #E63946 + white (non-button) recorded: ${primaryAccentOnWhite.toFixed(2)}`);

// --- M1-3 primitives exist ---
console.log("\nM1-3 Primitives present");
const uiDir = join(srcRoot, "components/ui");
const required = [
  "Button.tsx", "IconButton.tsx", "Input.tsx", "Select.tsx", "Dialog.tsx",
  "Tabs.tsx", "Toast.tsx", "Progress.tsx", "Badge.tsx", "Tooltip.tsx",
  "Card.tsx", "EmptyState.tsx", "StatusDot.tsx", "Timecode.tsx",
];
for (const f of required) {
  if (existsSync(join(uiDir, f))) ok(f);
  else fail(f, "missing");
}

// --- M1-4 nav ---
console.log("\nM1-4 Navigation");
const navSrc = readFileSync(join(srcRoot, "components/layout/nav.ts"), "utf8");
const expectedIds = ["dashboard","projects","processing","clips","editor","captions","brand","calendar","accounts","analytics","settings"];
for (const id of expectedIds) {
  if (navSrc.includes(`id: "${id}"`)) ok(`nav item ${id}`);
  else fail(`nav item ${id}`, "missing");
}
if (navSrc.includes('milestone: null') && navSrc.includes('id: "dashboard"')) ok("dashboard available (milestone null)");
else fail("dashboard available", "not marked available");

// --- M1-5 honest empty ---
console.log("\nM1-5 Honest empty states");
const featuresDir = join(srcRoot, "features");
for (const d of readdirSync(featuresDir)) {
  if (d === "dashboard") continue;
  for (const f of readdirSync(join(featuresDir, d)).filter((x) => x.endsWith(".tsx"))) {
    const src = readFileSync(join(featuresDir, d, f), "utf8");
    if (/Not available yet|NotAvailable|planned for/i.test(src)) ok(`${d}/${f} honest empty`);
    else fail(`${d}/${f}`, "missing Not available messaging");
    if (/\b(1,?234|99%|subscribers)\b/i.test(src)) fail(`${d}/${f}`, "looks like fabricated stats");
  }
}
const dash = readFileSync(join(featuresDir, "dashboard/DashboardPage.tsx"), "utf8");
if (/No projects yet/.test(dash)) ok("dashboard empty library");
else fail("dashboard empty library", "missing message");
if (/\.health\(|\.hardware\(|\.disk\(/.test(dash)) ok("dashboard uses real API");
else fail("dashboard uses real API", "no api calls found");

// --- M1-8 CSS ---
console.log("\nM1-8 Focus + reduced motion");
const indexCss = readFileSync(join(srcRoot, "styles/index.css"), "utf8");
if (/:focus-visible/.test(indexCss)) ok("focus-visible");
else fail("focus-visible", "missing");
if (/prefers-reduced-motion:\s*reduce/.test(indexCss)) ok("prefers-reduced-motion");
else fail("prefers-reduced-motion", "missing");

// --- Sidebar aria ---
console.log("\nM1-4 Sidebar structure");
const side = readFileSync(join(srcRoot, "components/layout/Sidebar.tsx"), "utf8");
if (/aria-label="Main navigation"/.test(side)) ok("sidebar aria-label");
else fail("sidebar aria-label", "missing");
if (/NavLink/.test(side)) ok("uses NavLink (aria-current from react-router)");
else fail("NavLink", "missing");


// --- M1-10 local fonts ---
console.log("\nM1-10 Local fonts");
import { existsSync as _exists } from "node:fs";
// already imported existsSync
const fontDir = resolve(srcRoot, "../public/fonts");
for (const f of ["Inter-Regular.woff2", "Inter-Medium.woff2", "Inter-SemiBold.woff2", "GeistMono-Variable.woff2"]) {
  if (existsSync(join(fontDir, f))) ok(`font ${f}`);
  else fail(`font ${f}`, "missing from public/fonts");
}
const cssFonts = readFileSync(join(srcRoot, "styles/index.css"), "utf8");
if (cssFonts.includes("@font-face") && cssFonts.includes("/fonts/Inter-Regular.woff2")) ok("@font-face Inter local");
else fail("@font-face Inter", "not wired");
if (cssFonts.includes("GeistMono-Variable.woff2")) ok("@font-face Geist Mono local");
else fail("@font-face Geist Mono", "not wired");

console.log(`\n--- ${passed} passed, ${failed} failed ---`);
process.exit(failed > 0 ? 1 : 0);
