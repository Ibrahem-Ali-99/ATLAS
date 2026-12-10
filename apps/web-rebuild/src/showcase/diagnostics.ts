/** Tracks unresolved showcase fixture lookups for acceptance gates. */

const unresolved = new Set<string>();

declare global {
  interface Window {
    __ATLAS_SHOWCASE_UNRESOLVED__?: string[];
  }
}

function syncWindow(): void {
  if (typeof globalThis.window === "undefined") return;
  globalThis.window.__ATLAS_SHOWCASE_UNRESOLVED__ = [...unresolved];
}

export function recordShowcaseMiss(requestKey: string): void {
  unresolved.add(requestKey);
  syncWindow();
}

export function clearShowcaseDiagnostics(): void {
  unresolved.clear();
  syncWindow();
}

export function listShowcaseMisses(): string[] {
  return [...unresolved];
}

export function showcaseMissCount(): number {
  return unresolved.size;
}