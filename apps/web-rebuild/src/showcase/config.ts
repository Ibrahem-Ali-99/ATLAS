export const FLAGSHIP_ORGANIZATION_SLUG = "atlas-demo";

export function showcaseEnabled(): boolean {
  return process.env.NEXT_PUBLIC_SHOWCASE_MODE === "1";
}

/** Review / recording stacks prefer the flagship workspace when this build flag is set. */
export function preferFlagshipWorkspace(): boolean {
  return process.env.NEXT_PUBLIC_PREFER_FLAGSHIP_WORKSPACE === "1";
}

export function isFlagshipOrganization(slug: string | undefined): boolean {
  return slug === FLAGSHIP_ORGANIZATION_SLUG;
}

/** Flagship UX for Summit Lane in connected workspace builds (not static showcase). */
export function useFlagshipAssistantExperience(organizationSlug: string | undefined): boolean {
  if (showcaseEnabled()) return false;
  return isFlagshipOrganization(organizationSlug) || preferFlagshipWorkspace();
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