import type { ShowcaseManifest, ShowcaseSnapshot } from "./types.ts";

let snapshotCache: ShowcaseSnapshot | null = null;
let manifestCache: ShowcaseManifest | null = null;

async function fetchJson<T>(name: string): Promise<T> {
  const url = new URL(`../showcase/${name}`, window.location.href);
  const response = await fetch(url, { cache: "force-cache" });
  if (!response.ok) {
    throw new Error(`Showcase fixture missing: ${url} (${response.status})`);
  }
  return (await response.json()) as T;
}

async function readFixtureFile<T>(name: string): Promise<T> {
  const fs = await import("node:fs/promises");
  const path = await import("node:path");
  const candidates = [
    path.join(process.cwd(), "public", "showcase", name),
    path.join(process.cwd(), "..", "..", "showcase", "fixtures", name),
  ];
  for (const file of candidates) {
    try {
      return JSON.parse(await fs.readFile(file, "utf8")) as T;
    } catch {
      continue;
    }
  }
  throw new Error(`Showcase fixture not found: ${name}`);
}

export async function loadShowcaseSnapshot(): Promise<ShowcaseSnapshot> {
  if (snapshotCache) return snapshotCache;
  if (typeof window === "undefined") {
    snapshotCache = await readFixtureFile<ShowcaseSnapshot>("snapshot.json");
    return snapshotCache;
  }
  snapshotCache = await fetchJson<ShowcaseSnapshot>("snapshot.json");
  return snapshotCache;
}

export async function loadShowcaseManifest(): Promise<ShowcaseManifest> {
  if (manifestCache) return manifestCache;
  if (typeof window === "undefined") {
    manifestCache = await readFixtureFile<ShowcaseManifest>("manifest.json");
    return manifestCache;
  }
  manifestCache = await fetchJson<ShowcaseManifest>("manifest.json");
  return manifestCache;
}