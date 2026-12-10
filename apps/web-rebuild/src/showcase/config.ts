export function showcaseEnabled(): boolean {
  return process.env.NEXT_PUBLIC_SHOWCASE_MODE === "1";
}

export function showcaseBasePath(): string {
  const raw = process.env.NEXT_PUBLIC_SHOWCASE_BASE_PATH ?? "/ATLAS";
  if (!showcaseEnabled()) return "";
  return raw.endsWith("/") ? raw.slice(0, -1) : raw;
}

export function publicAssetPath(path: string): string {
  const segment = path.startsWith("/") ? path : `/${path}`;
  const base = showcaseBasePath();
  return base ? `${base}${segment}` : segment;
}