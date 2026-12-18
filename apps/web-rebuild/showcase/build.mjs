// Static GitHub Pages showcase for ATLAS (see docs/SHOWCASE.md).
import { createRequire } from "node:module";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(here, "..");
const repoRoot = path.resolve(appDir, "../..");
const work = path.join(appDir, ".showcase");
const fixturesSource = path.join(repoRoot, "showcase", "fixtures");
const { scrubEnvironment } = createRequire(import.meta.url)("../scripts/safe-env.cjs");
const basePath = (process.env.SHOWCASE_BASE_PATH ?? "/ATLAS").replace(/\/$/, "");

function die(message) {
  console.error(`showcase: ${message}`);
  process.exit(1);
}

if (!fs.existsSync(path.join(fixturesSource, "snapshot.json"))) {
  die("showcase/fixtures/snapshot.json missing. Run: uv run --directory apps/api python -m app.scripts.record_showcase_fixture");
}

const fixAssistant = path.join(repoRoot, "showcase", "fix-assistant-fixture.mjs");
if (fs.existsSync(fixAssistant)) {
  const fix = spawnSync("node", [fixAssistant], { cwd: repoRoot, stdio: "inherit" });
  if (fix.status !== 0) die("fix-assistant-fixture.mjs failed");
}

fs.rmSync(work, { recursive: true, force: true });
fs.mkdirSync(work, { recursive: true });

for (const item of [
  "package.json",
  "package-lock.json",
  "tsconfig.json",
  "postcss.config.mjs",
  "next-env.d.ts",
  "eslint.config.mjs",
  "public",
  "src",
]) {
  const from = path.join(appDir, item);
  if (fs.existsSync(from)) {
    fs.cpSync(from, path.join(work, item), { recursive: true });
  }
}

fs.mkdirSync(path.join(work, "public", "showcase"), { recursive: true });
for (const name of ["snapshot.json", "manifest.json", "api-inventory.json"]) {
  fs.copyFileSync(path.join(fixturesSource, name), path.join(work, "public", "showcase", name));
}

const nextConfig = `import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "export",
  basePath: "${basePath}",
  assetPrefix: "${basePath}/",
  trailingSlash: true,
  images: { unoptimized: true },
  poweredByHeader: false,
  devIndicators: false,
  env: {
    NEXT_PUBLIC_SHOWCASE_MODE: "1",
    NEXT_PUBLIC_SHOWCASE_BASE_PATH: "${basePath}",
    ATLAS_PUBLIC_SITE: "1",
  },
};

export default nextConfig;
`;
fs.writeFileSync(path.join(work, "next.config.ts"), nextConfig);

if (!fs.existsSync(path.join(work, "node_modules"))) {
  fs.symlinkSync(path.join(appDir, "node_modules"), path.join(work, "node_modules"), "junction");
}

const manifest = JSON.parse(fs.readFileSync(path.join(fixturesSource, "manifest.json"), "utf8"));
const env = {
  ...scrubEnvironment({ ...process.env }),
  NEXT_PUBLIC_SHOWCASE_MODE: "1",
  NEXT_PUBLIC_SHOWCASE_BASE_PATH: basePath,
  ATLAS_PUBLIC_SITE: "1",
  SHOWCASE_CAPTURED_DATE: manifest.captured_at ?? "",
};

const build = spawnSync("npm", ["run", "build"], { cwd: work, env, stdio: "inherit", shell: true });
if (build.status !== 0) die("next build failed");

const outDir = path.join(work, "out");
if (!fs.existsSync(outDir)) die("export output missing");

const dist = path.join(appDir, ".showcase", "out");
const pagesRoot = path.join(appDir, ".showcase", "pages-root", "ATLAS");
fs.rmSync(path.dirname(pagesRoot), { recursive: true, force: true });
fs.mkdirSync(pagesRoot, { recursive: true });
fs.cpSync(outDir, pagesRoot, { recursive: true });
console.log(`showcase: built ${dist} (basePath ${basePath})`);
console.log(`showcase: pages-root ${path.dirname(pagesRoot)} for local /ATLAS serving`);